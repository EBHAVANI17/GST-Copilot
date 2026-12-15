"""Write one audit row. Never breaks the request it records."""

import logging

from sqlalchemy.ext.asyncio import AsyncSession

from gst_copilot.db.models import Activity

log = logging.getLogger("gst_copilot.workspace")


def add_activity(
    session: AsyncSession,
    *,
    org_id: int,
    user_id: int | None,
    kind: str,
    summary: str,
    client_id: int | None = None,
    task_id: int | None = None,
    details: dict[str, object] | None = None,
) -> None:
    """Add to the session; the caller's commit stores it with the change it describes."""
    session.add(
        Activity(
            org_id=org_id,
            user_id=user_id,
            client_id=client_id,
            task_id=task_id,
            kind=kind,
            summary=summary[:500],
            details=details or {},
        )
    )


async def record_activity(session: AsyncSession, **kwargs: object) -> None:
    """Add and commit at once, for tool calls (ask, reconcile) that change nothing else."""
    try:
        add_activity(session, **kwargs)  # type: ignore[arg-type]
        await session.commit()
    except Exception:
        log.exception("could not store activity")
        try:
            await session.rollback()
        except Exception:
            log.exception("rollback after failed activity also failed")
