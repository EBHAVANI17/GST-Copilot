"""Document requests: a secure upload link for a client (ADR 0067).

A firm asks a client for papers ("Purchase invoices, Dec 2026"), and the client opens
the link on their phone and uploads, with no account. How it stays safe:
- The link holds 256 random bits, and only its SHA-256 is stored. The token sits after
  the `#` in the page address, and the page sends it in a header, never in a URL path,
  so it does not reach server logs or Referer headers.
- It ends when it expires (1 to 60 days), when someone closes it, or when the client is
  archived.
- The client can only add files. They never see what was sent before, only how many.
- Files are judged by their first bytes, not their names. Only PDF, images, Excel, CSV
  and text are taken, never HTML, SVG or scripts. Downloads are always saved, never
  shown in the page.
- There are caps per file, per request and per firm, and the public routes are
  rate-limited per IP.
"""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    Header,
    HTTPException,
    Request,
    Response,
    UploadFile,
    status,
)
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from gst_copilot.api.calendar_feed import _base_url
from gst_copilot.api.clients import get_client
from gst_copilot.api.support import safe_name
from gst_copilot.api.support import sniff as sniff_attachment
from gst_copilot.config import get_settings
from gst_copilot.db.models import (
    Client,
    ClientDocument,
    DocumentRequest,
    DocumentSchedule,
    Organization,
)
from gst_copilot.db.session import get_session
from gst_copilot.workspace import twofactor
from gst_copilot.workspace.access import visible_clients
from gst_copilot.workspace.activity import add_activity
from gst_copilot.workspace.deps import CurrentUser, Principal
from gst_copilot.workspace.docreminders import MANUAL_GAP, send_reminder
from gst_copilot.workspace.docschedule import next_run, send_first_ask, title_for
from gst_copilot.workspace.mailer import email_enabled
from gst_copilot.workspace.notify import notify

router = APIRouter(tags=["document requests"])
Session = Annotated[AsyncSession, Depends(get_session)]

PREFIX = "gdr_"
MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_FILES_PER_UPLOAD = 10
MAX_FILES_PER_REQUEST = 50
MAX_REQUEST_BYTES = 150 * 1024 * 1024
_GONE = HTTPException(
    status.HTTP_404_NOT_FOUND,
    "This upload link has ended or is not valid. Ask your accountant for a new one.",
)


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(d: datetime | None) -> datetime | None:
    return d if d is None or d.tzinfo else d.replace(tzinfo=UTC)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def sniff(name: str, data: bytes) -> str | None:
    """As for ticket attachments, plus WebP (phone cameras)."""
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return sniff_attachment(name, data)


def state(r: DocumentRequest, now: datetime | None = None) -> str:
    if r.closed_at is not None:
        return "closed"
    expires = _aware(r.expires_at)
    if expires is not None and expires <= (now or _now()):
        return "expired"
    return "open"


# ------------------------------------------------------------------ firm side


MAX_ITEMS = 20


def clean_items(items: list[str]) -> list[str]:
    """A checklist as given, tidied: spaces squeezed, blanks and repeats dropped
    (case-insensitive), each item cut to 120 characters (ADR 0072)."""
    out: list[str] = []
    seen: set[str] = set()
    for raw in items:
        item = " ".join(raw.split())[:120]
        if item and item.casefold() not in seen:
            seen.add(item.casefold())
            out.append(item)
    return out


