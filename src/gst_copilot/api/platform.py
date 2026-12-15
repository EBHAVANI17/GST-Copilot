"""The Platform console for the people who run this deployment (M11, ADR 0035).

Platform admins are named in PLATFORM_ADMIN_EMAILS. They see every firm with its counts
(never its clients' data), and set plans, seat limits and whether a firm is active.
Outside local/ci they must have two-factor sign-in on.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from gst_copilot.config import get_settings
from gst_copilot.db.models import Activity, Client, ComplianceTask, Organization, User
from gst_copilot.db.session import get_session
from gst_copilot.workspace.activity import add_activity
from gst_copilot.workspace.deps import Principal, current_principal

router = APIRouter(prefix="/platform", tags=["platform"])
Session = Annotated[AsyncSession, Depends(get_session)]


def is_platform_admin(principal: Principal) -> bool:
    s = get_settings()
    emails = {e.strip().lower() for e in s.platform_admin_emails.split(",") if e.strip()}
    if principal.user.email.lower() not in emails:
        return False
    return bool(principal.user.totp_enabled) or s.app_env in ("local", "ci")


async def platform_admin(
    principal: Annotated[Principal, Depends(current_principal)],
) -> Principal:
    if not is_platform_admin(principal):
        # 404, not 403: the console's existence is not advertised.
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not Found")
    return principal


PlatformAdmin = Annotated[Principal, Depends(platform_admin)]


class FirmRow(BaseModel):
    id: int
    name: str
    slug: str
    plan: str
    seat_limit: int
    is_active: bool
    created_at: str | None
    members: int
    clients: int
    open_tasks: int
    last_activity_at: str | None


async def _firms(
    session: AsyncSession, query: str | None, ids: list[int] | None = None
) -> list[FirmRow]:
    members = (
        select(User.org_id, func.count().label("n")).where(User.is_active).group_by(User.org_id)
    ).subquery()
    clients = (
        select(Client.org_id, func.count().label("n"))
        .where(Client.is_active)
        .group_by(Client.org_id)
    ).subquery()
    tasks = (
        select(ComplianceTask.org_id, func.count().label("n"))
        .where(ComplianceTask.status != "done")
        .group_by(ComplianceTask.org_id)
    ).subquery()
    last = (
        select(Activity.org_id, func.max(Activity.created_at).label("at")).group_by(Activity.org_id)
    ).subquery()
    stmt = (
        select(Organization, members.c.n, clients.c.n, tasks.c.n, last.c.at)
        .outerjoin(members, members.c.org_id == Organization.id)
        .outerjoin(clients, clients.c.org_id == Organization.id)
        .outerjoin(tasks, tasks.c.org_id == Organization.id)
        .outerjoin(last, last.c.org_id == Organization.id)
        .order_by(Organization.name)
    )
    if query:
        like = f"%{query.lower()}%"
        stmt = stmt.where(func.lower(Organization.name).like(like) | Organization.slug.like(like))
    if ids is not None:
        stmt = stmt.where(Organization.id.in_(ids))
    out = []
    for org, m, c, t, at in (await session.execute(stmt)).all():
        out.append(
            FirmRow(
                id=org.id,
                name=org.name,
                slug=org.slug,
                plan=org.plan or "standard",
                seat_limit=org.seat_limit,
                is_active=org.is_active,
                created_at=org.created_at.isoformat() if org.created_at else None,
                members=m or 0,
                clients=c or 0,
                open_tasks=t or 0,
                last_activity_at=at.isoformat() if at else None,
            )
        )
    return out


@router.get("/firms", response_model=list[FirmRow])
async def list_firms(
    principal: PlatformAdmin,
    session: Session,
    q: Annotated[str | None, Query(max_length=100)] = None,
) -> list[FirmRow]:
    return await _firms(session, q)


@router.get("/stats")
async def stats(principal: PlatformAdmin, session: Session) -> dict[str, Any]:
    async def count(stmt: Any) -> int:
        return int((await session.execute(stmt)).scalar_one())

    return {
        "firms": await count(select(func.count()).select_from(Organization)),
        "active_firms": await count(
            select(func.count()).select_from(Organization).where(Organization.is_active)
        ),
        "members": await count(select(func.count()).select_from(User).where(User.is_active)),
        "clients": await count(select(func.count()).select_from(Client).where(Client.is_active)),
        "members_with_2fa": await count(
            select(func.count()).select_from(User).where(User.is_active, User.totp_enabled)
        ),
    }


class FirmUpdate(BaseModel):
    plan: str | None = Field(default=None, min_length=1, max_length=30)
    seat_limit: int | None = Field(default=None, ge=0, le=100_000)  # 0 = unlimited
    is_active: bool | None = None


@router.patch("/firms/{org_id}", response_model=FirmRow)
async def update_firm(
    org_id: int, body: FirmUpdate, principal: PlatformAdmin, session: Session
) -> FirmRow:
    org = await session.get(Organization, org_id)
    if org is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such firm.")
    if body.is_active is False and org.id == principal.org.id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "You cannot deactivate your own firm.")
    changes = []
    if body.plan is not None and body.plan != org.plan:
        changes.append(f"plan {org.plan} -> {body.plan}")
        org.plan = body.plan
    if body.seat_limit is not None and body.seat_limit != org.seat_limit:
        changes.append(f"seats {org.seat_limit or 'unlimited'} -> {body.seat_limit or 'unlimited'}")
        org.seat_limit = body.seat_limit
    if body.is_active is not None and body.is_active != org.is_active:
        changes.append("activated" if body.is_active else "deactivated")
        org.is_active = body.is_active
    if changes:
        # Shown in the firm's own activity trail, so changes by the platform are visible.
        add_activity(
            session,
            org_id=org.id,
            user_id=None,
            kind="platform.updated",
            summary="Platform admin: " + ", ".join(changes),
        )
    await session.commit()
    return (await _firms(session, None, [org.id]))[0]
