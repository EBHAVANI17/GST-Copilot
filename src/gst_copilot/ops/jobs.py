"""Job runs (ADR 0053): a record of each daily job, and once-a-day reminders.

run() records the start and the end in sessions of their own, so a job that breaks
its own session is still recorded as failed. With once=True a job that already
succeeded under the same key (the date) is skipped, as is one still running for
less than 15 minutes, so re-running the scheduler does not email people twice.
"""

import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select

from gst_copilot.db.models import JobRun
from gst_copilot.db.session import side_session

log = logging.getLogger("gst_copilot.jobs")
STALE_RUNNING = timedelta(minutes=15)


def _now() -> datetime:
    return datetime.now(UTC)


async def run(
    job: str, key: str, work: Callable[[], Awaitable[dict[str, Any]]], *, once: bool = False
) -> dict[str, Any]:
    if once:
        async with side_session() as s:
            rows = (
                (
                    await s.execute(
                        select(JobRun).where(
                            JobRun.job == job,
                            JobRun.run_key == key,
                            JobRun.status.in_(("ok", "running")),
                        )
                    )
                )
                .scalars()
                .all()
            )
        for r in rows:
            started = r.started_at if r.started_at.tzinfo else r.started_at.replace(tzinfo=UTC)
            if r.status == "ok" or started > _now() - STALE_RUNNING:
                why = "already ran" if r.status == "ok" else "already running"
                return {"job": job, "skipped": True, "reason": f"{job} {why} for {key}."}
    async with side_session() as s:
        row = JobRun(job=job, run_key=key, status="running", started_at=_now())
        s.add(row)
        await s.commit()
        run_id = row.id
    try:
        result = await work()
    except Exception as exc:
        async with side_session() as s:
            failed = await s.get(JobRun, run_id)
            if failed is not None:
                failed.status, failed.finished_at = "failed", _now()
                failed.error = f"{type(exc).__name__}: {exc}".replace("\n", " ")[:300]
                await s.commit()
        raise
    async with side_session() as s:
        done = await s.get(JobRun, run_id)
        if done is not None:
            done.status, done.finished_at, done.result = "ok", _now(), result
            await s.commit()
    return {"job": job, **result}
