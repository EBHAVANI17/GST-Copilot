"""Support tickets (ADR 0049).

Anyone in a firm can raise a ticket from the workspace and follow the conversation.
Staff and managers see the tickets they raised; admins and owners see all of the firm's.
Platform admins work every firm's tickets from the admin console: reply, add internal
notes (never shown to the firm), assign, set priority and status. Each side is emailed
when the other replies, when email is set up.
"""

import re
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Response,
    UploadFile,
    status,
)
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from gst_copilot.api.platform import PlatformAdmin, admin_emails
from gst_copilot.db.models import (
    Organization,
    SupportTicket,
    TicketAttachment,
    TicketMessage,
    User,
)
from gst_copilot.db.session import get_session
from gst_copilot.workspace.activity import add_activity
from gst_copilot.workspace.deps import CurrentUser, Principal
from gst_copilot.workspace.mailer import link, send_email
from gst_copilot.workspace.notify import notify

router = APIRouter(prefix="/support", tags=["support"])
platform_router = APIRouter(prefix="/platform/tickets", tags=["platform"])
Session = Annotated[AsyncSession, Depends(get_session)]

Category = Literal["question", "bug", "filing", "account", "billing", "feature"]
Priority = Literal["low", "normal", "high", "urgent"]
Status = Literal["open", "in_progress", "waiting", "resolved", "closed"]
OPEN_STATES = ("open", "in_progress", "waiting")
MAX_OPEN_PER_FIRM = 50
CATEGORY_LABEL = {
    "question": "How do I",
    "bug": "Something is not working",
    "filing": "Returns and filing",
    "account": "Sign-in and account",
    "billing": "Plan and billing",
    "feature": "Feature request",
}
STATUS_LABEL = {
    "open": "Open",
    "in_progress": "In progress",
    "waiting": "Waiting on you",
    "resolved": "Resolved",
    "closed": "Closed",
}


def _now() -> datetime:
    return datetime.now(UTC)


def _iso(d: datetime | None) -> str | None:
    if d is None:
        return None
    return (d if d.tzinfo else d.replace(tzinfo=UTC)).isoformat()


def _clean(v: str) -> str:
    v = v.strip()
    if not v:
        raise ValueError("Cannot be empty.")
    return v


# ---------------------------------------------------------------- shapes


class AttachmentOut(BaseModel):
    id: int
    filename: str
    content_type: str
    size: int


class MessageOut(BaseModel):
    id: int
    author_name: str
    from_platform: bool
    internal: bool
    body: str
    created_at: str | None
    attachments: list[AttachmentOut] = []


class TicketRow(BaseModel):
    id: int
    subject: str
    category: str
    priority: str
    status: str
    firm_id: int
    firm_name: str
    requester_id: int | None
    requester_name: str
    requester_email: str | None
    assignee_id: int | None
    assignee_name: str | None
    messages: int
    waiting_on: Literal["platform", "customer", "nobody"]
    created_at: str | None
    updated_at: str | None
    first_response_at: str | None
    last_customer_at: str | None
    last_staff_at: str | None


class TicketOut(TicketRow):
    thread: list[MessageOut]


def _waiting_on(t: SupportTicket) -> Literal["platform", "customer", "nobody"]:
    if t.status in ("resolved", "closed"):
        return "nobody"
    return "customer" if t.status == "waiting" else "platform"


async def _rows(session: AsyncSession, stmt: Any) -> list[TicketRow]:
    result = (await session.execute(stmt)).all()
    if not result:
        return []
    ids = [t.id for t, _ in result]
    people = {t.created_by for t, _ in result} | {t.assignee_id for t, _ in result}
    users = {
        u.id: u
        for u in (
            await session.execute(select(User).where(User.id.in_([p for p in people if p])))
        ).scalars()
    }
    counts = dict(
        (
            await session.execute(
                select(TicketMessage.ticket_id, func.count())
                .where(TicketMessage.ticket_id.in_(ids), TicketMessage.internal.is_(False))
                .group_by(TicketMessage.ticket_id)
            )
        ).all()
    )
    out = []
    for t, org in result:
        req = users.get(t.created_by) if t.created_by else None
        asg = users.get(t.assignee_id) if t.assignee_id else None
        out.append(
            TicketRow(
                id=t.id,
                subject=t.subject,
                category=t.category,
                priority=t.priority,
                status=t.status,
                firm_id=org.id,
                firm_name=org.name,
                requester_id=req.id if req else None,
                requester_name=req.full_name if req else "Former member",
                requester_email=req.email if req else None,
                assignee_id=asg.id if asg else None,
                assignee_name=asg.full_name if asg else None,
                messages=counts.get(t.id, 0),
                waiting_on=_waiting_on(t),
                created_at=_iso(t.created_at),
                updated_at=_iso(t.updated_at),
                first_response_at=_iso(t.first_response_at),
                last_customer_at=_iso(t.last_customer_at),
                last_staff_at=_iso(t.last_staff_at),
            )
        )
    return out


