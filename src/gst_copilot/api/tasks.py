"""Compliance tasks: who files what, for which client, by when (M7, ADR 0030)."""

from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from gst_copilot.api.clients import _check_assignee, get_client
from gst_copilot.countries import due_items
from gst_copilot.db.models import Client, ComplianceTask, TaskComment, User
from gst_copilot.db.session import get_session
from gst_copilot.workspace.access import can_see, visible_tasks
from gst_copilot.workspace.activity import add_activity
from gst_copilot.workspace.deps import CurrentUser, Manager, Principal
from gst_copilot.workspace.duedates import DISCLAIMER, annual_item
from gst_copilot.workspace.ics import tasks_ics
from gst_copilot.workspace.notify import commenters, notify, reviewers
from gst_copilot.workspace.schemas import TaskOut

router = APIRouter(prefix="/tasks", tags=["tasks"])
Session = Annotated[AsyncSession, Depends(get_session)]
Kind = Literal["gstr1", "gstr3b", "gstr9", "itc_recon", "invoice_review", "notice", "other"]
Status = Literal["todo", "in_progress", "review", "done"]
Priority = Literal["low", "normal", "high"]


class TaskIn(BaseModel):
    client_id: int
    title: str = Field(min_length=2, max_length=300)
    kind: Kind = "other"
    period: str | None = Field(default=None, max_length=20)
    due_date: date | None = None
    priority: Priority = "normal"
    assignee_id: int | None = None
    notes: str | None = Field(default=None, max_length=5000)


class TaskUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=300)
    due_date: date | None = None
    status: Status | None = None
    priority: Priority | None = None
    assignee_id: int | None = None
    notes: str | None = Field(default=None, max_length=5000)


class GenerateRequest(BaseModel):
    year: int = Field(ge=2017, le=2100)
    month: int = Field(ge=1, le=12)
    client_ids: list[int] | None = None  # None = every active client
    include_annual: bool = False  # also GSTR-9 for the financial year ending before `year`


class GenerateResult(BaseModel):
    created: int
    skipped_existing: int
    disclaimer: str = DISCLAIMER


class CommentIn(BaseModel):
    body: str = Field(min_length=1, max_length=5000)


class CommentOut(BaseModel):
    id: int
    user_id: int | None
    user_name: str | None
    body: str
    created_at: datetime | None


async def _task(session: AsyncSession, principal: Principal, task_id: int) -> ComplianceTask:
    t = await session.get(ComplianceTask, task_id)
    missing = HTTPException(status.HTTP_404_NOT_FOUND, "No such task in your firm.")
    if t is None or t.org_id != principal.org.id:
        raise missing
    if t.assignee_id != principal.user.id:
        client = await session.get(Client, t.client_id)
        if client is None or not await can_see(session, principal, client):
            raise missing
    return t


class TaskFilters:
    """The task-list filters, shared by the list and the calendar file."""

    def __init__(
        self,
        status_: Annotated[str | None, Query(alias="status", description="Comma-separated")] = None,
        assignee: Annotated[str | None, Query(description='"me", "none" or a user id')] = None,
        client_id: int | None = None,
        due_within_days: Annotated[int | None, Query(ge=0, le=366)] = None,
        overdue: bool = False,
        due_from: Annotated[date | None, Query(description="Due on or after (calendar)")] = None,
        due_to: Annotated[date | None, Query(description="Due on or before (calendar)")] = None,
    ) -> None:
        self.status = status_
        self.assignee = assignee
        self.client_id = client_id
        self.due_within_days = due_within_days
        self.overdue = overdue
        self.due_from = due_from
        self.due_to = due_to


Filters = Annotated[TaskFilters, Depends()]


async def _query_tasks(
    session: AsyncSession, principal: Principal, f: TaskFilters, limit: int
) -> list[tuple[ComplianceTask, str]]:
    stmt = (
        select(ComplianceTask, Client.name)
        .join(Client, Client.id == ComplianceTask.client_id)
        .where(ComplianceTask.org_id == principal.org.id)
    )
    vis = visible_tasks(principal)
    if vis is not None:
        stmt = stmt.where(vis)
    if f.status:
        stmt = stmt.where(ComplianceTask.status.in_([s.strip() for s in f.status.split(",")]))
    if f.assignee == "me":
        stmt = stmt.where(ComplianceTask.assignee_id == principal.user.id)
    elif f.assignee == "none":
        stmt = stmt.where(ComplianceTask.assignee_id.is_(None))
    elif f.assignee and f.assignee.isdigit():
        stmt = stmt.where(ComplianceTask.assignee_id == int(f.assignee))
    if f.client_id is not None:
        stmt = stmt.where(ComplianceTask.client_id == f.client_id)
    today = date.today()
    if f.overdue:
        stmt = stmt.where(ComplianceTask.status != "done", ComplianceTask.due_date < today)
    if f.due_within_days is not None:
        stmt = stmt.where(ComplianceTask.due_date <= today + timedelta(days=f.due_within_days))
    if f.due_from is not None:
        stmt = stmt.where(ComplianceTask.due_date >= f.due_from)
    if f.due_to is not None:
        stmt = stmt.where(ComplianceTask.due_date <= f.due_to)
    stmt = stmt.order_by(
        ComplianceTask.status == "done",
        ComplianceTask.due_date.is_(None),
        ComplianceTask.due_date,
        ComplianceTask.id,
    ).limit(limit)
    return [(t, name) for t, name in await session.execute(stmt)]


