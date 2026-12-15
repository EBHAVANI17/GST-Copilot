"""Run the worker's daily jobs from an HTTP call, for hosts with no background worker.

Google Cloud Scheduler (or any cron) calls, once a day:
    POST /internal/jobs/due-reminders     employees' overdue and due-soon email
    POST /internal/jobs/retention-purge   delete history past each firm's retention
with "Authorization: Bearer $JOBS_TOKEN". Without JOBS_TOKEN the routes answer 404.
"""

import hmac
import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from gst_copilot.config import get_settings
from gst_copilot.db.session import get_session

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


@router.post("/due-reminders")
async def due_reminders(
    session: Session,
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, Any]:
    _check(authorization)
    from gst_copilot.workspace.reminders import send_due_reminders

    sent = await send_due_reminders(session)
    log.info("job due-reminders", extra={"fields": {"sent": sent}})
    return {"job": "due-reminders", "sent": sent}


@router.post("/retention-purge")
async def retention_purge(
    session: Session,
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, Any]:
    _check(authorization)
    from gst_copilot.workspace.retention import purge_expired

    removed = await purge_expired(session)
    log.info("job retention-purge", extra={"fields": removed})
    return {"job": "retention-purge", "removed": removed}
