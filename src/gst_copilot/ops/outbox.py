"""Email outbox (ADR 0053): a record of every email, retries with back-off.

mailer.send_email writes a row, tries once, and marks it sent or failed. The
email-retry job (and the console's Retry) send failures again: after 5, 15 and 60
minutes, then 6 hours; after 5 attempts the email is given up. A sent email's body is
blanked at once, and an unsent one's after a day, because bodies hold sign-in links.
Writing these rows never stops an email: if the database write fails, the email is
still sent and the failure is logged.
"""

import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from gst_copilot.db.models import EmailOutbox
from gst_copilot.db.session import side_session

log = logging.getLogger("gst_copilot.outbox")
MAX_ATTEMPTS = 5
BACKOFF = [timedelta(minutes=5), timedelta(minutes=15), timedelta(hours=1), timedelta(hours=6)]
KEEP_UNSENT = timedelta(days=1)
Deliver = Callable[[str, str, str], Awaitable[str | None]]


def _now() -> datetime:
    return datetime.now(UTC)


def _short(error: str) -> str:
    return error.replace("\n", " ")[:300]


def _mark(row: EmailOutbox, error: str | None) -> None:
    row.attempts = (row.attempts or 0) + 1
    if error is None:
        row.status, row.sent_at, row.body = "sent", _now(), ""
        row.last_error, row.next_attempt_at = None, None
    elif row.attempts >= MAX_ATTEMPTS:
        row.status, row.body, row.next_attempt_at = "gave_up", "", None
        row.last_error = _short(error)
    else:
        row.status, row.last_error = "failed", _short(error)
        row.next_attempt_at = _now() + BACKOFF[min(row.attempts - 1, len(BACKOFF) - 1)]


async def record_and_send(
    deliver: Deliver, to: str, subject: str, body: str, kind: str, org_id: int | None
) -> bool:
    row_id: int | None = None
    try:
        async with side_session() as s:
            row = EmailOutbox(
                to_addr=to[:320],
                subject=subject[:300],
                body=body,
                kind=kind,
                org_id=org_id,
                status="queued",
                attempts=0,
            )
            s.add(row)
            await s.commit()
            row_id = row.id
    except Exception:
        log.warning("outbox: could not record email", exc_info=True)
    error = await deliver(to, subject, body)
    if row_id is not None:
        try:
            async with side_session() as s:
                saved = await s.get(EmailOutbox, row_id)
                if saved is not None:
                    _mark(saved, error)
                    await s.commit()
        except Exception:
            log.warning("outbox: could not update email", exc_info=True)
    return error is None


async def resend(session: AsyncSession, row: EmailOutbox, deliver: Deliver) -> bool:
    if not row.body:  # given up, or past a day: nothing left to send
        return False
    error = await deliver(row.to_addr, row.subject, row.body)
    _mark(row, error)
    await session.commit()
    return error is None


async def retry_due(session: AsyncSession, deliver: Deliver, limit: int = 100) -> dict[str, int]:
    """The email-retry job: resend failures that are due, expire old unsent bodies."""
    now = _now()
    expired = getattr(
        await session.execute(
            update(EmailOutbox)
            .where(
                EmailOutbox.status.in_(("queued", "failed")),
                EmailOutbox.created_at < now - KEEP_UNSENT,
            )
            .values(status="gave_up", body="", next_attempt_at=None)
        ),
        "rowcount",
        0,
    )
    await session.commit()
    rows = (
        (
            await session.execute(
                select(EmailOutbox)
                .where(EmailOutbox.status == "failed", EmailOutbox.next_attempt_at <= now)
                .order_by(EmailOutbox.next_attempt_at)
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )
    sent = 0
    for row in rows:
        sent += await resend(session, row, deliver)
    return {"retried": len(rows), "sent": sent, "failed": len(rows) - sent, "expired": expired}
