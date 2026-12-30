"""Notice Desk: read a GST notice, track its reply deadline, draft the reply (M13, ADR 0037).

An uploaded notice is read in memory. Only the facts the firm saves (form, reference,
dates, period, amount, provisions, its own summary) and its reply draft are stored.
"""

import io
from datetime import date
from decimal import Decimal
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from gst_copilot.api.clients import _check_assignee, get_client
from gst_copilot.db.models import Client, ComplianceTask, Notice
from gst_copilot.db.session import get_session
from gst_copilot.notices.forms import FORMS, form_info
from gst_copilot.notices.parse import parse_notice
from gst_copilot.notices.reply import draft_reply, law_extracts
from gst_copilot.workspace.access import visible_clients
from gst_copilot.workspace.activity import add_activity
from gst_copilot.workspace.deps import CurrentUser, Manager, Principal
from gst_copilot.workspace.notify import notify

router = APIRouter(prefix="/notices", tags=["notices"])
Session = Annotated[AsyncSession, Depends(get_session)]
MAX_BYTES = 10 * 1024 * 1024
DISCLAIMER = (
    "Read from the notice by pattern matching: check every field against the notice. "
    "Form descriptions and usual reply periods are hints, not verified against the law."
)


class FormOut(BaseModel):
    form: str
    title: str
    provisions: list[str]
    reply_form: str | None
    typical_days: int | None
    working_days: bool
    is_order: bool
    checklist: list[str]
    verified: bool


def _form_out(code: str | None) -> FormOut | None:
    info = form_info(code)
    if info is None:
        return None
    return FormOut(
        form=info.form,
        title=info.title,
        provisions=list(info.provisions),
        reply_form=info.reply_form,
        typical_days=info.typical_days,
        working_days=info.working_days,
        is_order=info.is_order,
        checklist=list(info.checklist),
        verified=info.verified,
    )


@router.get("/forms", response_model=list[FormOut])
async def list_forms(principal: CurrentUser) -> list[FormOut]:
    return [f for code in FORMS if (f := _form_out(code)) is not None]


class ReadOut(BaseModel):
    form: str | None
    form_info: FormOut | None
    din: str | None
    reference_no: str | None
    gstin: str | None
    issued_on: date | None
    reply_due: date | None
    reply_due_source: str
    period: str | None
    sections: list[str]
    rules: list[str]
    amounts: list[str]
    amount: str | None
    client_id: int | None  # the firm's client with the GSTIN in the notice, if any
    warnings: list[str]
    disclaimer: str = DISCLAIMER


@router.post("/read", response_model=ReadOut)
async def read_notice(
    principal: CurrentUser,
    session: Session,
    file: Annotated[UploadFile | None, File(description="The notice as PDF or text")] = None,
    text: Annotated[str | None, Form(max_length=200_000)] = None,
) -> ReadOut:
    """Read a notice and return what was found. Nothing is stored."""
    if file is not None:
        data = await file.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise HTTPException(413, "Larger than 10 MB.")
        if data[:5] == b"%PDF-":
            from pypdf import PdfReader
            from pypdf.errors import PdfReadError

            try:
                reader = PdfReader(io.BytesIO(data))
                text = "\n".join(p.extract_text() or "" for p in reader.pages[:30])
            except (PdfReadError, ValueError):
                raise HTTPException(422, "Could not read this PDF.") from None
        else:
            text = data.decode("utf-8", errors="replace")
    if not text or not text.strip():
        raise HTTPException(
            422,
            "No text found. A scanned notice has no text layer: paste its text instead.",
        )
    facts = parse_notice(text)
    client_id = None
    if facts.gstin:
        stmt = select(Client.id).where(
            Client.org_id == principal.org.id, Client.gstin == facts.gstin
        )
        vis = visible_clients(principal)
        if vis is not None:
            stmt = stmt.where(vis)
        client_id = (await session.execute(stmt)).scalars().first()
        if client_id is None:
            facts.warnings.append(f"GSTIN {facts.gstin} is not one of your clients.")
    return ReadOut(
        form=facts.form,
        form_info=_form_out(facts.form),
        din=facts.din,
        reference_no=facts.reference_no,
        gstin=facts.gstin,
        issued_on=facts.issued_on,
        reply_due=facts.reply_due,
        reply_due_source=facts.reply_due_source,
        period=facts.period,
        sections=facts.sections,
        rules=facts.rules,
        amounts=[f"{a:.2f}" for a in facts.amounts],
        amount=f"{facts.amount_demanded:.2f}" if facts.amount_demanded is not None else None,
        client_id=client_id,
        warnings=facts.warnings,
    )


