"""Monthly document requests (ADR 0069).

A firm sets, per client, what it needs every month ("Purchase and sales invoices,
{month}") and on which day. On that day the daily job makes the request for last
month's papers. If the client has an email address it is emailed the link; otherwise
the client's lead and the person who set the schedule get a bell notification to send
it (the link can be copied again from the client panel). Reminders (ADR 0068) follow.
"""

import logging
from datetime import UTC, date, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from gst_copilot.db.models import Client, DocumentRequest, DocumentSchedule, Organization
from gst_copilot.workspace.docreminders import reminder_email, upload_url
from gst_copilot.workspace.mailer import email_enabled, send_email
from gst_copilot.workspace.notify import notify

log = logging.getLogger("gst_copilot.docschedule")

MONTH = "{month}"


def previous_month(today: date) -> date:
    return date(today.year - 1, 12, 1) if today.month == 1 else date(today.year, today.month - 1, 1)


def title_for(template: str, today: date) -> str:
    """Fill in {month} with last month ("Nov 2026"): papers for a month come after it."""
    return template.replace(MONTH, previous_month(today).strftime("%b %Y")).strip()


def run_key(today: date) -> str:
    return today.strftime("%Y-%m")


def next_run(s: DocumentSchedule, today: date) -> date:
    """The next day this schedule makes a request."""
    this_month = date(today.year, today.month, s.day_of_month)
    if s.last_run_month != run_key(today) and today <= this_month:
        return this_month
    if s.last_run_month != run_key(today) and today > this_month:
        return today  # missed (job not run that day): it runs on the next job
    y, m = (today.year + 1, 1) if today.month == 12 else (today.year, today.month + 1)
    return date(y, m, s.day_of_month)


async def send_first_ask(
    session: AsyncSession, r: DocumentRequest, client: Client, firm: str
) -> bool:
    """Email a new request's link to the client. False when it could not be sent (no
    address, email off, or the link cannot be recovered)."""
    url = upload_url(r)
    if not (email_enabled() and client.contact_email and url):
        return False
    subject, body = reminder_email(r, client, firm, url, first=True)
    return await send_email(
        client.contact_email, subject, body, kind="client_request", org_id=r.org_id
    )


async def run_schedules(session: AsyncSession, now: datetime | None = None) -> dict[str, int]:
    """Make this month's requests that are due. Safe to run more than once a day."""
    from gst_copilot.api.document_requests import new_request

    now = now or datetime.now(UTC)
    today = now.date()
    key = run_key(today)
    rows = (
        await session.execute(
            select(DocumentSchedule, Client, Organization.name)
            .join(Client, Client.id == DocumentSchedule.client_id)
            .join(Organization, Organization.id == DocumentSchedule.org_id)
            .where(
                DocumentSchedule.active.is_(True),
                DocumentSchedule.day_of_month <= today.day,
                (DocumentSchedule.last_run_month.is_(None))
                | (DocumentSchedule.last_run_month != key),
                Client.is_active.is_(True),
                Organization.is_active.is_(True),
            )
            .order_by(DocumentSchedule.id)
        )
    ).all()
    out = {"created": 0, "emailed": 0, "skipped": 0}
    for sched, client, firm in rows:
        sched.last_run_month = key
        title = title_for(sched.title, today)
        already = (
            await session.execute(
                select(DocumentRequest.id).where(
                    DocumentRequest.client_id == client.id,
                    DocumentRequest.title == title,
                    DocumentRequest.closed_at.is_(None),
                    DocumentRequest.expires_at > now,
                )
            )
        ).first()
        if already is not None:  # someone already asked for these by hand
            out["skipped"] += 1
            continue
        r, _ = new_request(
            session,
            client,
            user_id=None,
            title=title,
            note=sched.note,
            days=sched.days_open,
            auto_remind=sched.auto_remind,
            now=now,
            items=list(sched.items or []),
        )
        await session.flush()
        out["created"] += 1
        sent = await send_first_ask(session, r, client, firm)
        if sent:
            out["emailed"] += 1
        people = [u for u in {client.assigned_to, sched.created_by} if u]
        if people:
            await notify(
                session,
                org_id=r.org_id,
                to=people,
                actor_id=None,
                kind="documents",
                title=f"Monthly request made: {client.name}, {title}",
                body=(
                    f"Emailed to {client.contact_email}."
                    if sent
                    else "Not emailed (no email address, or email is off): send the link "
                    "from the client panel."
                ),
                link=f"client:{client.id}",
            )
    await session.commit()
    log.info("document schedules run", extra={"fields": out})
    return out
