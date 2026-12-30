"""Private calendar links (ADR 0066).

Google, Outlook and Apple Calendar fetch a subscribed calendar from their own servers,
without signing in. So each person may make one secret link:
- it holds 256 random bits, and only its SHA-256 is stored, so a copy of the database
  gives no working link;
- it ends when the person turns it off or makes a new one, when they are deactivated,
  when the firm is disabled, and on "sign out everywhere" or a new password;
- every fetch re-checks what the person may see now, so a client taken away from them
  drops out of their calendar at the next refresh.
"""

import hashlib
import secrets
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from gst_copilot.api.tasks import TaskFilters, _query_tasks
from gst_copilot.config import get_settings
from gst_copilot.db.models import CalendarFeed, Organization, User
from gst_copilot.db.session import get_session
from gst_copilot.workspace.activity import add_activity
from gst_copilot.workspace.deps import CurrentUser, Principal
from gst_copilot.workspace.ics import tasks_ics

router = APIRouter(prefix="/calendar", tags=["calendar"])
Session = Annotated[AsyncSession, Depends(get_session)]
Scope = Literal["mine", "all"]

PREFIX = "gcf_"
PAST_DAYS = 90  # done and overdue tasks this far back stay in the calendar
AHEAD_DAYS = 400
USED_EVERY = timedelta(hours=1)  # how often last_used_at is written
_GONE = HTTPException(status.HTTP_404_NOT_FOUND, "This calendar link has ended.")


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _base_url(request: Request) -> str:
    configured = get_settings().app_base_url.rstrip("/")
    if configured and configured != "http://localhost:8000":
        return configured
    return str(request.base_url).rstrip("/")


class LinkIn(BaseModel):
    scope: Scope = "mine"


class LinkOut(BaseModel):
    active: bool
    scope: Scope | None = None
    created_at: datetime | None = None
    last_used_at: datetime | None = None
    # Only in the answer that makes the link: it is never shown again.
    url: str | None = None
    webcal_url: str | None = None


async def _mine(session: AsyncSession, principal: Principal) -> CalendarFeed | None:
    feed = await session.scalar(
        select(CalendarFeed).where(CalendarFeed.user_id == principal.user.id)
    )
    # A link from before "sign out everywhere" no longer works, so it is not shown.
    if feed is not None and feed.token_version != principal.user.token_version:
        return None
    return feed


@router.get("/link", response_model=LinkOut)
async def get_link(principal: CurrentUser, session: Session) -> LinkOut:
    feed = await _mine(session, principal)
    if feed is None:
        return LinkOut(active=False)
    return LinkOut(
        active=True,
        scope="all" if feed.scope == "all" else "mine",
        created_at=feed.created_at,
        last_used_at=feed.last_used_at,
    )


@router.post("/link", response_model=LinkOut, status_code=status.HTTP_201_CREATED)
async def make_link(
    body: LinkIn, request: Request, principal: CurrentUser, session: Session
) -> LinkOut:
    """Make a new private link, ending any earlier one."""
    await session.execute(delete(CalendarFeed).where(CalendarFeed.user_id == principal.user.id))
    token = PREFIX + secrets.token_urlsafe(32)
    now = datetime.now(UTC)
    feed = CalendarFeed(
        org_id=principal.org.id,
        user_id=principal.user.id,
        token_hash=token_hash(token),
        scope=body.scope,
        token_version=principal.user.token_version,
        created_at=now,
    )
    session.add(feed)
    add_activity(
        session,
        org_id=principal.org.id,
        user_id=principal.user.id,
        kind="calendar_link",
        summary="Made a private calendar link"
        + (" (all tasks they can see)" if body.scope == "all" else " (their tasks)"),
    )
    await session.commit()
    url = f"{_base_url(request)}/calendar/feed/{token}.ics"
    return LinkOut(
        active=True,
        scope=body.scope,
        created_at=now,
        url=url,
        webcal_url="webcal://" + url.split("://", 1)[1],
    )


@router.delete("/link", status_code=status.HTTP_204_NO_CONTENT)
async def end_link(principal: CurrentUser, session: Session) -> Response:
    result = await session.execute(
        delete(CalendarFeed).where(CalendarFeed.user_id == principal.user.id)
    )
    if result.rowcount:  # type: ignore[attr-defined]
        add_activity(
            session,
            org_id=principal.org.id,
            user_id=principal.user.id,
            kind="calendar_link",
            summary="Turned off their private calendar link",
        )
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/feed/{token}.ics",
    response_class=Response,
    responses={200: {"content": {"text/calendar": {}}}, 404: {}},
)
async def feed(token: str, session: Session) -> Response:
    """The calendar itself, fetched by Google, Outlook or Apple Calendar."""
    if not token.startswith(PREFIX) or len(token) > 80:
        raise _GONE
    row = (
        await session.execute(
            select(CalendarFeed, User, Organization)
            .join(User, User.id == CalendarFeed.user_id)
            .join(Organization, Organization.id == User.org_id)
            .where(CalendarFeed.token_hash == token_hash(token))
        )
    ).first()
    if row is None:
        raise _GONE
    link, user, org = row
    if (
        not user.is_active
        or not org.is_active
        or user.org_id != link.org_id
        or user.token_version != link.token_version
    ):
        raise _GONE
    principal = Principal(user=user, org=org)
    today = date.today()
    filters = TaskFilters(
        assignee="me" if link.scope == "mine" else None,
        due_from=today - timedelta(days=PAST_DAYS),
        due_to=today + timedelta(days=AHEAD_DAYS),
    )
    rows = await _query_tasks(session, principal, filters, 1000)
    now = datetime.now(UTC)
    last = link.last_used_at
    if last is None or now - (last if last.tzinfo else last.replace(tzinfo=UTC)) > USED_EVERY:
        link.last_used_at = now
        await session.commit()
    body = tasks_ics(rows, org_name=org.name, refresh_hours=1)
    return Response(
        body,
        media_type="text/calendar; charset=utf-8",
        headers={
            "Content-Disposition": 'inline; filename="gst-copilot-tasks.ics"',
            "Cache-Control": "private, max-age=900",
            "X-Robots-Tag": "noindex, nofollow",
        },
    )