class NoticeIn(BaseModel):
    client_id: int
    form: str | None = Field(default=None, max_length=20)
    reference_no: str | None = Field(default=None, max_length=60)
    din: str | None = Field(default=None, max_length=30)
    issued_on: date | None = None
    reply_due: date | None = None
    period: str | None = Field(default=None, max_length=60)
    amount: Decimal | None = Field(default=None, ge=0, max_digits=16, decimal_places=2)
    sections: list[str] = Field(default_factory=list, max_length=50)
    rules: list[str] = Field(default_factory=list, max_length=50)
    summary: str | None = Field(default=None, max_length=5000)
    assignee_id: int | None = None  # who replies; default: the client's lead, else you


class NoticeUpdate(BaseModel):
    form: str | None = Field(default=None, max_length=20)
    reference_no: str | None = Field(default=None, max_length=60)
    din: str | None = Field(default=None, max_length=30)
    issued_on: date | None = None
    reply_due: date | None = None
    period: str | None = Field(default=None, max_length=60)
    amount: Decimal | None = Field(default=None, ge=0, max_digits=16, decimal_places=2)
    summary: str | None = Field(default=None, max_length=5000)
    status: Literal["open", "replied", "hearing", "closed"] | None = None
    hearing_on: date | None = None
    reply_draft: str | None = Field(default=None, max_length=100_000)


class NoticeOut(BaseModel):
    id: int
    client_id: int
    client_name: str
    task_id: int | None
    form: str | None
    form_title: str | None
    reference_no: str | None
    din: str | None
    issued_on: date | None
    reply_due: date | None
    days_left: int | None  # negative: overdue
    period: str | None
    amount: str | None
    sections: list[str]
    rules: list[str]
    summary: str | None
    status: str
    hearing_on: date | None
    reply_draft: str | None
    assignee_id: int | None
    updated_at: Any = None

    @classmethod
    def of(cls, n: Notice, client_name: str, assignee_id: int | None) -> "NoticeOut":
        info = form_info(n.form)
        days = (n.reply_due - date.today()).days if n.reply_due else None
        return cls(
            id=n.id,
            client_id=n.client_id,
            client_name=client_name,
            task_id=n.task_id,
            form=n.form,
            form_title=info.title if info else None,
            reference_no=n.reference_no,
            din=n.din,
            issued_on=n.issued_on,
            reply_due=n.reply_due,
            days_left=days,
            period=n.period,
            amount=f"{n.amount:.2f}" if n.amount is not None else None,
            sections=list(n.sections or []),
            rules=list(n.rules or []),
            summary=n.summary,
            status=n.status,
            hearing_on=n.hearing_on,
            reply_draft=n.reply_draft,
            assignee_id=assignee_id,
            updated_at=n.updated_at,
        )


def _label(n: Notice) -> str:
    return " ".join(x for x in (n.form or "Notice", n.reference_no or "") if x)


async def _notice(
    session: AsyncSession, principal: Principal, notice_id: int
) -> tuple[Notice, Client]:
    n = await session.get(Notice, notice_id)
    if n is None or n.org_id != principal.org.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such notice.")
    c = await get_client(session, principal, n.client_id)  # 404 if hidden from the caller
    return n, c


async def _assignee(session: AsyncSession, n: Notice) -> int | None:
    if n.task_id is None:
        return None
    t = await session.get(ComplianceTask, n.task_id)
    return t.assignee_id if t else None


@router.get("", response_model=list[NoticeOut])
async def list_notices(
    principal: CurrentUser,
    session: Session,
    status_: Annotated[str | None, Query(alias="status")] = None,
    client_id: int | None = None,
    open_only: bool = False,
) -> list[NoticeOut]:
    stmt = (
        select(Notice, Client.name, ComplianceTask.assignee_id)
        .join(Client, Client.id == Notice.client_id)
        .outerjoin(ComplianceTask, ComplianceTask.id == Notice.task_id)
        .where(Notice.org_id == principal.org.id)
        .order_by(Notice.reply_due.is_(None), Notice.reply_due, Notice.id)
    )
    vis = visible_clients(principal)
    if vis is not None:
        stmt = stmt.where(vis)
    if status_:
        stmt = stmt.where(Notice.status == status_)
    if open_only:
        stmt = stmt.where(Notice.status.in_(("open", "hearing")))
    if client_id is not None:
        stmt = stmt.where(Notice.client_id == client_id)
    rows = (await session.execute(stmt.limit(500))).all()
    return [NoticeOut.of(n, name, assignee) for n, name, assignee in rows]


