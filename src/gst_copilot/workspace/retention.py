"""Data retention (M11, ADR 0035): delete activity and Ask Law logs past their time.

The platform sets the longest period (RETENTION_ACTIVITY_DAYS, RETENTION_ASK_LOG_DAYS;
0 = forever). A firm may choose a shorter one (organizations.retention_days) for its own
rows. Run daily by the worker, or with `python -m gst_copilot.workspace purge`.
"""

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from gst_copilot.config import get_settings
from gst_copilot.db.models import (
    Activity,
    AskLog,
    ClientDocument,
    DocumentRequest,
    EmailOutbox,
    ErrorEvent,
    JobRun,
    Notification,
    Organization,
    UserSession,
)

log = logging.getLogger("gst_copilot.retention")


async def purge_expired(session: AsyncSession, now: datetime | None = None) -> dict[str, int]:
    s = get_settings()
    now = now or datetime.now(UTC)
    counts = {"activities": 0, "ask_logs": 0}

    async def run(
        table: type[Activity] | type[AskLog], key: str, days: int, org: int | None
    ) -> None:
        if days <= 0:
            return
        stmt = delete(table).where(table.created_at < now - timedelta(days=days))
        if org is not None:
            stmt = stmt.where(table.org_id == org)
        result = await session.execute(stmt)
        counts[key] += int(result.rowcount or 0)  # type: ignore[attr-defined]

    firms: list[tuple[int, int]] = [
        (org_id, days)
        for org_id, days in (
            await session.execute(
                select(Organization.id, Organization.retention_days).where(
                    Organization.retention_days.is_not(None)
                )
            )
        ).all()
        if days
    ]
    await run(Activity, "activities", s.retention_activity_days, None)
    for org_id, days in firms:
        await run(Activity, "activities", days, org_id)
    await session.commit()
    try:
        # Ask Law logs live with the search index (Postgres only); skip where absent.
        async with session.begin_nested():
            await run(AskLog, "ask_logs", s.retention_ask_log_days, None)
            for org_id, days in firms:
                await run(AskLog, "ask_logs", days, org_id)
    except DBAPIError:
        counts["ask_logs"] = 0
    await session.commit()
    # ADR 0053: operations records, on fixed periods.
    ops: list[tuple[str, Any, Any, int]] = [
        ("error_events", ErrorEvent, ErrorEvent.created_at, 30),
        ("job_runs", JobRun, JobRun.started_at, 90),
        ("email_outbox", EmailOutbox, EmailOutbox.created_at, 90),
        ("user_sessions", UserSession, UserSession.expires_at, 30),
        ("notifications", Notification, Notification.created_at, 90),
    ]
    # ADR 0067: files clients sent follow the firm's own retention, if it set one (GST
    # records must be kept six years, so there is no platform default). Requests that
    # ended over a year ago go; their files stay.
    counts["client_documents"] = 0
    for org_id, days in firms:
        result = await session.execute(
            delete(ClientDocument).where(
                ClientDocument.org_id == org_id,
                ClientDocument.uploaded_at < now - timedelta(days=days),
            )
        )
        counts["client_documents"] += int(result.rowcount or 0)  # type: ignore[attr-defined]
    ops.append(("document_requests", DocumentRequest, DocumentRequest.expires_at, 365))
    for key, table, column, days in ops:
        result = await session.execute(delete(table).where(column < now - timedelta(days=days)))
        counts[key] = int(result.rowcount or 0)  # type: ignore[attr-defined]
    await session.commit()
    log.info("retention purge", extra={"fields": counts})
    return counts
