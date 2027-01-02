"""Background worker (arq on Redis).

Anything slow (downloading documents, embedding, reconciling a 5,000-row
file) runs here, never inside an API request. The API puts a job on the
Redis queue and returns immediately; the worker picks it up.

Run locally:  arq gst_copilot.worker.WorkerSettings
"""

import logging
from typing import Any

from arq import cron
from arq.connections import RedisSettings

from gst_copilot.config import get_settings
from gst_copilot.logging import configure_logging

log = logging.getLogger("gst_copilot.worker")


async def ping(ctx: dict[str, Any], message: str = "pong") -> str:
    """A trivial job used to prove the queue works end to end."""
    log.info("ping job ran", extra={"fields": {"job_message": message}})
    return message


async def ingest(ctx: dict[str, Any], manifest_path: str) -> dict[str, Any]:
    """Load documents listed in a manifest into the index (see gst_copilot.ingest)."""
    from dataclasses import asdict
    from pathlib import Path

    from gst_copilot.db.session import get_sessionmaker
    from gst_copilot.embeddings import get_embedder
    from gst_copilot.ingest.pipeline import ingest_manifest

    async with get_sessionmaker()() as session:
        report = await ingest_manifest(session, get_embedder(), Path(manifest_path))
    log.info("ingest job finished", extra={"fields": asdict(report)})
    return asdict(report)


async def due_reminders(ctx: dict[str, Any]) -> int:
    """Daily email to each employee with overdue and soon-due tasks (M7.1)."""
    from gst_copilot.db.session import get_sessionmaker
    from gst_copilot.workspace.reminders import send_due_reminders

    async with get_sessionmaker()() as session:
        return await send_due_reminders(session)


async def document_reminders(ctx: dict[str, Any]) -> int:
    """Daily email to clients about documents the firm is still waiting for (ADR 0068)."""
    from gst_copilot.db.session import get_sessionmaker
    from gst_copilot.workspace.docreminders import send_document_reminders
    from gst_copilot.workspace.docschedule import run_schedules

    async with get_sessionmaker()() as session:
        await run_schedules(session)  # monthly requests first (ADR 0069)
        return await send_document_reminders(session)


async def retention_purge(ctx: dict[str, Any]) -> dict[str, int]:
    """Daily: delete activity and Ask Law logs past their retention period (M11)."""
    from gst_copilot.db.session import get_sessionmaker
    from gst_copilot.workspace.retention import purge_expired

    async with get_sessionmaker()() as session:
        return await purge_expired(session)


async def startup(ctx: dict[str, Any]) -> None:
    configure_logging(get_settings().log_level)
    log.info("worker started")


class WorkerSettings:
    functions = [ping, ingest, due_reminders, document_reminders, retention_purge]
    # 03:31 UTC = 09:01 IST, every day.
    # 04:43 UTC = 10:13 IST: client document reminders, in office hours.
    # 21:47 UTC = 03:17 IST: retention purge at a quiet hour.
    cron_jobs = [
        cron(due_reminders, hour=3, minute=31),
        cron(document_reminders, hour=4, minute=43),
        cron(retention_purge, hour=21, minute=47),
    ]
    on_startup = startup
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
    max_jobs = 10
    job_timeout = 600  # seconds
