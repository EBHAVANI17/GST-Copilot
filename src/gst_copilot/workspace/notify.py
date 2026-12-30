"""In-app notifications (ADR 0057).

`notify` adds rows to the caller's session, so they are stored with the change they
describe, or not at all. It never tells people about their own actions, and only
reaches active members of the same firm.
"""

from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from gst_copilot.db.models import Notification, TaskComment, User

REVIEWER_ROLES = ("manager", "admin", "owner")


async def notify(
    session: AsyncSession,
    *,
    org_id: int,
    to: Iterable[int | None],
    actor_id: int | None,
    kind: str,
    title: str,
    body: str = "",
    link: str = "",
) -> int:
    wanted = {u for u in to if u is not None and u != actor_id}
    if not wanted:
        return 0
    ok = (
        await session.execute(
            select(User.id).where(
                User.id.in_(wanted), User.org_id == org_id, User.is_active.is_(True)
            )
        )
    ).scalars()
    n = 0
    for uid in sorted(ok):
        session.add(
            Notification(
                org_id=org_id,
                user_id=uid,
                actor_id=actor_id,
                kind=kind,
                title=title[:200],
                body=body[:300],
                link=link[:60],
            )
        )
        n += 1
    return n


async def reviewers(session: AsyncSession, org_id: int) -> list[int]:
    """Who can review and approve in the firm: managers, admins and owners."""
    return list(
        (
            await session.execute(
                select(User.id).where(
                    User.org_id == org_id,
                    User.is_active.is_(True),
                    User.role.in_(REVIEWER_ROLES),
                )
            )
        ).scalars()
    )


async def commenters(session: AsyncSession, task_id: int) -> list[int]:
    rows = await session.execute(
        select(TaskComment.user_id).where(TaskComment.task_id == task_id).distinct()
    )
    return [uid for uid in rows.scalars() if uid is not None]