class RequestIn(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    note: str = Field(default="", max_length=1000)
    days: int = Field(default=14, ge=1, le=60)
    auto_remind: bool = True  # ADR 0068: email the client while nothing arrives
    # ADR 0072: what is needed, one entry each; empty for no checklist.
    items: list[Annotated[str, Field(max_length=200)]] = Field(
        default_factory=list, max_length=MAX_ITEMS
    )


class RequestPatch(BaseModel):
    auto_remind: bool


class ItemOut(BaseModel):
    name: str
    files: int


class RequestOut(BaseModel):
    id: int
    client_id: int
    title: str
    note: str
    state: str
    expires_at: datetime
    created_at: datetime
    created_by: int | None
    files: int
    last_upload_at: datetime | None
    auto_remind: bool
    reminders_sent: int
    last_reminder_at: datetime | None
    # Can a reminder go now: open, link recoverable, client has an email address.
    can_remind: bool
    client_name: str | None = None
    # ADR 0072: the checklist with files per item, and what is still missing.
    items: list[ItemOut] = []
    missing: list[str] = []
    # Only in the answer that makes the link: it is never shown again.
    url: str | None = None


class DocumentOut(BaseModel):
    id: int
    request_id: int | None
    request_title: str | None
    filename: str
    content_type: str
    size: int
    sender_name: str
    sender_note: str
    uploaded_at: datetime
    item: str | None = None
    reviewed_at: datetime | None = None
    reviewed_by: int | None = None
    client_id: int | None = None
    client_name: str | None = None


class ReviewIn(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=500)
    reviewed: bool = True


class ReviewOut(BaseModel):
    changed: int


class FileCount:
    """Files received for a request, in all and per checklist item (ADR 0072)."""

    def __init__(self) -> None:
        self.total = 0
        self.by_item: dict[str, int] = {}

    def missing(self, items: list[str]) -> list[str]:
        return [i for i in items if not self.by_item.get(i)]


async def _file_counts(session: AsyncSession, ids: list[int]) -> dict[int, FileCount]:
    if not ids:
        return {}
    rows = await session.execute(
        select(ClientDocument.request_id, ClientDocument.item, func.count())
        .where(ClientDocument.request_id.in_(ids))
        .group_by(ClientDocument.request_id, ClientDocument.item)
    )
    out: dict[int, FileCount] = {}
    for rid, item, n in rows:
        if rid is None:
            continue
        fc = out.setdefault(rid, FileCount())
        fc.total += n
        if item:
            fc.by_item[item] = fc.by_item.get(item, 0) + n
    return out


def _out(
    r: DocumentRequest,
    count: FileCount | None,
    url: str | None = None,
    client: Client | None = None,
) -> RequestOut:
    count = count or FileCount()
    items = list(r.items or [])
    return RequestOut(
        id=r.id,
        client_id=r.client_id,
        title=r.title,
        note=r.note,
        state=state(r),
        expires_at=r.expires_at,
        created_at=r.created_at,
        created_by=r.created_by,
        files=count.total,
        last_upload_at=r.last_upload_at,
        auto_remind=r.auto_remind,
        reminders_sent=r.reminders_sent,
        last_reminder_at=r.last_reminder_at,
        can_remind=bool(
            state(r) == "open" and r.link_sealed and client is not None and client.contact_email
        ),
        client_name=client.name if client else None,
        items=[ItemOut(name=i, files=count.by_item.get(i, 0)) for i in items],
        missing=count.missing(items),
        url=url,
    )


def _new_token() -> str:
    return PREFIX + secrets.token_urlsafe(32)


def new_request(
    session: AsyncSession,
    c: Client,
    *,
    user_id: int | None,
    title: str,
    note: str,
    days: int,
    auto_remind: bool,
    now: datetime,
    items: list[str] | None = None,
) -> tuple[DocumentRequest, str]:
    """Add a request for the client (not committed) and return it with its token."""
    token = _new_token()
    r = DocumentRequest(
        org_id=c.org_id,
        client_id=c.id,
        created_by=user_id,
        title=title.strip(),
        note=note.strip(),
        token_hash=token_hash(token),
        link_sealed=twofactor.seal(token),
        auto_remind=auto_remind,
        reminders_sent=0,
        items=clean_items(items or []),
        expires_at=now + timedelta(days=days),
        created_at=now,
    )
    session.add(r)
    add_activity(
        session,
        org_id=c.org_id,
        user_id=user_id,
        client_id=c.id,
        kind="document_request",
        summary=f'Asked {c.name} for documents: "{r.title}" (link valid {days} days)'
        + ("" if user_id else " (monthly, automatic)"),
    )
    return r, token


def _link(request: Request, token: str) -> str:
    return f"{_base_url(request)}/ui/upload.html#{token}"


async def _request_for(
    session: AsyncSession, principal: Principal, request_id: int
) -> DocumentRequest:
    r = await session.get(DocumentRequest, request_id)
    if r is None or r.org_id != principal.org.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such request.")
    await get_client(session, principal, r.client_id)  # visibility (404 if hidden)
    return r


@router.post(
    "/clients/{client_id}/document-requests",
    response_model=RequestOut,
    status_code=status.HTTP_201_CREATED,
)
async def make_request(
    client_id: int, body: RequestIn, request: Request, principal: CurrentUser, session: Session
) -> RequestOut:
    c = await get_client(session, principal, client_id)
    if not c.is_active:
        raise HTTPException(status.HTTP_409_CONFLICT, "Restore this client first.")
    r, token = new_request(
        session,
        c,
        user_id=principal.user.id,
        title=body.title,
        note=body.note,
        days=body.days,
        auto_remind=body.auto_remind,
        now=_now(),
        items=body.items,
    )
    await session.commit()
    return _out(r, None, url=_link(request, token), client=c)


@router.get("/clients/{client_id}/document-requests", response_model=list[RequestOut])
async def list_requests(
    client_id: int, principal: CurrentUser, session: Session
) -> list[RequestOut]:
    c = await get_client(session, principal, client_id)
    reqs = (
        (
            await session.execute(
                select(DocumentRequest)
                .where(
                    DocumentRequest.client_id == client_id,
                    DocumentRequest.org_id == principal.org.id,
                )
                .order_by(DocumentRequest.created_at.desc())
                .limit(100)
            )
        )
        .scalars()
        .all()
    )
    counts = await _file_counts(session, [r.id for r in reqs])
    return [_out(r, counts.get(r.id), client=c) for r in reqs]


@router.post("/document-requests/{request_id}/new-link", response_model=RequestOut)
async def renew_link(
    request_id: int, request: Request, principal: CurrentUser, session: Session
) -> RequestOut:
    """A fresh link for the same request (the old one stops working), open again for
    14 more days. For a lost link, or one sent to the wrong person."""
    r = await _request_for(session, principal, request_id)
    token = _new_token()
    r.token_hash = token_hash(token)
    r.link_sealed = twofactor.seal(token)
    r.reminders_sent = 0  # a fresh link starts a fresh round of reminders
    r.last_reminder_at = None
    r.closed_at = None
    r.expires_at = max(_aware(r.expires_at) or _now(), _now() + timedelta(days=14))
    add_activity(
        session,
        org_id=principal.org.id,
        user_id=principal.user.id,
        client_id=r.client_id,
        kind="document_request",
        summary=f'Made a new upload link for "{r.title}" (the old link no longer works)',
    )
    await session.commit()
    counts = await _file_counts(session, [r.id])
    return _out(
        r,
        counts.get(r.id),
        url=_link(request, token),
        client=await session.get(Client, r.client_id),
    )


@router.post("/document-requests/{request_id}/close", response_model=RequestOut)
async def close_request(request_id: int, principal: CurrentUser, session: Session) -> RequestOut:
    r = await _request_for(session, principal, request_id)
    if r.closed_at is None:
        r.closed_at = _now()
        add_activity(
            session,
            org_id=principal.org.id,
            user_id=principal.user.id,
            client_id=r.client_id,
            kind="document_request",
            summary=f'Closed the request "{r.title}"',
        )
        await session.commit()
    counts = await _file_counts(session, [r.id])
    return _out(r, counts.get(r.id), client=await session.get(Client, r.client_id))


@router.patch("/document-requests/{request_id}", response_model=RequestOut)
async def update_request(
    request_id: int, body: RequestPatch, principal: CurrentUser, session: Session
) -> RequestOut:
    """Turn automatic reminders for this request on or off."""
    r = await _request_for(session, principal, request_id)
    if r.auto_remind != body.auto_remind:
        r.auto_remind = body.auto_remind
        add_activity(
            session,
            org_id=principal.org.id,
            user_id=principal.user.id,
            client_id=r.client_id,
            kind="document_request",
            summary=f"Turned automatic reminders {'on' if body.auto_remind else 'off'} "
            f'for "{r.title}"',
        )
        await session.commit()
    counts = await _file_counts(session, [r.id])
    return _out(r, counts.get(r.id), client=await session.get(Client, r.client_id))


@router.post("/document-requests/{request_id}/remind", response_model=RequestOut)
async def remind_now(request_id: int, principal: CurrentUser, session: Session) -> RequestOut:
    """Email the client a reminder with the upload link now (ADR 0068)."""
    r = await _request_for(session, principal, request_id)
    c = await session.get(Client, r.client_id)
    assert c is not None
    if state(r) != "open":
        raise HTTPException(status.HTTP_409_CONFLICT, "This request has ended. Make a new link.")
    if not c.contact_email:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Add the client's email address first (Edit client)."
        )
    if not r.link_sealed or twofactor.unseal(r.link_sealed) is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This link was made before reminders existed. Make a new link, then remind.",
        )
    if not email_enabled():
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Email is not set up on this server yet. Ask your admin."
        )
    now = _now()
    last = _aware(r.last_reminder_at)
    if last is not None and now - last < MANUAL_GAP:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "A reminder went out in the last 12 hours. Give the client a little time.",
        )
    counts = await _file_counts(session, [r.id])
    count = counts.get(r.id) or FileCount()
    ok = await send_reminder(
        session,
        r,
        c,
        principal.org.name,
        received=count.total,
        actor_id=principal.user.id,
        now=now,
        missing=count.missing(list(r.items or [])),
    )
    if not ok:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "The email could not be sent. Try later.")
    await session.commit()
    return _out(r, counts.get(r.id), client=c)


