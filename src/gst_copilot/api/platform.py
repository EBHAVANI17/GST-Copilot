"""The Platform console for the people who run this deployment (M11, ADR 0035).

Platform admins are named in PLATFORM_ADMIN_EMAILS. They see every firm with its counts
(never its clients' data), and set plans, seat limits and whether a firm is active.
Outside local/ci they must have two-factor sign-in on.
"""

from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from gst_copilot.config import get_settings
from gst_copilot.db.models import (
    Activity,
    Client,
    ComplianceTask,
    Organization,
    User,
    UserIdentity,
)
from gst_copilot.db.session import get_session
from gst_copilot.workspace.activity import add_activity
from gst_copilot.workspace.deps import Principal, current_principal
from gst_copilot.workspace.security import hash_password_async, temporary_password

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
        "signed_in_30d": await count(
            select(func.count())
            .select_from(User)
            .where(User.is_active, User.last_login_at >= datetime.now(UTC) - timedelta(days=30))
        ),
        "new_firms_30d": await count(
            select(func.count())
            .select_from(Organization)
            .where(Organization.created_at >= datetime.now(UTC) - timedelta(days=30))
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


# --- every user on the platform (super admin, ADR 0048) ---------------------------


class PlatformUser(BaseModel):
    id: int
    firm_id: int
    firm_name: str
    firm_active: bool
    full_name: str
    email: str
    role: str
    is_active: bool
    totp_enabled: bool
    locked: bool
    must_change_password: bool
    sign_in_with: list[str]
    last_login_at: str | None
    created_at: str | None


def _is_locked(u: User) -> bool:
    at = u.locked_until
    if at is not None and at.tzinfo is None:  # SQLite
        at = at.replace(tzinfo=UTC)
    return at is not None and at > datetime.now(UTC)


async def _users(session: AsyncSession, stmt: Any) -> list[PlatformUser]:
    rows = (await session.execute(stmt)).all()
    ids = [u.id for u, _ in rows]
    linked: dict[int, list[str]] = {}
    if ids:
        for uid, provider in (
            await session.execute(
                select(UserIdentity.user_id, UserIdentity.provider)
                .where(UserIdentity.user_id.in_(ids))
                .order_by(UserIdentity.provider)
            )
        ).all():
            linked.setdefault(uid, []).append(provider)
    return [
        PlatformUser(
            id=u.id,
            firm_id=org.id,
            firm_name=org.name,
            firm_active=org.is_active,
            full_name=u.full_name,
            email=u.email,
            role=u.role,
            is_active=u.is_active,
            totp_enabled=bool(u.totp_enabled),
            locked=_is_locked(u),
            must_change_password=bool(u.must_change_password),
            sign_in_with=linked.get(u.id, []),
            last_login_at=u.last_login_at.isoformat() if u.last_login_at else None,
            created_at=u.created_at.isoformat() if u.created_at else None,
        )
        for u, org in rows
    ]


@router.get("/users", response_model=list[PlatformUser])
async def list_users(
    principal: PlatformAdmin,
    session: Session,
    q: Annotated[str | None, Query(max_length=100)] = None,
    firm_id: int | None = None,
    status_: Annotated[
        Literal["all", "active", "deactivated", "locked", "never_signed_in", "no_2fa"],
        Query(alias="status"),
    ] = "all",
    limit: Annotated[int, Query(ge=1, le=1000)] = 300,
) -> list[PlatformUser]:
    """Every user of every firm, newest first, with filters. No client data."""
    stmt = select(User, Organization).join(Organization, Organization.id == User.org_id)
    if q:
        like = f"%{q.lower()}%"
        stmt = stmt.where(
            or_(
                func.lower(User.email).like(like),
                func.lower(User.full_name).like(like),
                func.lower(Organization.name).like(like),
            )
        )
    if firm_id is not None:
        stmt = stmt.where(User.org_id == firm_id)
    if status_ == "active":
        stmt = stmt.where(User.is_active)
    elif status_ == "deactivated":
        stmt = stmt.where(User.is_active.is_(False))
    elif status_ == "locked":
        stmt = stmt.where(User.locked_until > datetime.now(UTC))
    elif status_ == "never_signed_in":
        stmt = stmt.where(User.is_active, User.last_login_at.is_(None))
    elif status_ == "no_2fa":
        stmt = stmt.where(User.is_active, User.totp_enabled.is_not(True))
    stmt = stmt.order_by(User.created_at.desc(), User.id.desc()).limit(limit)
    return await _users(session, stmt)


async def _target(session: AsyncSession, principal: Principal, user_id: int) -> User:
    user = await session.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such user.")
    if user.id == principal.user.id:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "Use your own account menu to change your account."
        )
    return user


async def _active_owners(session: AsyncSession, org_id: int) -> int:
    q = (
        select(func.count())
        .select_from(User)
        .where(User.org_id == org_id, User.role == "owner", User.is_active)
    )
    return int((await session.execute(q)).scalar_one())


