"""The firm at a glance, and the activity trail (M7, ADR 0030)."""

from datetime import UTC, date, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import ColumnElement, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from gst_copilot.api.auth import seats_used
from gst_copilot.db.models import Activity, Client, ComplianceTask, Notice, User
from gst_copilot.db.session import get_session
from gst_copilot.workspace.access import visible_clients, visible_tasks
from gst_copilot.workspace.deps import CurrentUser, Principal
from gst_copilot.workspace.schemas import ActivityOut, TaskOut

router = APIRouter(tags=["dashboard"])
Session = Annotated[AsyncSession, Depends(get_session)]


class Workload(BaseModel):
    user_id: int
    full_name: str
    role: str
    open_tasks: int
    overdue_tasks: int
    done_last_30_days: int
    clients: int


class Dashboard(BaseModel):
    firm: str
    seats_used: int
    seat_limit: int
    clients: int
    tasks_by_status: dict[str, int]
    overdue: int
    due_next_7_days: int
    open_notices: int = 0  # M13: notices not yet replied to or closed
    notices_overdue: int = 0  # ... whose reply date has passed
    my_open_tasks: list[TaskOut]
    team: list[Workload]  # empty for staff
    recent_activity: list[ActivityOut]


async def _activity(
    session: AsyncSession,
    principal: Principal,
    limit: int,
    client_id: int | None = None,
    user_id: int | None = None,
    kind: str | None = None,
) -> list[ActivityOut]:
    stmt = (
        select(Activity, User.full_name)
        .outerjoin(User, User.id == Activity.user_id)
        .where(Activity.org_id == principal.org.id)
    )
    # Staff see their own trail; managers and up see the whole firm's.
    if not principal.at_least("manager"):
        stmt = stmt.where(Activity.user_id == principal.user.id)
    elif user_id is not None:
        stmt = stmt.where(Activity.user_id == user_id)
    if client_id is not None:
        stmt = stmt.where(Activity.client_id == client_id)
    if kind:
        stmt = stmt.where(Activity.kind.startswith(kind))
    stmt = stmt.order_by(Activity.created_at.desc(), Activity.id.desc()).limit(limit)
    return [
        ActivityOut(
            id=a.id,
            kind=a.kind,
            summary=a.summary,
            user_id=a.user_id,
            user_name=name,
            client_id=a.client_id,
            task_id=a.task_id,
            created_at=a.created_at,
        )
        for a, name in (await session.execute(stmt))
    ]


@router.get("/activity", response_model=list[ActivityOut])
async def activity(
    principal: CurrentUser,
    session: Session,
    client_id: int | None = None,
    user_id: int | None = None,
    kind: Annotated[str | None, Query(max_length=40)] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[ActivityOut]:
    return await _activity(session, principal, limit, client_id, user_id, kind)


@router.get("/dashboard", response_model=Dashboard)
async def dashboard(principal: CurrentUser, session: Session) -> Dashboard:
    org_id = principal.org.id
    today = date.today()
    T = ComplianceTask
    # Staff restricted to their clients (M8) count only the work they can see.
    in_scope = T.org_id == org_id
    task_vis = visible_tasks(principal)
    if task_vis is not None:
        in_scope = in_scope & task_vis
    client_scope = (Client.org_id == org_id) & Client.is_active
    client_vis = visible_clients(principal)
    if client_vis is not None:
        client_scope = client_scope & client_vis
    by_status = dict(
        (
            await session.execute(select(T.status, func.count()).where(in_scope).group_by(T.status))
        ).all()
    )
    open_ = in_scope & (T.status != "done")
    overdue = (
        await session.execute(select(func.count()).where(open_, T.due_date < today))
    ).scalar_one()
    due_soon = (
        await session.execute(
            select(func.count()).where(
                open_, T.due_date >= today, T.due_date <= today + timedelta(days=7)
            )
        )
    ).scalar_one()
    clients = (
        await session.execute(select(func.count()).select_from(Client).where(client_scope))
    ).scalar_one()
    notice_scope = (Notice.org_id == org_id) & Notice.status.in_(("open", "hearing"))
    notice_q = select(func.count()).select_from(Notice).join(Client, Client.id == Notice.client_id)
    if client_vis is not None:
        notice_q = notice_q.where(client_vis)
    open_notices = (await session.execute(notice_q.where(notice_scope))).scalar_one()
    notices_overdue = (
        await session.execute(notice_q.where(notice_scope, Notice.reply_due < today))
    ).scalar_one()
    mine = await session.execute(
        select(T, Client.name)
        .join(Client, Client.id == T.client_id)
        .where(open_, T.assignee_id == principal.user.id)
        .order_by(T.due_date.is_(None), T.due_date)
        .limit(15)
    )

    team: list[Workload] = []
    if principal.at_least("manager"):
        users = list(
            (
                await session.execute(
                    select(User)
                    .where(User.org_id == org_id, User.is_active)
                    .order_by(User.full_name)
                )
            ).scalars()
        )

        async def per_user(*where: ColumnElement[bool]) -> dict[int | None, int]:
            q = select(T.assignee_id, func.count()).where(T.org_id == org_id, *where)
            rows = await session.execute(q.group_by(T.assignee_id))
            return {uid: int(n) for uid, n in rows.all()}

        open_c = await per_user(T.status != "done")
        over_c = await per_user(T.status != "done", T.due_date < today)
        done_c = await per_user(
            T.status == "done", T.completed_at >= datetime.now(UTC) - timedelta(days=30)
        )
        client_c = dict(
            (
                await session.execute(
                    select(Client.assigned_to, func.count())
                    .where(Client.org_id == org_id, Client.is_active)
                    .group_by(Client.assigned_to)
                )
            ).all()
        )
        team = [
            Workload(
                user_id=u.id,
                full_name=u.full_name,
                role=u.role,
                open_tasks=open_c.get(u.id, 0),
                overdue_tasks=over_c.get(u.id, 0),
                done_last_30_days=done_c.get(u.id, 0),
                clients=client_c.get(u.id, 0),
            )
            for u in users
        ]

    return Dashboard(
        firm=principal.org.name,
        seats_used=await seats_used(session, org_id),
        seat_limit=principal.org.seat_limit,
        clients=int(clients),
        tasks_by_status={
            s: int(by_status.get(s, 0)) for s in ("todo", "in_progress", "review", "done")
        },
        overdue=int(overdue),
        due_next_7_days=int(due_soon),
        open_notices=int(open_notices),
        notices_overdue=int(notices_overdue),
        my_open_tasks=[TaskOut.of(t, n) for t, n in mine],
        team=team,
        recent_activity=await _activity(session, principal, 20),
    )