# ------------------------------------------------------- many clients at once

MAX_BULK = 100


class BulkRequestIn(RequestIn):
    client_ids: list[int] = Field(min_length=1, max_length=MAX_BULK)
    send_email: bool = True  # email each client its own link, where it has an address


class BulkScheduleIn(BaseModel):
    client_ids: list[int] = Field(min_length=1, max_length=MAX_BULK)
    items: list[Annotated[str, Field(max_length=200)]] = Field(
        default_factory=list, max_length=MAX_ITEMS
    )
    title: str = Field(min_length=3, max_length=200)
    note: str = Field(default="", max_length=1000)
    day_of_month: int = Field(default=1, ge=1, le=28)
    days_open: int = Field(default=14, ge=1, le=60)
    auto_remind: bool = True


class BulkItem(BaseModel):
    client_id: int
    client_name: str | None
    ok: bool
    request_id: int | None = None
    emailed: bool = False
    detail: str  # what happened, in words


async def _bulk_clients(
    session: AsyncSession, principal: Principal, ids: list[int]
) -> dict[int, Client]:
    """The requested clients that the caller may see in their firm."""
    q = select(Client).where(Client.org_id == principal.org.id, Client.id.in_(set(ids)))
    cond = visible_clients(principal)
    if cond is not None:
        q = q.where(cond)
    return {c.id: c for c in (await session.execute(q)).scalars()}