def _base() -> Any:
    return select(SupportTicket, Organization).join(
        Organization, Organization.id == SupportTicket.org_id
    )


async def _full(session: AsyncSession, ticket_id: int, *, internal: bool) -> TicketOut:
    rows = await _rows(session, _base().where(SupportTicket.id == ticket_id))
    where = [TicketMessage.ticket_id == ticket_id]
    if not internal:
        where.append(TicketMessage.internal.is_(False))
    msgs = (
        await session.execute(
            select(TicketMessage, User)
            .outerjoin(User, User.id == TicketMessage.author_id)
            .where(*where)
            .order_by(TicketMessage.id)
        )
    ).all()
    files: dict[int, list[AttachmentOut]] = {}
    for a in (
        await session.execute(
            select(
                TicketAttachment.id,
                TicketAttachment.message_id,
                TicketAttachment.filename,
                TicketAttachment.content_type,
                TicketAttachment.size,
            )
            .where(TicketAttachment.ticket_id == ticket_id)
            .order_by(TicketAttachment.id)
        )
    ).all():
        files.setdefault(a.message_id, []).append(
            AttachmentOut(id=a.id, filename=a.filename, content_type=a.content_type, size=a.size)
        )
    thread = [
        MessageOut(
            id=m.id,
            # The firm sees "GST Copilot support" with the admin's first name.
            author_name=(
                (u.full_name if internal else f"{u.full_name.split()[0]}, GST Copilot support")
                if (u and m.from_platform)
                else (u.full_name if u else "Former member")
            ),
            from_platform=m.from_platform,
            internal=m.internal,
            body=m.body,
            created_at=_iso(m.created_at),
            attachments=files.get(m.id, []),
        )
        for m, u in msgs
    ]
    return TicketOut(**rows[0].model_dump(), thread=thread)


async def _notify(to: list[str], subject: str, body: str) -> None:
    for addr in to:
        await send_email(addr, subject, body, kind="support")


# ---------------------------------------------------------------- firm side


class TicketIn(BaseModel):
    subject: str = Field(min_length=3, max_length=200)
    category: Category = "question"
    priority: Priority = "normal"
    body: str = Field(min_length=1, max_length=10000)

    _c = field_validator("subject", "body")(_clean)


class ReplyIn(BaseModel):
    body: str = Field(min_length=1, max_length=10000)

    _c = field_validator("body")(_clean)


def _sees_all(principal: Principal) -> bool:
    return principal.at_least("admin")


async def _mine(session: AsyncSession, principal: Principal, ticket_id: int) -> SupportTicket:
    t = await session.get(SupportTicket, ticket_id)
    if (
        t is None
        or t.org_id != principal.org.id
        or (not _sees_all(principal) and t.created_by != principal.user.id)
    ):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such ticket.")
    return t


@router.get("/tickets", response_model=list[TicketRow])
async def my_tickets(
    principal: CurrentUser,
    session: Session,
    state: Annotated[Literal["open", "closed", "all"], Query()] = "all",
) -> list[TicketRow]:
    stmt = _base().where(SupportTicket.org_id == principal.org.id)
    if not _sees_all(principal):
        stmt = stmt.where(SupportTicket.created_by == principal.user.id)
    if state == "open":
        stmt = stmt.where(SupportTicket.status.in_(OPEN_STATES))
    elif state == "closed":
        stmt = stmt.where(SupportTicket.status.not_in(OPEN_STATES))
    return await _rows(session, stmt.order_by(SupportTicket.updated_at.desc()).limit(200))


