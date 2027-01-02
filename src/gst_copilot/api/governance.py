"""The firm's data: retention, export, member erasure and firm deletion (M11, ADR 0035).

India's DPDP Act gives people the right to a copy of their data and to have it erased;
firms in turn need to answer such requests and to leave a vendor with their data.
"""

import hmac
import json
import secrets
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from gst_copilot import __version__
from gst_copilot.db.models import (
    Activity,
    AskLog,
    Base,
    Client,
    ClientDocument,
    ClientMember,
    ComplianceTask,
    DocumentRequest,
    DocumentSchedule,
    Filing,
    FilingNote,
    Notice,
    Organization,
    RateEntry,
    SupportTicket,
    TaskComment,
    TicketAttachment,
    TicketMessage,
    User,
    UserIdentity,
)
from gst_copilot.db.session import get_session
from gst_copilot.workspace import twofactor
from gst_copilot.workspace.activity import add_activity
from gst_copilot.workspace.deps import CSRF_COOKIE, ROLE_RANK, SESSION_COOKIE, Admin, Owner
from gst_copilot.workspace.schemas import UserOut
from gst_copilot.workspace.security import hash_password_async, verify_password_async

router = APIRouter(prefix="/org", tags=["data"])
Session = Annotated[AsyncSession, Depends(get_session)]

# Never leave the server, not even in an export.
SECRET_COLUMNS = {"password_hash", "totp_secret", "totp_last_step", "recovery_codes"}


def _value(v: Any) -> Any:
    if isinstance(v, datetime | date):
        return v.isoformat()
    if isinstance(v, Decimal):
        return str(v)
    return v


def _row(obj: Base) -> dict[str, Any]:
    return {
        c.name: _value(getattr(obj, c.key))
        for c in obj.__table__.columns
        if c.name not in SECRET_COLUMNS
    }


@router.get("/export")
async def export_firm(principal: Owner, session: Session) -> Response:
    """Everything the firm has stored here, as one JSON file (owner only)."""
    org = principal.org
    oid, slug = org.id, org.slug
    uid, uname = principal.user.id, principal.user.full_name

    async def rows(model: Any, *where: Any) -> list[dict[str, Any]]:
        result = await session.execute(select(model).where(*where).order_by(model.id))
        return [_row(r) for r in result.scalars()]

    client_ids = select(Client.id).where(Client.org_id == oid)
    task_ids = select(ComplianceTask.id).where(ComplianceTask.org_id == oid)
    data: dict[str, Any] = {
        "exported_at": datetime.now(UTC).isoformat(),
        "app_version": __version__,
        "organization": _row(org),
        "users": await rows(User, User.org_id == oid),
        "clients": await rows(Client, Client.org_id == oid),
        "client_members": await rows(ClientMember, ClientMember.client_id.in_(client_ids)),
        "tasks": await rows(ComplianceTask, ComplianceTask.org_id == oid),
        "task_comments": await rows(TaskComment, TaskComment.task_id.in_(task_ids)),
        "notices": await rows(Notice, Notice.org_id == oid),
        "filings": await rows(Filing, Filing.org_id == oid),
        "filing_notes": await rows(FilingNote, FilingNote.org_id == oid),
        "rates": await rows(RateEntry, RateEntry.org_id == oid),
        "support_tickets": await rows(SupportTicket, SupportTicket.org_id == oid),
        # The platform's internal notes are not the firm's data.
        "support_messages": await rows(
            TicketMessage, TicketMessage.org_id == oid, TicketMessage.internal.is_(False)
        ),
        # Attached files are listed, not included: download them from the ticket.
        "support_attachments": [
            {
                "id": a.id,
                "ticket_id": a.ticket_id,
                "filename": a.filename,
                "content_type": a.content_type,
                "size": a.size,
                "created_at": _value(a.created_at),
            }
            for a in (
                await session.execute(
                    select(
                        TicketAttachment.id,
                        TicketAttachment.ticket_id,
                        TicketAttachment.filename,
                        TicketAttachment.content_type,
                        TicketAttachment.size,
                        TicketAttachment.created_at,
                    )
                    .join(TicketMessage, TicketMessage.id == TicketAttachment.message_id)
                    .where(TicketAttachment.org_id == oid, TicketMessage.internal.is_(False))
                    .order_by(TicketAttachment.id)
                )
            ).all()
        ],
        # ADR 0067: requests without their link hashes; files listed, not included.
        "document_requests": [
            {k: v for k, v in r.items() if k not in ("token_hash", "link_sealed")}
            for r in await rows(DocumentRequest, DocumentRequest.org_id == oid)
        ],
        "client_documents": [
            {
                "id": d.id,
                "client_id": d.client_id,
                "request_id": d.request_id,
                "filename": d.filename,
                "content_type": d.content_type,
                "size": d.size,
                "sha256": d.sha256,
                "sender_name": d.sender_name,
                "item": d.item,
                "uploaded_at": _value(d.uploaded_at),
                "reviewed_at": _value(d.reviewed_at),
                "reviewed_by": d.reviewed_by,
            }
            for d in (
                await session.execute(
                    select(
                        ClientDocument.id,
                        ClientDocument.client_id,
                        ClientDocument.request_id,
                        ClientDocument.filename,
                        ClientDocument.content_type,
                        ClientDocument.size,
                        ClientDocument.sha256,
                        ClientDocument.sender_name,
                        ClientDocument.item,
                        ClientDocument.uploaded_at,
                        ClientDocument.reviewed_at,
                        ClientDocument.reviewed_by,
                    )
                    .where(ClientDocument.org_id == oid)
                    .order_by(ClientDocument.id)
                )
            ).all()
        ],
        "document_schedules": await rows(DocumentSchedule, DocumentSchedule.org_id == oid),
        "activity": await rows(Activity, Activity.org_id == oid),
    }
    try:
        async with session.begin_nested():  # a failure here undoes only this query
            result = await session.execute(
                select(
                    AskLog.id,
                    AskLog.created_at,
                    AskLog.user_id,
                    AskLog.client_id,
                    AskLog.question,
                    AskLog.answer,
                    AskLog.cited,
                    AskLog.feedback,
                    AskLog.feedback_note,
                )
                .where(AskLog.org_id == oid)
                .order_by(AskLog.id)
            )
            data["ask_logs"] = [{k: _value(v) for k, v in r._mapping.items()} for r in result]
    except DBAPIError:  # no search index tables on this database
        data["ask_logs"] = []
    add_activity(
        session,
        org_id=oid,
        user_id=uid,
        kind="org.exported",
        summary=f"{uname} exported the firm's data",
    )
    await session.commit()
    stamp = datetime.now(UTC).strftime("%Y%m%d")
    return Response(
        json.dumps(data, ensure_ascii=False, indent=1),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{slug}-export-{stamp}.json"'},
    )