@router.post("/document-requests/bulk", response_model=list[BulkItem])
async def bulk_request(
    body: BulkRequestIn, principal: CurrentUser, session: Session
) -> list[BulkItem]:
    """Ask many clients for the same papers (ADR 0070). Each client gets its own link;
    those with an email address are emailed it. A client already asked for the same
    title (open request) is skipped."""
    clients = await _bulk_clients(session, principal, body.client_ids)
    now = _now()
    title = body.title.strip()
    open_titles = set(
        (
            await session.execute(
                select(DocumentRequest.client_id).where(
                    DocumentRequest.client_id.in_(list(clients)),
                    DocumentRequest.title == title,
                    DocumentRequest.closed_at.is_(None),
                    DocumentRequest.expires_at > now,
                )
            )
        ).scalars()
    )
    out: list[BulkItem] = []
    made: list[tuple[DocumentRequest, Client, int]] = []
    for cid in dict.fromkeys(body.client_ids):  # keep order, drop repeats
        c = clients.get(cid)
        if c is None:
            out.append(BulkItem(client_id=cid, client_name=None, ok=False, detail="Not found."))
        elif not c.is_active:
            out.append(BulkItem(client_id=cid, client_name=c.name, ok=False, detail="Archived."))
        elif cid in open_titles:
            out.append(
                BulkItem(
                    client_id=cid,
                    client_name=c.name,
                    ok=False,
                    detail="Already asked for this; the open request was kept.",
                )
            )
        else:
            r, _ = new_request(
                session,
                c,
                user_id=principal.user.id,
                title=title,
                note=body.note,
                days=body.days,
                auto_remind=body.auto_remind,
                now=now,
                items=body.items,
            )
            made.append((r, c, len(out)))
            out.append(BulkItem(client_id=cid, client_name=c.name, ok=True, detail=""))
    await session.flush()
    emailed = 0
    for r, c, i in made:
        sent = body.send_email and await send_first_ask(session, r, c, principal.org.name)
        emailed += int(sent)
        out[i].request_id = r.id
        out[i].emailed = sent
        out[i].detail = (
            f"Emailed to {c.contact_email}."
            if sent
            else "Made. Not emailed: send the link from the client."
            if body.send_email
            else "Made."
        )
    if made:
        add_activity(
            session,
            org_id=principal.org.id,
            user_id=principal.user.id,
            kind="document_request",
            summary=f'Asked {len(made)} client{"s" if len(made) != 1 else ""} for "{title}" '
            f"({emailed} emailed)",
        )
    await session.commit()
    return out


@router.put("/document-schedules/bulk", response_model=list[BulkItem])
async def bulk_schedule(
    body: BulkScheduleIn, principal: CurrentUser, session: Session
) -> list[BulkItem]:
    """Set the same monthly request for many clients (ADR 0070): new schedules are made
    and existing ones replaced."""
    clients = await _bulk_clients(session, principal, body.client_ids)
    existing = {
        sc.client_id: sc
        for sc in (
            await session.execute(
                select(DocumentSchedule).where(DocumentSchedule.client_id.in_(list(clients)))
            )
        ).scalars()
    }
    now = _now()
    out: list[BulkItem] = []
    done = 0
    for cid in dict.fromkeys(body.client_ids):
        c = clients.get(cid)
        if c is None:
            out.append(BulkItem(client_id=cid, client_name=None, ok=False, detail="Not found."))
            continue
        if not c.is_active:
            out.append(BulkItem(client_id=cid, client_name=c.name, ok=False, detail="Archived."))
            continue
        sc = existing.get(cid)
        fresh = sc is None
        if sc is None:
            sc = DocumentSchedule(
                org_id=c.org_id, client_id=c.id, created_by=principal.user.id, created_at=now
            )
            session.add(sc)
            if body.day_of_month < now.day:
                sc.last_run_month = now.strftime("%Y-%m")  # starts next month
        sc.title = body.title.strip()
        sc.note = body.note.strip()
        sc.items = clean_items(body.items)
        sc.day_of_month = body.day_of_month
        sc.days_open = body.days_open
        sc.auto_remind = body.auto_remind
        sc.active = True
        done += 1
        out.append(
            BulkItem(
                client_id=cid,
                client_name=c.name,
                ok=True,
                detail="Set up." if fresh else "Replaced the earlier monthly request.",
            )
        )
    if done:
        add_activity(
            session,
            org_id=principal.org.id,
            user_id=principal.user.id,
            kind="document_request",
            summary=f'Set a monthly request "{body.title.strip()}" on day {body.day_of_month} '
            f"for {done} client{'s' if done != 1 else ''}",
        )
    await session.commit()
    return out