@router.post("/tickets", response_model=TicketOut, status_code=201)
async def open_ticket(
    body: TicketIn, principal: CurrentUser, session: Session, tasks: BackgroundTasks
) -> TicketOut:
    open_count = await session.scalar(
        select(func.count()).where(
            SupportTicket.org_id == principal.org.id, SupportTicket.status.in_(OPEN_STATES)
        )
    )
    if (open_count or 0) >= MAX_OPEN_PER_FIRM:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Your firm has many open tickets. Add to an open one, or close the ones that are done.",
        )
    now = _now()
    t = SupportTicket(
        org_id=principal.org.id,
        created_by=principal.user.id,
        subject=body.subject,
        category=body.category,
        priority=body.priority,
        status="open",
        last_customer_at=now,
    )
    session.add(t)
    await session.flush()
    session.add(
        TicketMessage(
            ticket_id=t.id,
            org_id=principal.org.id,
            author_id=principal.user.id,
            from_platform=False,
            internal=False,
            body=body.body,
        )
    )
    add_activity(
        session,
        org_id=principal.org.id,
        user_id=principal.user.id,
        kind="support.opened",
        summary=f"{principal.user.full_name} asked support: {body.subject}",
        details={"ticket_id": t.id},
    )
    await session.commit()
    tasks.add_task(
        _notify,
        admin_emails(),
        f"[Ticket #{t.id}] {body.subject} ({principal.org.name})",
        f"{principal.user.full_name} at {principal.org.name} raised a ticket.\n"
        f"Category: {CATEGORY_LABEL[body.category]}. Priority: {body.priority}.\n\n"
        f"{body.body}\n\n"
        f"Answer it in the admin console: {link(f'/ui/admin.html#/support/{t.id}')}\n",
    )
    return await _full(session, t.id, internal=False)


@router.get("/tickets/{ticket_id}", response_model=TicketOut)
async def my_ticket(ticket_id: int, principal: CurrentUser, session: Session) -> TicketOut:
    t = await _mine(session, principal, ticket_id)
    return await _full(session, t.id, internal=False)


@router.post("/tickets/{ticket_id}/messages", response_model=TicketOut)
async def reply_as_firm(
    ticket_id: int,
    body: ReplyIn,
    principal: CurrentUser,
    session: Session,
    tasks: BackgroundTasks,
) -> TicketOut:
    t = await _mine(session, principal, ticket_id)
    if t.status == "closed":
        raise HTTPException(
            status.HTTP_409_CONFLICT, "This ticket is closed. Raise a new one if you need help."
        )
    session.add(
        TicketMessage(
            ticket_id=t.id,
            org_id=t.org_id,
            author_id=principal.user.id,
            from_platform=False,
            internal=False,
            body=body.body,
        )
    )
    t.last_customer_at = _now()
    if t.status in ("waiting", "resolved"):
        t.status = "open"  # back in the support queue
        t.resolved_at = None
    t.updated_at = _now()
    subject = t.subject
    assignee = await session.get(User, t.assignee_id) if t.assignee_id else None
    await session.commit()
    to = [assignee.email] if assignee and assignee.is_active else admin_emails()
    tasks.add_task(
        _notify,
        to,
        f"[Ticket #{ticket_id}] New reply: {subject}",
        f"{principal.user.full_name} ({principal.org.name}) replied:\n\n{body.body}\n\n"
        f"{link(f'/ui/admin.html#/support/{ticket_id}')}\n",
    )
    return await _full(session, ticket_id, internal=False)


@router.post("/tickets/{ticket_id}/resolve", response_model=TicketOut)
async def resolve_as_firm(ticket_id: int, principal: CurrentUser, session: Session) -> TicketOut:
    t = await _mine(session, principal, ticket_id)
    if t.status not in ("resolved", "closed"):
        t.status = "resolved"
        t.resolved_at = _now()
        add_activity(
            session,
            org_id=t.org_id,
            user_id=principal.user.id,
            kind="support.resolved",
            summary=f"{principal.user.full_name} marked support ticket #{t.id} as resolved",
            details={"ticket_id": t.id},
        )
        await session.commit()
    return await _full(session, ticket_id, internal=False)


# ---------------------------------------------------------------- platform side


class PlatformAdminOut(BaseModel):
    id: int
    name: str
    email: str


async def platform_admin_users(session: AsyncSession) -> list[User]:
    emails = admin_emails()
    if not emails:
        return []
    rows = await session.execute(
        select(User).where(func.lower(User.email).in_(emails), User.is_active).order_by(User.id)
    )
    return list(rows.scalars())


