"""The bell (ADR 0057): your latest notifications and marking them read."""

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from gst_copilot.db.models import Notification, User
from gst_copilot.db.session import get_session
from gst_copilot.workspace.deps import CurrentUser

router = APIRouter(prefix="/notifications", tags=["notifications"])
Session = Annotated[AsyncSession, Depends(get_session)]


class NotificationOut(BaseModel):
    id: int
    kind: str
    title: str
    body: str
    link: str
    actor_name: str | None
    read: bool
    created_at: str


class Inbox(BaseModel):
    unread: int
    items: list[NotificationOut]


def _iso(at: datetime | None) -> str:
    if at is None:
        return ""
    return (at if at.tzinfo else at.replace(tzinfo=UTC)).isoformat()


@router.get("", response_model=Inbox)
async def inbox(
    principal: CurrentUser,
    session: Session,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    unread_only: bool = False,
) -> Inbox:
    me = principal.user.id
    unread = (
        await session.execute(
            select(func.count())
            .select_from(Notification)
            .where(Notification.user_id == me, Notification.read_at.is_(None))
        )
    ).scalar_one()
    stmt = (
        select(Notification, User.full_name)
        .outerjoin(User, User.id == Notification.actor_id)
        .where(Notification.user_id == me)
        .order_by(Notification.id.desc())
        .limit(limit)
    )
    if unread_only:
        stmt = stmt.where(Notification.read_at.is_(None))
    rows = (await session.execute(stmt)).all()
    return Inbox(
        unread=int(unread),
        items=[
            NotificationOut(
                id=n.id,
                kind=n.kind,
                title=n.title,
                body=n.body,
                link=n.link,
                actor_name=name,
                read=n.read_at is not None,
                created_at=_iso(n.created_at),
            )
            for n, name in rows
        ],
    )


class ReadIn(BaseModel):
    ids: list[int] | None = Field(default=None, max_length=200)  # None: all of them


@router.post("/read", status_code=204)
async def mark_read(body: ReadIn, principal: CurrentUser, session: Session) -> None:
    stmt = update(Notification).where(
        Notification.user_id == principal.user.id, Notification.read_at.is_(None)
    )
    if body.ids is not None:
        stmt = stmt.where(Notification.id.in_(body.ids))
    await session.execute(stmt.values(read_at=datetime.now(UTC)))
    await session.commit()
