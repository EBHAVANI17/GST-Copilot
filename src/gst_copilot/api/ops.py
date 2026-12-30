"""Console views of the operations records (ADR 0053): Email log, jobs, errors."""

from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from gst_copilot.api.platform import PlatformAdmin
from gst_copilot.db.models import EmailOutbox, ErrorEvent, JobRun, Organization
from gst_copilot.db.session import get_session
from gst_copilot.ops.jobs import run
from gst_copilot.ops.outbox import resend, retry_due
from gst_copilot.workspace.mailer import deliver_now

router = APIRouter(prefix="/platform", tags=["platform"])
Session = Annotated[AsyncSession, Depends(get_session)]
JOBS = [
    ("due-reminders", "Due-date reminder emails"),
    ("retention-purge", "Data clean-up"),
    ("email-retry", "Resend failed email"),
]


def _iso(at: datetime | None) -> str | None:
    if at is None:
        return None
    return (at if at.tzinfo else at.replace(tzinfo=UTC)).isoformat()


def _aware(at: datetime | None) -> datetime | None:
    return None if at is None else at if at.tzinfo else at.replace(tzinfo=UTC)


class EmailRow(BaseModel):
    id: int
    to: str
    subject: str
    kind: str
    status: str
    attempts: int
    last_error: str | None
    firm_id: int | None
    firm_name: str | None
    created_at: str | None
    sent_at: str | None
    next_attempt_at: str | None
    can_retry: bool


class EmailLog(BaseModel):
    counts: dict[str, int]
    items: list[EmailRow]


def _row(e: EmailOutbox, firm: str | None) -> EmailRow:
    return EmailRow(
        id=e.id,
        to=e.to_addr,
        subject=e.subject,
        kind=e.kind,
        status=e.status,
        attempts=e.attempts,
        last_error=e.last_error,
        firm_id=e.org_id,
        firm_name=firm,
        created_at=_iso(e.created_at),
        sent_at=_iso(e.sent_at),
        next_attempt_at=_iso(e.next_attempt_at),
        can_retry=e.status in ("failed", "queued") and bool(e.body),
    )


@router.get("/emails", response_model=EmailLog)
async def email_log(
    principal: PlatformAdmin,
    session: Session,
    state: Literal["all", "sent", "failed", "gave_up", "queued"] = "all",
    q: Annotated[str | None, Query(max_length=100)] = None,
) -> EmailLog:
    since = datetime.now(UTC) - timedelta(days=30)
    counts = {
        k: n
        for k, n in (
            await session.execute(
                select(EmailOutbox.status, func.count())
                .where(EmailOutbox.created_at >= since)
                .group_by(EmailOutbox.status)
            )
        ).all()
    }
    stmt = (
        select(EmailOutbox, Organization.name)
        .outerjoin(Organization, Organization.id == EmailOutbox.org_id)
        .order_by(EmailOutbox.id.desc())
        .limit(200)
    )
    if state != "all":
        stmt = stmt.where(EmailOutbox.status == state)
    if q:
        like = f"%{q.strip().lower().replace('%', '').replace('_', '')}%"
        stmt = stmt.where(
            or_(
                func.lower(EmailOutbox.to_addr).like(like),
                func.lower(EmailOutbox.subject).like(like),
            )
        )
    items = [_row(e, firm) for e, firm in (await session.execute(stmt)).all()]
    return EmailLog(
        counts={k: counts.get(k, 0) for k in ("sent", "failed", "gave_up", "queued")}, items=items
    )


@router.post("/emails/{email_id}/retry", response_model=EmailRow)
async def retry_email(email_id: int, principal: PlatformAdmin, session: Session) -> EmailRow:
    e = await session.get(EmailOutbox, email_id)
    if e is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such email.")
    if not (e.status in ("failed", "queued") and e.body):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This email cannot be sent again: it was sent, or its content was removed after a "
            "day. Send a new invite or reset instead.",
        )
    await resend(session, e, deliver_now)
    firm = await session.get(Organization, e.org_id) if e.org_id else None
    return _row(e, firm.name if firm else None)


@router.post("/emails/retry-due")
async def retry_due_now(principal: PlatformAdmin, session: Session) -> dict[str, Any]:
    async def work() -> dict[str, Any]:
        return await retry_due(session, deliver_now)

    return await run("email-retry", datetime.now(UTC).isoformat(timespec="minutes"), work)