def _log(session: AsyncSession, principal: Principal, user: User, what: str) -> None:
    """Shown in the user's firm's own activity trail, so the firm sees what the platform did."""
    add_activity(
        session,
        org_id=user.org_id,
        user_id=None,
        kind="platform.user",
        summary=f"Platform admin {principal.user.full_name}: {what} for {user.full_name}",
        details={"target_user_id": user.id, "platform_admin_id": principal.user.id},
    )


async def _one(session: AsyncSession, user_id: int) -> PlatformUser:
    stmt = (
        select(User, Organization)
        .join(Organization, Organization.id == User.org_id)
        .where(User.id == user_id)
    )
    return (await _users(session, stmt))[0]


class UserChange(BaseModel):
    is_active: bool | None = None
    role: Literal["staff", "manager", "admin", "owner"] | None = None


@router.patch("/users/{user_id}", response_model=PlatformUser)
async def update_user(
    user_id: int, body: UserChange, principal: PlatformAdmin, session: Session
) -> PlatformUser:
    user = await _target(session, principal, user_id)
    is_last_owner = user.role == "owner" and await _active_owners(session, user.org_id) <= 1
    changes = []
    if body.role is not None and body.role != user.role:
        if is_last_owner:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                "This is the firm's only owner. Make someone else owner first.",
            )
        changes.append(f"role {user.role} -> {body.role}")
        user.role = body.role
        user.token_version += 1
    if body.is_active is not None and body.is_active != user.is_active:
        if body.is_active is False and is_last_owner:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                "This is the firm's only owner. Deactivate the firm instead.",
            )
        changes.append("reactivated" if body.is_active else "deactivated")
        user.is_active = body.is_active
        user.token_version += 1
    if changes:
        _log(session, principal, user, ", ".join(changes))
    await session.commit()
    return await _one(session, user.id)


class TempPassword(BaseModel):
    user: PlatformUser
    temporary_password: str


@router.post("/users/{user_id}/reset-password", response_model=TempPassword)
async def reset_user_password(
    user_id: int, principal: PlatformAdmin, session: Session
) -> TempPassword:
    """A one-time password to pass on; the user chooses a new one at sign-in."""
    user = await _target(session, principal, user_id)
    temp = temporary_password()
    user.password_hash = await hash_password_async(temp)
    user.must_change_password = True
    user.token_version += 1
    user.failed_logins = 0
    user.locked_until = None
    _log(session, principal, user, "reset the password")
    await session.commit()
    return TempPassword(user=await _one(session, user.id), temporary_password=temp)


Action = Literal["sign-out", "unlock", "reset-2fa", "unlink-sign-in"]
_DONE = {
    "sign-out": "signed out of every device",
    "unlock": "unlocked sign-in",
    "reset-2fa": "turned off two-factor sign-in",
    "unlink-sign-in": "removed Google / Microsoft sign-in",
}


@router.post("/users/{user_id}/{action}", response_model=PlatformUser)
async def user_action(
    user_id: int, action: Action, principal: PlatformAdmin, session: Session
) -> PlatformUser:
    """sign-out: end every session. unlock: clear a lockout after wrong passwords.
    reset-2fa: for someone who lost their phone and recovery codes; they sign in with their
    password and can turn it on again. unlink-sign-in: remove Google / Microsoft links."""
    user = await _target(session, principal, user_id)
    if action == "sign-out":
        user.token_version += 1
    elif action == "unlock":
        user.failed_logins = 0
        user.locked_until = None
    elif action == "reset-2fa":
        if not user.totp_enabled:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Two-factor sign-in is not on.")
        user.totp_enabled = False
        user.totp_secret = None
        user.totp_last_step = None
        user.recovery_codes = None
        user.token_version += 1
    else:
        await session.execute(delete(UserIdentity).where(UserIdentity.user_id == user.id))
    _log(session, principal, user, _DONE[action])
    await session.commit()
    return await _one(session, user.id)


class PlatformEvent(BaseModel):
    at: str
    firm_id: int
    firm_name: str
    summary: str


@router.get("/audit", response_model=list[PlatformEvent])
async def platform_audit(
    principal: PlatformAdmin,
    session: Session,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[PlatformEvent]:
    """What platform admins changed, across all firms, newest first."""
    rows = (
        await session.execute(
            select(Activity, Organization.name)
            .join(Organization, Organization.id == Activity.org_id)
            .where(Activity.kind.in_(["platform.updated", "platform.user"]))
            .order_by(Activity.created_at.desc(), Activity.id.desc())
            .limit(limit)
        )
    ).all()
    return [
        PlatformEvent(
            at=a.created_at.isoformat() if a.created_at else "",
            firm_id=a.org_id,
            firm_name=name,
            summary=a.summary,
        )
        for a, name in rows
    ]