@platform_router.get("/admins", response_model=list[PlatformAdminOut])
async def list_platform_admins(
    principal: PlatformAdmin, session: Session
) -> list[PlatformAdminOut]:
    return [
        PlatformAdminOut(id=u.id, name=u.full_name, email=u.email)
        for u in await platform_admin_users(session)
    ]


class QueueCounts(BaseModel):
    open: int
    unassigned: int
    mine: int
    waiting: int
    urgent: int
    overdue: int
    resolved_7d: int


def overdue_cutoff() -> datetime:
    """A ticket waiting on the platform for more than a day without an answer."""
    return _now() - timedelta(hours=24)


@platform_router.get("/counts", response_model=QueueCounts)
async def queue_counts(principal: PlatformAdmin, session: Session) -> QueueCounts:
    async def n(*where: Any) -> int:
        return int(await session.scalar(select(func.count(SupportTicket.id)).where(*where)) or 0)

    active = SupportTicket.status.in_(("open", "in_progress"))
    return QueueCounts(
        open=await n(SupportTicket.status.in_(OPEN_STATES)),
        unassigned=await n(active, SupportTicket.assignee_id.is_(None)),
        mine=await n(
            SupportTicket.status.in_(OPEN_STATES), SupportTicket.assignee_id == principal.user.id
        ),
        waiting=await n(SupportTicket.status == "waiting"),
        urgent=await n(active, SupportTicket.priority.in_(("urgent", "high"))),
        overdue=await n(active, SupportTicket.last_customer_at < overdue_cutoff()),
        resolved_7d=await n(
            SupportTicket.status.in_(("resolved", "closed")),
            SupportTicket.resolved_at >= _now() - timedelta(days=7),
        ),
    )


@platform_router.get("", response_model=list[TicketRow])
async def queue(
    principal: PlatformAdmin,
    session: Session,
    view: Annotated[
        Literal["open", "unassigned", "mine", "waiting", "urgent", "overdue", "resolved", "all"],
        Query(),
    ] = "open",
    q: Annotated[str | None, Query(max_length=100)] = None,
    firm_id: int | None = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 500,
) -> list[TicketRow]:
    stmt = _base()
    active = SupportTicket.status.in_(("open", "in_progress"))
    views: dict[str, list[Any]] = {
        "open": [SupportTicket.status.in_(OPEN_STATES)],
        "unassigned": [active, SupportTicket.assignee_id.is_(None)],
        "mine": [
            SupportTicket.status.in_(OPEN_STATES),
            SupportTicket.assignee_id == principal.user.id,
        ],
        "waiting": [SupportTicket.status == "waiting"],
        "urgent": [active, SupportTicket.priority.in_(("urgent", "high"))],
        "overdue": [active, SupportTicket.last_customer_at < overdue_cutoff()],
        "resolved": [SupportTicket.status.in_(("resolved", "closed"))],
        "all": [],
    }
    where = views[view]
    stmt = stmt.where(*where)
    if firm_id:
        stmt = stmt.where(SupportTicket.org_id == firm_id)
    if q:
        like = f"%{q.strip().lower()}%"
        cond: list[Any] = [
            func.lower(SupportTicket.subject).like(like),
            func.lower(Organization.name).like(like),
        ]
        if q.strip().lstrip("#").isdigit():
            cond.append(SupportTicket.id == int(q.strip().lstrip("#")))
        stmt = stmt.where(or_(*cond))
    return await _rows(session, stmt.order_by(SupportTicket.updated_at.desc()).limit(limit))


