"""Run the worker's daily jobs from an HTTP call, for hosts with no background worker.

Google Cloud Scheduler (or any cron) calls, once a day:
    POST /internal/jobs/due-reminders     employees' overdue and due-soon email
    POST /internal/jobs/document-reminders  monthly requests, then reminders (ADR 0068, 0069)
    POST /internal/jobs/retention-purge   delete history past each firm's retention
    POST /internal/jobs/email-retry       resend failed email that is due (ADR 0053)
    POST /internal/jobs/quality-report    the last day's answer quality (ADR 0063)
with "Authorization: Bearer $JOBS_TOKEN". Without JOBS_TOKEN the routes answer 404.
"""

import hmac
import logging
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from gst_copilot.config import get_settings
from gst_copilot.db.session import get_session
from gst_copilot.ops.jobs import run
from gst_copilot.ops.outbox import retry_due
from gst_copilot.workspace.mailer import deliver_now

router = APIRouter(prefix="/internal/jobs", tags=["jobs"], include_in_schema=False)
log = logging.getLogger("gst_copilot.jobs")
Session = Annotated[AsyncSession, Depends(get_session)]


def _check(authorization: str | None) -> None:
    token = get_settings().jobs_token
    if not token:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not Found")
    given = (authorization or "").removeprefix("Bearer ").strip()
    if not hmac.compare_digest(given.encode(), token.encode()):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Bad job token.")


def _today() -> str:
    return datetime.now(UTC).date().isoformat()


@router.post("/due-reminders")
async def due_reminders(
    session: Session,
    authorization: Annotated[str | None, Header()] = None,
    force: bool = False,
) -> dict[str, Any]:
    """Once a day: a second call the same day is skipped unless force=true (ADR 0053)."""
    _check(authorization)
    from gst_copilot.workspace.reminders import send_due_reminders

    async def work() -> dict[str, Any]:
        return {"sent": await send_due_reminders(session)}

    out = await run("due-reminders", _today(), work, once=not force)
    log.info("job due-reminders", extra={"fields": out})
    return out


@router.post("/document-reminders")
async def document_reminders(
    session: Session,
    authorization: Annotated[str | None, Header()] = None,
    force: bool = False,
) -> dict[str, Any]:
    """Once a day: remind clients about documents the firm is still waiting for."""
    _check(authorization)
    from gst_copilot.workspace.docreminders import send_document_reminders
    from gst_copilot.workspace.docschedule import run_schedules

    async def work() -> dict[str, Any]:
        # Monthly requests first (ADR 0069), then reminders for everything open.
        made = await run_schedules(session)
        return {"monthly": made, "sent": await send_document_reminders(session)}

    out = await run("document-reminders", _today(), work, once=not force)
    log.info("job document-reminders", extra={"fields": out})
    return out


@router.post("/retention-purge")
async def retention_purge(
    session: Session,
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, Any]:
    _check(authorization)
    from gst_copilot.workspace.retention import purge_expired

    async def work() -> dict[str, Any]:
        return {"removed": await purge_expired(session)}

    out = await run("retention-purge", _today(), work)
    log.info("job retention-purge", extra={"fields": out})
    return out


@router.post("/email-retry")
async def email_retry(
    session: Session,
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, Any]:
    _check(authorization)

    async def work() -> dict[str, Any]:
        return await retry_due(session, deliver_now)

    out = await run("email-retry", datetime.now(UTC).isoformat(timespec="minutes"), work)
    log.info("job email-retry", extra={"fields": out})
    return out


@router.post("/quality-report")
async def quality_report(
    session: Session,
    authorization: Annotated[str | None, Header()] = None,
    hours: float = 24,
) -> dict[str, Any]:
    """Aggregates only (rates, latency): no question or answer text leaves the server.
    A breached limit notifies the platform admins (ADR 0063)."""
    _check(authorization)
    from dataclasses import asdict
    from datetime import timedelta

    from sqlalchemy import func, select

    from gst_copilot.api.platform import admin_emails
    from gst_copilot.db.models import User
    from gst_copilot.evals.online import build
    from gst_copilot.workspace.notify import notify

    async def work() -> dict[str, Any]:
        report, _ = await build(session, datetime.now(UTC) - timedelta(hours=max(1, hours)))
        notified = 0
        if report.breaches:
            names = ", ".join(b["metric"] for b in report.breaches)
            admins = (
                await session.execute(
                    select(User.id, User.org_id).where(
                        func.lower(User.email).in_(admin_emails()), User.is_active.is_(True)
                    )
                )
            ).all()
            for uid, org_id in admins:
                notified += await notify(
                    session,
                    org_id=org_id,
                    to=[uid],
                    actor_id=None,
                    kind="quality",
                    title=f"Answer quality: {len(report.breaches)} limit(s) breached",
                    body=f"{names} over the last {hours:g} hours. See the quality report.",
                )
            await session.commit()
        return asdict(report) | {"ok": report.ok, "admins_notified": notified}

    out = await run("quality-report", datetime.now(UTC).isoformat(timespec="hours"), work)
    log.info(
        "job quality-report",
        extra={"fields": {"ok": out.get("ok"), "breaches": out.get("breaches")}},
    )
    return out