# ------------------------------------------------------------ for System status
class JobStatus(BaseModel):
    job: str
    label: str
    status: Literal["never", "ok", "failed", "running"]
    last_at: str | None
    last_ok_at: str | None
    result: dict[str, Any] | None
    error: str | None


class ErrorGroup(BaseModel):
    route: str
    method: str
    error_type: str
    count: int
    last_at: str | None
    last_message: str
    last_request_id: str | None


class OpsSummary(BaseModel):
    jobs: list[JobStatus]
    errors_24h: int
    error_groups: list[ErrorGroup]
    emails_failed_7d: int
    emails_gave_up_7d: int


async def ops_summary(session: AsyncSession) -> OpsSummary:
    now = datetime.now(UTC)
    jobs = []
    for key, label in JOBS:
        last = (
            (
                await session.execute(
                    select(JobRun).where(JobRun.job == key).order_by(JobRun.id.desc()).limit(1)
                )
            )
            .scalars()
            .first()
        )
        last_ok = (
            await session.execute(
                select(func.max(JobRun.finished_at)).where(JobRun.job == key, JobRun.status == "ok")
            )
        ).scalar_one_or_none()
        jobs.append(
            JobStatus(
                job=key,
                label=label,
                status=last.status if last else "never",
                last_at=_iso(last.finished_at or last.started_at) if last else None,
                last_ok_at=_iso(last_ok),
                result=last.result if last else None,
                error=last.error if last else None,
            )
        )
    day = now - timedelta(hours=24)
    rows = (
        (
            await session.execute(
                select(ErrorEvent)
                .where(ErrorEvent.created_at >= day)
                .order_by(ErrorEvent.id.desc())
            )
        )
        .scalars()
        .all()
    )
    groups: dict[tuple[str, str, str], ErrorGroup] = {}
    for e in rows:
        k = (e.method, e.route, e.error_type)
        if k not in groups:
            groups[k] = ErrorGroup(
                route=e.route,
                method=e.method,
                error_type=e.error_type,
                count=0,
                last_at=_iso(e.created_at),
                last_message=e.message,
                last_request_id=e.request_id,
            )
        groups[k].count += 1
    week = now - timedelta(days=7)
    by_status = dict(
        (
            await session.execute(
                select(EmailOutbox.status, func.count())
                .where(
                    EmailOutbox.created_at >= week, EmailOutbox.status.in_(("failed", "gave_up"))
                )
                .group_by(EmailOutbox.status)
            )
        ).all()
    )
    return OpsSummary(
        jobs=jobs,
        errors_24h=len(rows),
        error_groups=sorted(groups.values(), key=lambda g: -g.count)[:20],
        emails_failed_7d=by_status.get("failed", 0),
        emails_gave_up_7d=by_status.get("gave_up", 0),
    )


def job_check(token_set: bool, ops: OpsSummary) -> tuple[str, str, str]:
    """(status, detail, fix) for the Daily jobs check on System status."""
    if not token_set:
        return (
            "warn",
            "JOBS_TOKEN is not set, so the daily reminder, clean-up and email retry jobs "
            "cannot run.",
            "Set JOBS_TOKEN on the server, and the same value as the JOBS_TOKEN secret in "
            "GitHub with an APP_URL variable. See docs/deploy/email.md.",
        )
    rem = next(j for j in ops.jobs if j.job == "due-reminders")
    if rem.status == "never":
        return (
            "warn",
            "JOBS_TOKEN is set, but no reminder run has been recorded yet.",
            "The GitHub workflow daily-jobs runs at 07:47 IST. Run it by hand from the Actions "
            "tab to check it works.",
        )
    if rem.status == "failed":
        return ("bad", f"The last reminder run failed: {rem.error or 'unknown error'}.", "")
    last = _aware(datetime.fromisoformat(rem.last_ok_at)) if rem.last_ok_at else None
    if last is None or last < datetime.now(UTC) - timedelta(hours=36):
        return (
            "warn",
            "Reminders have not run successfully in the last day and a half.",
            "Check the daily-jobs workflow in GitHub Actions.",
        )
    return ("ok", "Daily jobs are running. See Background jobs below.", "")