@platform_router.get("/{ticket_id}", response_model=TicketOut)
async def platform_ticket(ticket_id: int, principal: PlatformAdmin, session: Session) -> TicketOut:
    if await session.get(SupportTicket, ticket_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such ticket.")
    return await _full(session, ticket_id, internal=True)


class PlatformReplyIn(ReplyIn):
    internal: bool = False
    # Status after the reply. A public reply defaults to "waiting" (on the customer).
    status: Status | None = None


@platform_router.post("/{ticket_id}/messages", response_model=TicketOut)
async def reply_as_platform(
    ticket_id: int,
    body: PlatformReplyIn,
    principal: PlatformAdmin,
    session: Session,
    tasks: BackgroundTasks,
) -> TicketOut:
    t = await session.get(SupportTicket, ticket_id)
    if t is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such ticket.")
    now = _now()
    session.add(
        TicketMessage(
            ticket_id=t.id,
            org_id=t.org_id,
            author_id=principal.user.id,
            from_platform=True,
            internal=body.internal,
            body=body.body,
        )
    )
    if not body.internal:
        t.last_staff_at = now
        t.first_response_at = t.first_response_at or now
    if body.status or not body.internal:
        new = body.status or "waiting"
        if new != t.status:
            t.status = new
            t.resolved_at = now if new in ("resolved", "closed") else None
    if t.assignee_id is None:
        t.assignee_id = principal.user.id  # whoever answers first owns it
    t.updated_at = now
    requester = await session.get(User, t.created_by) if t.created_by else None
    subject = t.subject
    if not body.internal:
        add_activity(
            session,
            org_id=t.org_id,
            user_id=None,
            kind="support.replied",
            summary=f"GST Copilot support replied to ticket #{t.id}: {subject}",
            details={"ticket_id": t.id, "platform_admin_id": principal.user.id},
        )
        await notify(
            session,
            org_id=t.org_id,
            to=[t.created_by],
            actor_id=None,
            kind="support.reply",
            title=f"GST Copilot support replied to ticket #{t.id}",
            body=subject,
            link=f"support:{t.id}",
        )
    await session.commit()
    if not body.internal and requester and requester.is_active:
        tasks.add_task(
            _notify,
            [requester.email],
            f"[Ticket #{ticket_id}] Reply from GST Copilot support: {subject}",
            f"Hello {requester.full_name.split()[0]},\n\n{body.body}\n\n"
            f"Reply or mark it resolved from Help and support in your workspace: "
            f"{link('/ui/#support')}\n\n"
            f"{principal.user.full_name.split()[0]}, GST Copilot support\n",
        )
    return await _full(session, ticket_id, internal=True)


class TicketChange(BaseModel):
    status: Status | None = None
    priority: Priority | None = None
    category: Category | None = None
    assignee_id: int | None = None
    unassign: bool = False


@platform_router.patch("/{ticket_id}", response_model=TicketOut)
async def change_ticket(
    ticket_id: int, body: TicketChange, principal: PlatformAdmin, session: Session
) -> TicketOut:
    t = await session.get(SupportTicket, ticket_id)
    if t is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such ticket.")
    if body.assignee_id is not None:
        if body.assignee_id not in {u.id for u in await platform_admin_users(session)}:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Assign to a platform admin.")
        t.assignee_id = body.assignee_id
    elif body.unassign:
        t.assignee_id = None
    if body.priority:
        t.priority = body.priority
    if body.category:
        t.category = body.category
    if body.status and body.status != t.status:
        t.status = body.status
        t.resolved_at = _now() if body.status in ("resolved", "closed") else None
        if body.status in ("resolved", "closed"):
            add_activity(
                session,
                org_id=t.org_id,
                user_id=None,
                kind="support.resolved",
                summary=(
                    f"GST Copilot support marked ticket #{t.id} as "
                    f"{STATUS_LABEL[body.status].lower()}"
                ),
                details={"ticket_id": t.id, "platform_admin_id": principal.user.id},
            )
    t.updated_at = _now()
    await session.commit()
    return await _full(session, ticket_id, internal=True)


# ------------------------------------------------------------ attachments (ADR 0055)

MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_FILES_PER_TICKET = 10
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def sniff(name: str, data: bytes) -> str | None:
    """The type to store, judged from the file's first bytes (not its name), or None.
    Only these are taken; HTML, SVG and scripts never are."""
    lower = name.lower()
    if data.startswith(b"%PDF-"):
        return "application/pdf"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"PK\x03\x04") and lower.endswith(".xlsx"):
        return XLSX
    if lower.endswith((".csv", ".txt", ".json")):
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            return None
        if text.lstrip().startswith("<"):  # markup (HTML, SVG, XML) is never taken
            return None
        return "text/csv" if lower.endswith(".csv") else "text/plain"
    return None


def safe_name(name: str | None) -> str:
    base = re.split(r"[\\/]", name or "")[-1]
    base = re.sub(r"[^\w .()\-]+", "_", base).strip(" .") or "file"
    return base[-120:]


