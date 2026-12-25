"""The firm at a glance, and the activity trail (M7, ADR 0030)."""

from datetime import UTC, date, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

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
    # Few round trips: each query to a distant database costs about as much as the work.
    # Task counts by status, with overdue and due-soon counted in the same pass.
    soon = (T.due_date >= today) & (T.due_date <= today + timedelta(days=7))
    by_status: dict[str, int] = {}
    overdue = due_soon = 0
    for st, n, late, near in await session.execute(
        select(
            T.status,
            func.count(),
            func.count().filter(T.due_date < today),
            func.count().filter(soon),
        )
        .where(in_scope)
        .group_by(T.status)
    ):
        by_status[st] = int(n)
        if st != "done":
            overdue += int(late)
            due_soon += int(near)
    # Clients, seats and notices in one query of scalar subqueries.
    notice_scope = (Notice.org_id == org_id) & Notice.status.in_(("open", "hearing"))
    notice_q = select(func.count()).select_from(Notice).join(Client, Client.id == Notice.client_id)
    if client_vis is not None:
        notice_q = notice_q.where(client_vis)
    clients, seats, open_notices, notices_overdue = (
        await session.execute(
            select(
                select(func.count()).select_from(Client).where(client_scope).scalar_subquery(),
                select(func.count())
                .select_from(User)
                .where(User.org_id == org_id, User.is_active)
                .scalar_subquery(),
                notice_q.where(notice_scope).scalar_subquery(),
                notice_q.where(notice_scope, Notice.reply_due < today).scalar_subquery(),
            )
        )
    ).one()
    open_ = in_scope & (T.status != "done")
    mine = await session.execute(
        select(T, Client.name)
        .join(Client, Client.id == T.client_id)
        .where(open_, T.assignee_id == principal.user.id)
        .order_by(T.due_date.is_(None), T.due_date)
        .limit(15)
    )

    team: list[Workload] = []
    if principal.at_least("manager"):
        # Each member with their clients, then everyone's task counts in one grouped pass.
        client_count = (
            select(func.count())
            .select_from(Client)
            .where(Client.org_id == org_id, Client.is_active, Client.assigned_to == User.id)
            .correlate(User)
            .scalar_subquery()
        )
        users = (
            await session.execute(
                select(User, client_count)
                .where(User.org_id == org_id, User.is_active)
                .order_by(User.full_name)
            )
        ).all()
        not_done = T.status != "done"
        recent = (T.status == "done") & (T.completed_at >= datetime.now(UTC) - timedelta(days=30))
        counts = {
            uid: (int(o), int(late), int(d))
            for uid, o, late, d in await session.execute(
                select(
                    T.assignee_id,
                    func.count().filter(not_done),
                    func.count().filter(not_done & (T.due_date < today)),
                    func.count().filter(recent),
                )
                .where(T.org_id == org_id)
                .group_by(T.assignee_id)
            )
        }
        team = [
            Workload(
                user_id=u.id,
                full_name=u.full_name,
                role=u.role,
                open_tasks=counts.get(u.id, (0, 0, 0))[0],
                overdue_tasks=counts.get(u.id, (0, 0, 0))[1],
                done_last_30_days=counts.get(u.id, (0, 0, 0))[2],
                clients=int(n),
            )
            for u, n in users
        ]

    return Dashboard(
        firm=principal.org.name,
        seats_used=int(seats),
        seat_limit=principal.org.seat_limit,
        clients=int(clients),
        tasks_by_status={k: by_status.get(k, 0) for k in ("todo", "in_progress", "review", "done")},
        overdue=int(overdue),
        due_next_7_days=int(due_soon),
        open_notices=int(open_notices),
        notices_overdue=int(notices_overdue),
        my_open_tasks=[TaskOut.of(t, n) for t, n in mine],
        team=team,
        recent_activity=await _activity(session, principal, 20),
    )