@router.get("", response_model=list[TaskOut])
async def list_tasks(
    principal: CurrentUser,
    session: Session,
    filters: Filters,
    limit: Annotated[int, Query(ge=1, le=1000)] = 500,
) -> list[TaskOut]:
    rows = await _query_tasks(session, principal, filters, limit)
    return [TaskOut.of(t, name) for t, name in rows]


@router.get(
    "/calendar.ics",
    response_class=Response,
    responses={200: {"content": {"text/calendar": {}}}},
)
async def tasks_calendar(principal: CurrentUser, session: Session, filters: Filters) -> Response:
    """The same tasks as the list, as an iCalendar file for Google, Outlook or Apple
    Calendar: one all-day event on each due date. Tasks without a due date are left out."""
    rows = await _query_tasks(session, principal, filters, 1000)
    tasks = [(t, name) for t, name in rows if t.due_date is not None]
    body = tasks_ics(tasks, org_name=principal.org.name)
    return Response(
        body,
        media_type="text/calendar; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="gst-copilot-tasks.ics"'},
    )


@router.get("/{task_id}", response_model=TaskOut)
async def get_task(task_id: int, principal: CurrentUser, session: Session) -> TaskOut:
    t = await _task(session, principal, task_id)
    client = await session.get(Client, t.client_id)
    return TaskOut.of(t, client.name if client else None)


@router.post("", response_model=TaskOut, status_code=201)
async def create_task(body: TaskIn, principal: CurrentUser, session: Session) -> TaskOut:
    """Anyone may add a task; staff may only assign it to themselves."""
    c = await get_client(session, principal, body.client_id)
    assignee = body.assignee_id
    if not principal.at_least("manager"):
        if assignee not in (None, principal.user.id):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Only managers assign tasks to others.")
        assignee = principal.user.id
    await _check_assignee(session, principal, assignee)
    t = ComplianceTask(
        org_id=principal.org.id,
        status="todo",
        created_by=principal.user.id,
        **{**body.model_dump(), "assignee_id": assignee},
    )
    session.add(t)
    try:
        await session.flush()
    except IntegrityError:  # unique (client, kind, period)
        await session.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT, "This client already has that task for that period."
        ) from None
    add_activity(
        session,
        org_id=principal.org.id,
        user_id=principal.user.id,
        client_id=c.id,
        task_id=t.id,
        kind="task.created",
        summary=f'{principal.user.full_name} created task "{t.title}" for {c.name}',
    )
    await notify(
        session,
        org_id=principal.org.id,
        to=[t.assignee_id],
        actor_id=principal.user.id,
        kind="task.assigned",
        title=f'{principal.user.full_name} assigned you "{t.title}"',
        body=c.name,
        link=f"task:{t.id}",
    )
    await session.commit()
    return TaskOut.of(t, c.name)


@router.patch("/{task_id}", response_model=TaskOut)
async def update_task(
    task_id: int, body: TaskUpdate, principal: CurrentUser, session: Session
) -> TaskOut:
    """Managers change anything. Staff work on their own tasks, or pick up unassigned ones."""
    t = await _task(session, principal, task_id)
    fields = body.model_fields_set
    if not principal.at_least("manager"):
        mine = t.assignee_id == principal.user.id
        picking_up = (
            t.assignee_id is None
            and fields <= {"assignee_id", "status"}
            and body.assignee_id == principal.user.id
        )
        if not (mine or picking_up):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "This task is assigned to someone else.")
        if "assignee_id" in fields and body.assignee_id not in (principal.user.id, None):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Only managers assign tasks to others.")
        if (
            body.status == "done"
            and t.kind in ("gstr1", "gstr3b", "gstr9")
            and t.status != "review"
        ):
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                "Returns go to review before done: a manager marks them done.",
            )
    if "assignee_id" in fields:
        await _check_assignee(session, principal, body.assignee_id)
    before = t.status
    before_assignee = t.assignee_id
    for f in fields:
        value = getattr(body, f)
        if f in {"title", "status", "priority"} and value is None:
            continue
        setattr(t, f, value)
    if t.status == "done" and before != "done":
        t.completed_at = datetime.now(UTC)
    elif t.status != "done":
        t.completed_at = None
    client = await session.get(Client, t.client_id)
    what = f"status {before} -> {t.status}" if t.status != before else ", ".join(sorted(fields))
    add_activity(
        session,
        org_id=principal.org.id,
        user_id=principal.user.id,
        client_id=t.client_id,
        task_id=t.id,
        kind="task.updated",
        summary=f'{principal.user.full_name} updated "{t.title}": {what}',
    )
    who, where = principal.user.full_name, client.name if client else ""

    async def tell(to: list[int | None], kind: str, title: str) -> None:
        await notify(
            session,
            org_id=principal.org.id,
            to=to,
            actor_id=principal.user.id,
            kind=kind,
            title=title,
            body=where,
            link=f"task:{t.id}",
        )

    if t.assignee_id != before_assignee:
        await tell([t.assignee_id], "task.assigned", f'{who} assigned you "{t.title}"')
    if t.status == "review" and before != "review":
        await tell(
            list(await reviewers(session, principal.org.id)),
            "task.review",
            f'{who} sent "{t.title}" for review',
        )
    elif t.status == "done" and before != "done":
        await tell([t.assignee_id], "task.done", f'{who} marked "{t.title}" done')
    await session.commit()
    return TaskOut.of(t, client.name if client else None)