@router.post("", response_model=NoticeOut, status_code=201)
async def create_notice(body: NoticeIn, principal: CurrentUser, session: Session) -> NoticeOut:
    """Save a notice and open a reply task due on the reply date."""
    c = await get_client(session, principal, body.client_id)
    assignee = body.assignee_id or c.assigned_to or principal.user.id
    if not principal.at_least("manager") and assignee != principal.user.id and body.assignee_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only managers assign work to others.")
    await _check_assignee(session, principal, assignee)
    info = form_info(body.form)
    if info is not None:
        body.form = info.form  # "asmt 10" is stored as "ASMT-10"
    n = Notice(
        org_id=principal.org.id,
        created_by=principal.user.id,
        status="open",
        **body.model_dump(exclude={"assignee_id"}),
    )
    session.add(n)
    await session.flush()
    t = ComplianceTask(
        org_id=principal.org.id,
        client_id=c.id,
        title=f"Reply to {_label(n)}"[:300],
        kind="notice",
        period=f"N{n.id}",
        due_date=body.reply_due,
        status="todo",
        priority="high",
        assignee_id=assignee,
        created_by=principal.user.id,
        notes=body.summary,
    )
    session.add(t)
    await session.flush()
    n.task_id = t.id
    add_activity(
        session,
        org_id=principal.org.id,
        user_id=principal.user.id,
        client_id=c.id,
        task_id=t.id,
        kind="notice.created",
        summary=f"{principal.user.full_name} logged {_label(n)} for {c.name}"
        + (f", reply due {body.reply_due:%d %b %Y}" if body.reply_due else ""),
    )
    await notify(
        session,
        org_id=principal.org.id,
        to=[assignee],
        actor_id=principal.user.id,
        kind="notice.assigned",
        title=f"{principal.user.full_name} gave you {_label(n)} to reply to",
        body=c.name + (f", reply due {body.reply_due:%d %b %Y}" if body.reply_due else ""),
        link=f"task:{t.id}",
    )
    await session.commit()
    await session.refresh(n)
    return NoticeOut.of(n, c.name, assignee)


@router.get("/{notice_id}", response_model=NoticeOut)
async def get_notice(notice_id: int, principal: CurrentUser, session: Session) -> NoticeOut:
    n, c = await _notice(session, principal, notice_id)
    return NoticeOut.of(n, c.name, await _assignee(session, n))


@router.patch("/{notice_id}", response_model=NoticeOut)
async def update_notice(
    notice_id: int, body: NoticeUpdate, principal: CurrentUser, session: Session
) -> NoticeOut:
    n, c = await _notice(session, principal, notice_id)
    changes = body.model_dump(exclude_unset=True)
    old_status = n.status
    for key, value in changes.items():
        setattr(n, key, value)
    task = await session.get(ComplianceTask, n.task_id) if n.task_id else None
    if task is not None:
        if "reply_due" in changes:
            task.due_date = n.reply_due
        if n.status in ("replied", "closed"):
            task.status = "done"
        elif old_status in ("replied", "closed") and task.status == "done":
            task.status = "in_progress"
    if "status" in changes and n.status != old_status:
        add_activity(
            session,
            org_id=principal.org.id,
            user_id=principal.user.id,
            client_id=c.id,
            task_id=n.task_id,
            kind="notice.status",
            summary=f"{principal.user.full_name} marked {_label(n)} for {c.name} as {n.status}",
        )
    await session.commit()
    await session.refresh(n)
    return NoticeOut.of(n, c.name, task.assignee_id if task else None)


@router.delete("/{notice_id}", status_code=204)
async def delete_notice(notice_id: int, principal: Manager, session: Session) -> None:
    n, c = await _notice(session, principal, notice_id)
    if n.task_id:
        task = await session.get(ComplianceTask, n.task_id)
        if task is not None:
            await session.delete(task)
    await session.delete(n)
    add_activity(
        session,
        org_id=principal.org.id,
        user_id=principal.user.id,
        client_id=c.id,
        kind="notice.deleted",
        summary=f"{principal.user.full_name} deleted {_label(n)} for {c.name}",
    )
    await session.commit()


class DraftOut(BaseModel):
    reply_draft: str
    law_found: list[str]  # provisions quoted from the indexed law
    law_missing: list[str]  # cited but not in the index


@router.post("/{notice_id}/draft", response_model=DraftOut)
async def draft(notice_id: int, principal: CurrentUser, session: Session) -> DraftOut:
    """Build a first draft of the reply and save it on the notice (replaces the old one)."""
    n, c = await _notice(session, principal, notice_id)
    law = await law_extracts(session, list(n.sections or []), list(n.rules or []), n.issued_on)
    text = draft_reply(
        form=n.form,
        reference_no=n.reference_no,
        din=n.din,
        issued_on=n.issued_on,
        period=n.period,
        sections=list(n.sections or []),
        rules=list(n.rules or []),
        client_name=c.name,
        client_gstin=c.gstin,
        firm_name=principal.org.name,
        summary=n.summary,
        law=law,
    )
    n.reply_draft = text
    found = [x.ref for x in law]
    cited = [f"Section {s.split('(')[0]}" for s in n.sections or []] + [
        f"Rule {r.split('(')[0]}" for r in n.rules or []
    ]
    missing = sorted({x for x in cited if x not in found})
    add_activity(
        session,
        org_id=principal.org.id,
        user_id=principal.user.id,
        client_id=c.id,
        task_id=n.task_id,
        kind="notice.draft",
        summary=f"{principal.user.full_name} drafted a reply to {_label(n)} for {c.name}",
    )
    await session.commit()
    return DraftOut(reply_draft=text, law_found=found, law_missing=missing)