class RetentionIn(BaseModel):
    # Days to keep activity and Ask Law logs; 0 = the platform default.
    retention_days: int = Field(ge=0, le=3650)


@router.put("/retention", status_code=204)
async def set_retention(body: RetentionIn, principal: Owner, session: Session) -> None:
    if 0 < body.retention_days < 30:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Keep data at least 30 days.")
    principal.org.retention_days = body.retention_days or None
    add_activity(
        session,
        org_id=principal.org.id,
        user_id=principal.user.id,
        kind="org.updated",
        summary=f"{principal.user.full_name} set data retention to "
        + (f"{body.retention_days} days" if body.retention_days else "the platform default"),
    )
    await session.commit()


@router.post("/users/{user_id}/erase", response_model=UserOut)
async def erase_member(user_id: int, principal: Admin, session: Session) -> UserOut:
    """Erase a former member's personal data (name, email, sign-in) for good.

    Their tasks, comments and activity stay with the firm, credited to "Former member".
    The seat is freed. This cannot be undone."""
    user = await session.get(User, user_id)
    if user is None or user.org_id != principal.org.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such user in your firm.")
    if user.id == principal.user.id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "You cannot erase yourself.")
    if not principal.at_least("owner") and ROLE_RANK[user.role] >= principal.rank:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You cannot change a user of equal rank.")
    if user.role == "owner":
        raise HTTPException(status.HTTP_409_CONFLICT, "Make them a non-owner first.")
    user.full_name = f"Former member #{user.id}"
    user.email = f"erased-{user.id}-{secrets.token_hex(4)}@erased.invalid"
    user.password_hash = await hash_password_async(secrets.token_urlsafe(32))
    user.is_active = False
    user.token_version += 1
    user.totp_enabled = False
    user.totp_secret = None
    user.totp_last_step = None
    user.recovery_codes = None
    user.email_reminders = False
    user.last_login_at = None
    await session.execute(delete(ClientMember).where(ClientMember.user_id == user.id))
    await session.execute(delete(UserIdentity).where(UserIdentity.user_id == user.id))
    add_activity(
        session,
        org_id=principal.org.id,
        user_id=principal.user.id,
        kind="user.erased",
        summary=f"{principal.user.full_name} erased the personal data of member #{user.id}",
    )
    await session.commit()
    return UserOut.of(user)


class DeleteFirm(BaseModel):
    confirm_name: str = Field(max_length=200)  # the firm's name, typed out
    password: str = Field(max_length=200)
    code: str | None = Field(default=None, max_length=20)  # when 2FA is on


@router.post("/delete", status_code=204)
async def delete_firm(
    body: DeleteFirm, principal: Owner, session: Session, response: Response
) -> None:
    """Delete the firm and everything in it: members, clients, tasks, rates, activity and
    Ask Law logs. Immediate and permanent; export first."""
    org, user = principal.org, principal.user
    if not hmac.compare_digest(body.confirm_name.strip().casefold(), org.name.casefold()):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Type the firm's name exactly.")
    if not await verify_password_async(body.password, user.password_hash):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Password is wrong.")
    if user.totp_enabled:
        secret = twofactor.unseal(user.totp_secret) if user.totp_secret else None
        ok = bool(body.code) and (
            (
                secret is not None
                and twofactor.verify_code(secret, body.code or "", user.totp_last_step) is not None
            )
            or twofactor.use_recovery_code(body.code or "", user.recovery_codes) is not None
        )
        if not ok:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Wrong two-factor code.")
    # Ask Law logs cascade with the firm in the database (ondelete=CASCADE).
    await session.execute(delete(Organization).where(Organization.id == org.id))
    await session.commit()
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.delete_cookie(CSRF_COOKIE, path="/")