class LinkOut(BaseModel):
    url: str


@router.get("/document-requests/{request_id}/link", response_model=LinkOut)
async def show_link(
    request_id: int, request: Request, principal: CurrentUser, session: Session
) -> LinkOut:
    """The upload link of an open request again, to send it by WhatsApp or copy it
    (ADR 0069). Only for staff who can see the client."""
    r = await _request_for(session, principal, request_id)
    if state(r) != "open":
        raise HTTPException(status.HTTP_409_CONFLICT, "This request has ended. Make a new link.")
    token = twofactor.unseal(r.link_sealed) if r.link_sealed else None
    if token is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This link was made before links could be shown again. Make a new link.",
        )
    return LinkOut(url=_link(request, token))  # same address as when it was made


# ------------------------------------------------------------ monthly requests


class ScheduleIn(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    note: str = Field(default="", max_length=1000)
    day_of_month: int = Field(default=1, ge=1, le=28)
    days_open: int = Field(default=14, ge=1, le=60)
    auto_remind: bool = True
    active: bool = True
    items: list[Annotated[str, Field(max_length=200)]] = Field(
        default_factory=list, max_length=MAX_ITEMS
    )


class ScheduleOut(BaseModel):
    title: str
    note: str
    items: list[str] = []
    day_of_month: int
    days_open: int
    auto_remind: bool
    active: bool
    last_run_month: str | None
    next_run: str | None  # ISO date; None when paused
    next_title: str  # the title the next request will get


def _schedule_out(sc: DocumentSchedule) -> ScheduleOut:
    today = _now().date()
    nxt = next_run(sc, today) if sc.active else None
    return ScheduleOut(
        title=sc.title,
        note=sc.note,
        items=list(sc.items or []),
        day_of_month=sc.day_of_month,
        days_open=sc.days_open,
        auto_remind=sc.auto_remind,
        active=sc.active,
        last_run_month=sc.last_run_month,
        next_run=nxt.isoformat() if nxt else None,
        next_title=title_for(sc.title, nxt or today),
    )


async def _schedule(session: AsyncSession, client_id: int) -> DocumentSchedule | None:
    return (
        await session.execute(
            select(DocumentSchedule).where(DocumentSchedule.client_id == client_id)
        )
    ).scalar_one_or_none()


@router.get("/clients/{client_id}/document-schedule", response_model=ScheduleOut | None)
async def get_schedule(
    client_id: int, principal: CurrentUser, session: Session
) -> ScheduleOut | None:
    await get_client(session, principal, client_id)
    sc = await _schedule(session, client_id)
    return _schedule_out(sc) if sc else None


@router.put("/clients/{client_id}/document-schedule", response_model=ScheduleOut)
async def set_schedule(
    client_id: int, body: ScheduleIn, principal: CurrentUser, session: Session
) -> ScheduleOut:
    """Ask this client for the same papers every month (ADR 0069). "{month}" in the
    title becomes last month, such as "Nov 2026"."""
    c = await get_client(session, principal, client_id)
    if not c.is_active:
        raise HTTPException(status.HTTP_409_CONFLICT, "Restore this client first.")
    sc = await _schedule(session, client_id)
    fresh = sc is None
    if sc is None:
        sc = DocumentSchedule(
            org_id=c.org_id, client_id=c.id, created_by=principal.user.id, created_at=_now()
        )
        session.add(sc)
    sc.title = body.title.strip()
    sc.note = body.note.strip()
    sc.items = clean_items(body.items)
    sc.day_of_month = body.day_of_month
    sc.days_open = body.days_open
    sc.auto_remind = body.auto_remind
    sc.active = body.active
    if fresh and body.day_of_month < _now().day:
        # Set up after this month's day: start next month, not straight away.
        sc.last_run_month = _now().strftime("%Y-%m")
    add_activity(
        session,
        org_id=c.org_id,
        user_id=principal.user.id,
        client_id=c.id,
        kind="document_request",
        summary=(
            f"{'Set up' if fresh else 'Changed'} a monthly request for {c.name}: "
            f'"{sc.title}" on day {sc.day_of_month}' + ("" if sc.active else " (paused)")
        ),
    )
    await session.commit()
    return _schedule_out(sc)


@router.delete("/clients/{client_id}/document-schedule", status_code=status.HTTP_204_NO_CONTENT)
async def delete_schedule(client_id: int, principal: CurrentUser, session: Session) -> Response:
    c = await get_client(session, principal, client_id)
    sc = await _schedule(session, client_id)
    if sc is not None:
        await session.delete(sc)
        add_activity(
            session,
            org_id=c.org_id,
            user_id=principal.user.id,
            client_id=c.id,
            kind="document_request",
            summary=f"Stopped the monthly request for {c.name}",
        )
        await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/document-requests", response_model=list[RequestOut])
async def waiting_on_clients(principal: CurrentUser, session: Session) -> list[RequestOut]:
    """Open requests across the clients the caller can see, the longest waiting first."""
    q = (
        select(DocumentRequest, Client)
        .join(Client, Client.id == DocumentRequest.client_id)
        .where(
            DocumentRequest.org_id == principal.org.id,
            DocumentRequest.closed_at.is_(None),
            DocumentRequest.expires_at > _now(),
            Client.is_active.is_(True),
        )
        .order_by(DocumentRequest.created_at)
        .limit(200)
    )
    cond = visible_clients(principal)
    if cond is not None:
        q = q.where(cond)
    rows = (await session.execute(q)).all()
    counts = await _file_counts(session, [r.id for r, _ in rows])
    return [_out(r, counts.get(r.id), client=c) for r, c in rows]


@router.get("/clients/{client_id}/documents", response_model=list[DocumentOut])
async def list_documents(
    client_id: int, principal: CurrentUser, session: Session
) -> list[DocumentOut]:
    await get_client(session, principal, client_id)
    rows = await session.execute(
        select(
            ClientDocument.id,
            ClientDocument.request_id,
            DocumentRequest.title,
            ClientDocument.filename,
            ClientDocument.content_type,
            ClientDocument.size,
            ClientDocument.sender_name,
            ClientDocument.sender_note,
            ClientDocument.uploaded_at,
            ClientDocument.reviewed_at,
            ClientDocument.reviewed_by,
            ClientDocument.item,
        )
        .outerjoin(DocumentRequest, DocumentRequest.id == ClientDocument.request_id)
        .where(ClientDocument.client_id == client_id, ClientDocument.org_id == principal.org.id)
        .order_by(ClientDocument.uploaded_at.desc(), ClientDocument.id.desc())
        .limit(500)
    )
    return [
        DocumentOut(
            id=i,
            request_id=rid,
            request_title=title,
            filename=fn,
            content_type=ct,
            size=size,
            sender_name=sn,
            sender_note=note,
            uploaded_at=at,
            reviewed_at=rat,
            reviewed_by=rby,
            item=item,
        )
        for i, rid, title, fn, ct, size, sn, note, at, rat, rby, item in rows
    ]


@router.get("/client-documents", response_model=list[DocumentOut])
async def new_from_clients(
    principal: CurrentUser, session: Session, reviewed: bool = False
) -> list[DocumentOut]:
    """Files clients sent across the firm (ADR 0071): by default those nobody has checked
    yet, oldest first, so the longest waiting are seen first. Only clients the caller may
    see are included."""
    q = (
        select(
            ClientDocument.id,
            ClientDocument.request_id,
            DocumentRequest.title,
            ClientDocument.filename,
            ClientDocument.content_type,
            ClientDocument.size,
            ClientDocument.sender_name,
            ClientDocument.sender_note,
            ClientDocument.uploaded_at,
            ClientDocument.reviewed_at,
            ClientDocument.reviewed_by,
            Client.id,
            Client.name,
            ClientDocument.item,
        )
        .join(Client, Client.id == ClientDocument.client_id)
        .outerjoin(DocumentRequest, DocumentRequest.id == ClientDocument.request_id)
        .where(ClientDocument.org_id == principal.org.id)
    )
    cond = visible_clients(principal)
    if cond is not None:
        q = q.where(cond)
    if reviewed:
        q = q.where(ClientDocument.reviewed_at.is_not(None)).order_by(
            ClientDocument.reviewed_at.desc(), ClientDocument.id.desc()
        )
    else:
        q = q.where(ClientDocument.reviewed_at.is_(None)).order_by(
            ClientDocument.uploaded_at, ClientDocument.id
        )
    rows = await session.execute(q.limit(200))
    return [
        DocumentOut(
            id=i,
            request_id=rid,
            request_title=title,
            filename=fn,
            content_type=ct,
            size=size,
            sender_name=sn,
            sender_note=note,
            uploaded_at=at,
            reviewed_at=rat,
            reviewed_by=rby,
            client_id=cid,
            client_name=cname,
            item=item,
        )
        for i, rid, title, fn, ct, size, sn, note, at, rat, rby, cid, cname, item in rows
    ]


@router.post("/client-documents/reviewed", response_model=ReviewOut)
async def mark_reviewed(body: ReviewIn, principal: CurrentUser, session: Session) -> ReviewOut:
    """Mark files as checked (or back to new). Files of clients the caller cannot see
    are left alone. One audit entry per client."""
    q = select(ClientDocument, Client.name).join(Client, Client.id == ClientDocument.client_id)
    q = q.where(ClientDocument.org_id == principal.org.id, ClientDocument.id.in_(set(body.ids)))
    cond = visible_clients(principal)
    if cond is not None:
        q = q.where(cond)
    now = _now()
    per_client: dict[int, list[str]] = {}
    for d, _name in (await session.execute(q)).all():
        if (d.reviewed_at is not None) == body.reviewed:
            continue  # already in that state
        d.reviewed_at = now if body.reviewed else None
        d.reviewed_by = principal.user.id if body.reviewed else None
        per_client.setdefault(d.client_id, []).append(d.filename)
    for cid, names in per_client.items():
        shown = ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")
        add_activity(
            session,
            org_id=principal.org.id,
            user_id=principal.user.id,
            client_id=cid,
            kind="document_reviewed",
            summary=("Checked " if body.reviewed else "Marked as new again: ")
            + f"{shown}, sent by the client",
        )
    await session.commit()
    return ReviewOut(changed=sum(len(v) for v in per_client.values()))


async def _document(session: AsyncSession, principal: Principal, doc_id: int) -> ClientDocument:
    d = await session.get(ClientDocument, doc_id)
    if d is None or d.org_id != principal.org.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such document.")
    await get_client(session, principal, d.client_id)
    return d


@router.get("/client-documents/{doc_id}/download", response_class=Response)
async def download_document(doc_id: int, principal: CurrentUser, session: Session) -> Response:
    d = await _document(session, principal, doc_id)
    quoted = d.filename.replace('"', "")
    return Response(
        content=d.data,
        media_type=d.content_type,
        headers={
            # Always saved, never opened in the page: an uploaded file cannot run here.
            "Content-Disposition": f'attachment; filename="{quoted}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


@router.delete("/client-documents/{doc_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(doc_id: int, principal: CurrentUser, session: Session) -> Response:
    if not principal.at_least("manager"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only managers can delete client documents.")
    d = await _document(session, principal, doc_id)
    add_activity(
        session,
        org_id=principal.org.id,
        user_id=principal.user.id,
        client_id=d.client_id,
        kind="document_deleted",
        summary=f"Deleted {d.filename}, sent by the client",
    )
    await session.delete(d)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------- client side

Token = Annotated[str, Header(alias="X-Upload-Token", max_length=80)]


class PublicRequestOut(BaseModel):
    firm: str
    client: str
    title: str
    note: str
    expires_at: datetime
    files_received: int
    # ADR 0072: the checklist, with how many files each item has so far.
    items: list[ItemOut] = []
    max_file_mb: int = MAX_FILE_BYTES // (1024 * 1024)
    max_files_per_upload: int = MAX_FILES_PER_UPLOAD


class UploadOut(BaseModel):
    received: list[str]
    already_had: list[str]
    files_received: int


async def _open_request(
    session: AsyncSession, token: str
) -> tuple[DocumentRequest, Client, Organization]:
    if not token.startswith(PREFIX):
        raise _GONE
    row = (
        await session.execute(
            select(DocumentRequest, Client, Organization)
            .join(Client, Client.id == DocumentRequest.client_id)
            .join(Organization, Organization.id == DocumentRequest.org_id)
            .where(DocumentRequest.token_hash == token_hash(token))
        )
    ).first()
    if row is None:
        raise _GONE
    r, c, org = row
    if state(r) != "open" or not c.is_active or not org.is_active or c.org_id != r.org_id:
        raise _GONE
    return r, c, org


async def _received(session: AsyncSession, request_id: int) -> tuple[int, int]:
    n, size = (
        await session.execute(
            select(func.count(), func.coalesce(func.sum(ClientDocument.size), 0)).where(
                ClientDocument.request_id == request_id
            )
        )
    ).one()
    return int(n), int(size)


@router.get("/public/document-request", response_model=PublicRequestOut)
async def public_request(token: Token, session: Session) -> PublicRequestOut:
    r, c, org = await _open_request(session, token)
    n, _ = await _received(session, r.id)
    count = (await _file_counts(session, [r.id])).get(r.id) or FileCount()
    return PublicRequestOut(
        firm=org.name,
        client=c.name,
        title=r.title,
        note=r.note,
        expires_at=r.expires_at,
        files_received=n,
        items=[ItemOut(name=i, files=count.by_item.get(i, 0)) for i in r.items or []],
    )


def _limit_body(request: Request) -> None:
    """Refuse an oversized upload before reading it (Content-Length)."""
    length = request.headers.get("content-length")
    cap = MAX_FILES_PER_UPLOAD * MAX_FILE_BYTES + 64 * 1024
    if length and length.isdigit() and int(length) > cap:
        raise HTTPException(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            f"Too much at once: send up to {MAX_FILES_PER_UPLOAD} files of "
            f"{MAX_FILE_BYTES // (1024 * 1024)} MB each.",
        )


@router.post(
    "/public/document-request/files",
    response_model=UploadOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(_limit_body)],
)
async def public_upload(
    token: Token,
    session: Session,
    files: Annotated[list[UploadFile], File(description="PDF, image, Excel, CSV; 10 MB each")],
    sender_name: Annotated[str, Form(max_length=100)] = "",
    note: Annotated[str, Form(max_length=500)] = "",
    item: Annotated[str, Form(max_length=200)] = "",
) -> UploadOut:
    r, c, org = await _open_request(session, token)
    # ADR 0072: which checklist item these files are for; "" means something else.
    chosen = " ".join(item.split())
    if chosen and chosen not in (r.items or []):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "Choose what these files are for from the list."
        )
    if not files:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Choose at least one file.")
    if len(files) > MAX_FILES_PER_UPLOAD:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"Send up to {MAX_FILES_PER_UPLOAD} files at a time.",
        )
    count, used = await _received(session, r.id)
    firm_used = int(
        (
            await session.execute(
                select(func.coalesce(func.sum(ClientDocument.size), 0)).where(
                    ClientDocument.org_id == org.id
                )
            )
        ).scalar_one()
    )
    firm_cap = get_settings().client_documents_max_mb * 1024 * 1024
    known = set(
        (
            await session.execute(
                select(ClientDocument.sha256).where(ClientDocument.request_id == r.id)
            )
        )
        .scalars()
        .all()
    )
    # Check every file before storing any, so a bad one does not leave half an upload.
    ready: list[tuple[str, str, bytes, str]] = []
    already: list[str] = []
    for upload in files:
        name = safe_name(upload.filename)
        data = await upload.read(MAX_FILE_BYTES + 1)
        if len(data) > MAX_FILE_BYTES:
            raise HTTPException(
                status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                f"{name} is over {MAX_FILE_BYTES // (1024 * 1024)} MB.",
            )
        if not data:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"{name} is empty.")
        kind = sniff(name, data)
        if kind is None:
            raise HTTPException(
                status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                f"{name}: send a PDF, a photo (JPEG, PNG or WebP), Excel (.xlsx) or CSV file.",
            )
        digest = hashlib.sha256(data).hexdigest()
        if digest in known:
            already.append(name)
            continue
        known.add(digest)
        ready.append((name, kind, data, digest))
    size = sum(len(d) for _, _, d, _ in ready)
    if count + len(ready) > MAX_FILES_PER_REQUEST:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"This request can hold {MAX_FILES_PER_REQUEST} files. "
            "Ask your accountant for a new link.",
        )
    if used + size > MAX_REQUEST_BYTES or firm_used + size > firm_cap:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "There is no more room for files on this request. Ask your accountant for a new link.",
        )
    now = _now()
    sender = " ".join(sender_name.split())[:100]
    clean_note = " ".join(note.split())[:500]
    for name, kind, data, digest in ready:
        session.add(
            ClientDocument(
                org_id=org.id,
                client_id=c.id,
                request_id=r.id,
                filename=name,
                content_type=kind,
                size=len(data),
                sha256=digest,
                data=data,
                sender_name=sender,
                sender_note=clean_note,
                item=chosen or None,
                uploaded_at=now,
            )
        )
    if ready:
        r.last_upload_at = now
        who = sender or "The client"
        n = len(ready)
        add_activity(
            session,
            org_id=org.id,
            user_id=None,
            client_id=c.id,
            kind="documents_received",
            summary=f'{who} sent {n} file{"" if n == 1 else "s"} for "{r.title}"'
            + (f" ({chosen})" if chosen else ""),
        )
        await notify(
            session,
            org_id=org.id,
            to=[r.created_by, c.assigned_to],
            actor_id=None,
            kind="documents",
            title=f"{c.name} sent {n} file{'' if n == 1 else 's'}",
            body=r.title,
            link=f"client:{c.id}",
        )
    await session.commit()
    return UploadOut(
        received=[n for n, _, _, _ in ready], already_had=already, files_received=count + len(ready)
    )
