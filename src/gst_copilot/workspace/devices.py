"""Signed-in devices (ADR 0054).

Each sign-in opens a session row; the access token carries its random id (sid). The
request check joins it with the user (still one round trip) and refuses a revoked or
expired one, so a person can sign out one device from their account menu. last_seen_at
is written at most every 5 minutes. Only a hint of the IP address is kept (its last
part removed), and a short description of the browser, never the full user agent.
"""

import ipaddress
import re
import secrets
from contextvars import ContextVar
from datetime import UTC, datetime, timedelta

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from gst_copilot.db.models import UserSession

# Set per request by the app's middleware: (user agent, client IP).
client_hints: ContextVar[tuple[str, str]] = ContextVar("client_hints", default=("", ""))
SEEN_EVERY = timedelta(minutes=5)


def ip_hint(ip: str) -> str:
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return ""
    if addr.version == 4:
        return ".".join(str(addr).split(".")[:3]) + ".x"
    return ":".join(addr.exploded.split(":")[:3]) + "::x"


_BROWSERS = [
    ("Edg/", "Edge"),
    ("OPR/", "Opera"),
    ("Firefox/", "Firefox"),
    ("Chrome/", "Chrome"),
    ("Safari/", "Safari"),
]
_SYSTEMS = [
    ("Windows", "Windows"),
    ("Android", "Android"),
    ("iPhone", "iPhone"),
    ("iPad", "iPad"),
    ("Mac OS X", "Mac"),
    ("Linux", "Linux"),
]


def describe(user_agent: str) -> str:
    ua = user_agent or ""
    browser = next((name for key, name in _BROWSERS if key in ua), "")
    system = next((name for key, name in _SYSTEMS if key in ua), "")
    if browser and system:
        return f"{browser} on {system}"
    if browser or system:
        return browser or system
    if re.match(r"^(python|curl|httpx|okhttp)", ua, re.I):
        return "App or script"
    return "Unknown device"


async def open_session(session: AsyncSession, user_id: int, ttl_seconds: int) -> str:
    """A new signed-in device; returns its sid for the token."""
    ua, ip = client_hints.get()
    now = datetime.now(UTC)
    sid = secrets.token_urlsafe(18)
    session.add(
        UserSession(
            sid=sid,
            user_id=user_id,
            device=describe(ua)[:120],
            ip_hint=ip_hint(ip)[:60],
            created_at=now,
            last_seen_at=now,
            expires_at=now + timedelta(seconds=ttl_seconds),
        )
    )
    await session.flush()
    return sid


async def revoke_sid(session: AsyncSession, sid: str) -> None:
    await session.execute(
        update(UserSession)
        .where(UserSession.sid == sid, UserSession.revoked_at.is_(None))
        .values(revoked_at=datetime.now(UTC))
    )


async def revoke_all(session: AsyncSession, user_id: int) -> None:
    await session.execute(
        update(UserSession)
        .where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None))
        .values(revoked_at=datetime.now(UTC))
    )


def aware(at: datetime | None) -> datetime | None:
    return None if at is None else at if at.tzinfo else at.replace(tzinfo=UTC)