@router.delete("/{task_id}", status_code=204)
async def delete_task(task_id: int, principal: Manager, session: Session) -> None:
    t = await _task(session, principal, task_id)
    add_activity(
        session,
        org_id=principal.org.id,
        user_id=principal.user.id,
        client_id=t.client_id,
        kind="task.deleted",
        summary=f'{principal.user.full_name} deleted task "{t.title}"',
    )
    await session.delete(t)
    await session.commit()


@router.post("/generate", response_model=GenerateResult)
async def generate_tasks(
    body: GenerateRequest, principal: Manager, session: Session
) -> GenerateResult:
    """Fill the compliance calendar: one task per return due for each client's tax period.

    Tasks go to the client's assigned employee. Tasks that already exist are skipped, so
    running it twice is safe.
    """
    stmt = select(Client).where(Client.org_id == principal.org.id, Client.is_active)
    if body.client_ids is not None:
        stmt = stmt.where(Client.id.in_(body.client_ids))
    clients = list((await session.execute(stmt)).scalars())
    existing: set[tuple[int, str, str | None]] = set(
        await session.execute(
            select(ComplianceTask.client_id, ComplianceTask.kind, ComplianceTask.period).where(
                ComplianceTask.org_id == principal.org.id
            )
        )
    )
    created = skipped = 0
    for c in clients:
        country = c.country or "IN"
        items = due_items(
            country, body.year, body.month, c.filing_frequency, c.state_code, tds=bool(c.tan)
        )
        if body.include_annual and country == "IN":
            items.append(annual_item(body.year - 1 if body.month >= 4 else body.year - 2))
        for item in items:
            if (c.id, item.kind, item.period) in existing:
                skipped += 1
                continue
            existing.add((c.id, item.kind, item.period))
            session.add(
                ComplianceTask(
                    org_id=principal.org.id,
                    client_id=c.id,
                    title=item.title,
                    kind=item.kind,
                    period=item.period,
                    due_date=item.due_date,
                    status="todo",
                    priority="normal",
                    assignee_id=c.assigned_to,
                    created_by=principal.user.id,
                )
            )
            created += 1
    add_activity(
        session,
        org_id=principal.org.id,
        user_id=principal.user.id,
        kind="task.generated",
        summary=f"{principal.user.full_name} generated {created} tasks for "
        f"{body.year}-{body.month:02d}",
    )
    await session.commit()
    return GenerateResult(created=created, skipped_existing=skipped)


@router.get("/{task_id}/comments", response_model=list[CommentOut])
async def list_comments(task_id: int, principal: CurrentUser, session: Session) -> list[CommentOut]:
    await _task(session, principal, task_id)
    rows = await session.execute(
        select(TaskComment, User.full_name)
        .outerjoin(User, User.id == TaskComment.user_id)
        .where(TaskComment.task_id == task_id)
        .order_by(TaskComment.created_at, TaskComment.id)
    )
    return [
        CommentOut(id=c.id, user_id=c.user_id, user_name=n, body=c.body, created_at=c.created_at)
        for c, n in rows
    ]


@router.post("/{task_id}/comments", response_model=CommentOut, status_code=201)
async def add_comment(
    task_id: int, body: CommentIn, principal: CurrentUser, session: Session
) -> CommentOut:
    t = await _task(session, principal, task_id)
    c = TaskComment(task_id=t.id, user_id=principal.user.id, body=body.body.strip())
    session.add(c)
    add_activity(
        session,
        org_id=principal.org.id,
        user_id=principal.user.id,
        client_id=t.client_id,
        task_id=t.id,
        kind="task.comment",
        summary=f'{principal.user.full_name} commented on "{t.title}"',
    )
    # The assignee, whoever created the task and everyone else in the conversation.
    await notify(
        session,
        org_id=principal.org.id,
        to=[t.assignee_id, t.created_by, *await commenters(session, t.id)],
        actor_id=principal.user.id,
        kind="task.comment",
        title=f'{principal.user.full_name} commented on "{t.title}"',
        body=c.body[:300],
        link=f"task:{t.id}",
    )
    await session.commit()
    return CommentOut(
        id=c.id,
        user_id=c.user_id,
        user_name=principal.user.full_name,
        body=c.body,
        created_at=c.created_at,
    )
