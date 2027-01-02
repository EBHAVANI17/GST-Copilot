"""Reminders to clients about documents the firm asked for (ADR 0068).

Each day, an open request whose client has an email address, and that has been quiet
(no upload and no reminder) for QUIET_DAYS, gets a short email carrying its upload link,
up to MAX_AUTO reminders. Staff can also send one at once from the client panel.
Run by the daily job (POST /internal/jobs/document-reminders) or by hand:
    python -m gst_copilot.workspace send-document-reminders
"""

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from gst_copilot.db.models import Client, DocumentRequest, Organization
from gst_copilot.workspace import twofactor
from gst_copilot.workspace.activity import add_activity
from gst_copilot.workspace.mailer import email_enabled, link, send_email

log = logging.getLogger("gst_copilot.docreminders")

QUIET_DAYS = 3  # days with no upload and no reminder before the next one
MAX_AUTO = 3  # automatic reminders per request; staff can still send more by hand
MANUAL_GAP = timedelta(hours=12)  # at most one reminder by hand in this time


def _aware(d: datetime | None) -> datetime | None:
    return d if d is None or d.tzinfo else d.replace(tzinfo=UTC)


def upload_url(r: DocumentRequest) -> str | None:
    """The request's upload link, if it can be recovered (None for links made before
    reminders existed, or sealed under another SECRET_KEY)."""
    token = twofactor.unseal(r.link_sealed) if r.link_sealed else None
    return link(f"/ui/upload.html#{token}") if token else None


def reminder_email(
    r: DocumentRequest,
    client: Client,
    firm: str,
    url: str,
    received: int = 0,
    *,
    first: bool = False,
    missing: list[str] | None = None,
) -> tuple[str, str]:
    """The email for a request: the first ask (monthly requests, ADR 0069) or a reminder."""
    expires = _aware(r.expires_at)
    assert expires is not None
    hello = client.contact_name or client.name
    sent = (
        f"Thank you for the {received} file{'s' if received != 1 else ''} sent so far. "
        if received
        else ""
    )
    items = list(r.items or [])
    # ADR 0072: a first ask lists the whole checklist; a reminder only what is missing.
    wanted = items if first else (missing if missing is not None else items)
    listed = ""
    if wanted:
        head = "What is needed:" if first or len(wanted) == len(items) else "Still needed:"
        listed = f"\n{head}\n" + "".join(f"  - {i}\n" for i in wanted)
        done = [i for i in items if i not in wanted]
        if done:
            listed += "Already received, thank you:\n" + "".join(f"  - {i}\n" for i in done)
    body = (
        f"Hello {hello},\n\n"
        + (f"{firm} needs: {r.title}\n" if first else f"{firm} is waiting for: {r.title}\n")
        + listed
        + (f"\nTheir note: {r.note}\n" if r.note else "")
        + f"\n{sent}You can send the documents from your phone or computer with this secure "
        "link. No sign-in is needed:\n\n"
        f"{url}\n\n"
        f"The link is open until {expires:%d %B %Y}. "
        + ("" if first else "If you have already sent everything, you can ignore this email. ")
        + f"For questions, contact {firm} directly.\n\n"
        "Sent by GST Copilot on behalf of your accountant.\n"
    )
    return (f"{firm} needs {r.title}" if first else f"Reminder: {firm} needs {r.title}"), body


async def send_reminder(
    session: AsyncSession,
    r: DocumentRequest,
    client: Client,
    firm: str,
    *,
    received: int,
    actor_id: int | None,
    now: datetime,
    missing: list[str] | None = None,
) -> bool:
    """Email one reminder and record it. False when it could not be sent."""
    url = upload_url(r)
    if not url or not client.contact_email:
        return False
    subject, body = reminder_email(r, client, firm, url, received, missing=missing)
    if not await send_email(
        client.contact_email, subject, body, kind="client_reminder", org_id=r.org_id
    ):
        return False
    r.reminders_sent += 1
    r.last_reminder_at = now
    add_activity(
        session,
        org_id=r.org_id,
        user_id=actor_id,
        client_id=client.id,
        kind="document_request",
        summary=f'Reminded {client.name} by email about "{r.title}"'
        + ("" if actor_id else " (automatic)"),
    )
    return True


async def send_document_reminders(session: AsyncSession, now: datetime | None = None) -> int:
    """The daily run. Returns how many reminders were sent."""
    if not email_enabled():
        return 0
    from gst_copilot.api.document_requests import _file_counts

    now = now or datetime.now(UTC)
    quiet = now - timedelta(days=QUIET_DAYS)
    rows = (
        await session.execute(
            select(DocumentRequest, Client, Organization.name)
            .join(Client, Client.id == DocumentRequest.client_id)
            .join(Organization, Organization.id == DocumentRequest.org_id)
            .where(
                DocumentRequest.closed_at.is_(None),
                DocumentRequest.expires_at > now,
                DocumentRequest.auto_remind.is_(True),
                DocumentRequest.link_sealed.is_not(None),
                DocumentRequest.reminders_sent < MAX_AUTO,
                DocumentRequest.created_at <= quiet,
                Client.is_active.is_(True),
                Client.contact_email.is_not(None),
                Client.contact_email != "",
                Organization.is_active.is_(True),
            )
            .order_by(DocumentRequest.id)
        )
    ).all()
    due = [
        (r, c, firm)
        for r, c, firm in rows
        if all(
            (t := _aware(x)) is None or t <= quiet for x in (r.last_upload_at, r.last_reminder_at)
        )
    ]
    counts = await _file_counts(session, [r.id for r, _, _ in due])
    sent = 0
    for r, c, firm in due:
        count = counts.get(r.id)
        missing = count.missing(list(r.items or [])) if count else list(r.items or [])
        if r.items and not missing:
            continue  # ADR 0072: every checklist item has arrived
        if await send_reminder(
            session,
            r,
            c,
            firm,
            received=count.total if count else 0,
            actor_id=None,
            now=now,
            missing=missing,
        ):
            sent += 1
    await session.commit()
    log.info("document reminders sent", extra={"fields": {"emails": sent}})
    return sent