async def _attach(
    session: AsyncSession,
    t: SupportTicket,
    upload: UploadFile,
    note: str,
    *,
    author_id: int,
    from_platform: bool,
) -> str:
    if t.status == "closed":
        raise HTTPException(status.HTTP_409_CONFLICT, "This ticket is closed.")
    count = (
        await session.execute(
            select(func.count())
            .select_from(TicketAttachment)
            .where(TicketAttachment.ticket_id == t.id)
        )
    ).scalar_one()
    if count >= MAX_FILES_PER_TICKET:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"A ticket can hold {MAX_FILES_PER_TICKET} files."
        )
    name = safe_name(upload.filename)
    data = await upload.read(MAX_FILE_BYTES + 1)
    if len(data) > MAX_FILE_BYTES:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, f"{name}: over 5 MB.")
    if not data:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"{name}: the file is empty.")
    kind = sniff(name, data)
    if kind is None:
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            f"{name}: attach a PDF, PNG or JPEG image, Excel (.xlsx), CSV or text file.",
        )
    msg = TicketMessage(
        ticket_id=t.id,
        org_id=t.org_id,
        author_id=author_id,
        from_platform=from_platform,
        internal=False,
        body=_clean(note) if note.strip() else f"Attached {name}",
    )
    session.add(msg)
    await session.flush()
    session.add(
        TicketAttachment(
            ticket_id=t.id,
            message_id=msg.id,
            org_id=t.org_id,
            filename=name,
            content_type=kind,
            size=len(data),
            data=data,
        )
    )
    now = _now()
    if from_platform:
        t.last_staff_at = now
    else:
        t.last_customer_at = now
        if t.status in ("waiting", "resolved"):
            t.status, t.resolved_at = "open", None
    t.updated_at = now
    await session.commit()
    return name


async def _download(
    session: AsyncSession, ticket_id: int, file_id: int, *, internal: bool
) -> Response:
    row = (
        await session.execute(
            select(TicketAttachment, TicketMessage.internal)
            .join(TicketMessage, TicketMessage.id == TicketAttachment.message_id)
            .where(TicketAttachment.id == file_id, TicketAttachment.ticket_id == ticket_id)
        )
    ).first()
    if row is None or (row[1] and not internal):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such file.")
    a = row[0]
    quoted = a.filename.replace('"', "")
    return Response(
        content=a.data,
        media_type=a.content_type,
        headers={
            # Always saved, never opened in the page: an uploaded file cannot run here.
            "Content-Disposition": f'attachment; filename="{quoted}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


Upload = Annotated[UploadFile, File(description="PDF, PNG, JPEG, XLSX, CSV or text; 5 MB")]
Note = Annotated[str, Form(max_length=2000)]


@router.post("/tickets/{ticket_id}/attachments", response_model=TicketOut, status_code=201)
async def attach_as_firm(
    ticket_id: int,
    file: Upload,
    principal: CurrentUser,
    session: Session,
    tasks: BackgroundTasks,
    note: Note = "",
) -> TicketOut:
    t = await _mine(session, principal, ticket_id)
    subject = t.subject
    assignee = await session.get(User, t.assignee_id) if t.assignee_id else None
    name = await _attach(session, t, file, note, author_id=principal.user.id, from_platform=False)
    to = [assignee.email] if assignee and assignee.is_active else admin_emails()
    tasks.add_task(
        _notify,
        to,
        f"[Ticket #{ticket_id}] New file: {subject}",
        f"{principal.user.full_name} ({principal.org.name}) attached {name}.\n\n"
        f"{link(f'/ui/admin.html#/support/{ticket_id}')}\n",
    )
    return await _full(session, ticket_id, internal=False)


@router.get("/tickets/{ticket_id}/attachments/{file_id}")
async def download_as_firm(
    ticket_id: int, file_id: int, principal: CurrentUser, session: Session
) -> Response:
    await _mine(session, principal, ticket_id)
    return await _download(session, ticket_id, file_id, internal=False)


@platform_router.post("/{ticket_id}/attachments", response_model=TicketOut, status_code=201)
async def attach_as_platform(
    ticket_id: int,
    file: Upload,
    principal: PlatformAdmin,
    session: Session,
    note: Note = "",
) -> TicketOut:
    t = await session.get(SupportTicket, ticket_id)
    if t is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such ticket.")
    await _attach(session, t, file, note, author_id=principal.user.id, from_platform=True)
    return await _full(session, ticket_id, internal=True)


@platform_router.get("/{ticket_id}/attachments/{file_id}")
async def download_as_platform(
    ticket_id: int, file_id: int, principal: PlatformAdmin, session: Session
) -> Response:
    return await _download(session, ticket_id, file_id, internal=True)
