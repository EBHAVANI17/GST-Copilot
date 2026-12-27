"""FastAPI dependencies: who is calling, and may they do this?

Two ways to sign a request (M10, ADR 0034):
- ``Authorization: Bearer <token>``: API clients and scripts. No CSRF check is needed, as a
  browser never adds this header on its own.
- The HttpOnly ``gstc_session`` cookie set at sign-in: the web UI. The token is out of
  reach of page scripts. Unsafe methods must echo the ``gstc_csrf`` cookie in an
  ``X-CSRF-Token`` header (double-submit), which another site cannot read or forge.
"""

import hmac
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from gst_copilot.config import get_settings
from gst_copilot.db.models import Organization, User, UserSession
from gst_copilot.db.session import get_session
from gst_copilot.workspace.devices import SEEN_EVERY, aware
from gst_copilot.workspace.security import decode_token

# Higher number = more rights. Each role can do everything the roles below it can.
ROLE_RANK = {"staff": 1, "manager": 2, "admin": 3, "owner": 4}
SESSION_COOKIE = "gstc_session"
CSRF_COOKIE = "gstc_csrf"
CSRF_HEADER = "x-csrf-token"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}

_UNAUTHORIZED = HTTPException(
    status.HTTP_401_UNAUTHORIZED,
    "Sign in required.",
    headers={"WWW-Authenticate": "Bearer"},
)


@dataclass
class Principal:
    user: User
    org: Organization
    sid: str | None = None  # this device's session (ADR 0054)

    @property
    def rank(self) -> int:
        return ROLE_RANK.get(self.user.role, 0)

    def at_least(self, role: str) -> bool:
        return self.rank >= ROLE_RANK[role]

    @property
    def needs_2fa_enrolment(self) -> bool:
        return bool(self.org.require_2fa) and not self.user.totp_enabled


async def _principal_for(token: str, session: AsyncSession) -> Principal | None:
    claims = decode_token(token)
    if claims is None:
        return None
    # One round trip for the user, the firm and (ADR 0054) this device's session: every
    # signed-in request pays for it.
    stmt = (
        select(User, Organization, UserSession)
        .join(Organization, Organization.id == User.org_id)
        .outerjoin(
            UserSession,
            and_(UserSession.sid == (claims.sid or ""), UserSession.user_id == User.id),
        )
        .where(User.id == claims.user_id)
    )
    row = (await session.execute(stmt)).first()
    if row is None:
        return None
    user, org, device = row
    if (
        not user.is_active
        or user.org_id != claims.org_id
        or user.token_version != claims.version
        or not org.is_active
    ):
        return None
    if claims.sid:
        now = datetime.now(UTC)
        if device is None or device.revoked_at is not None:
            return None  # signed out from the account menu
        seen = aware(device.last_seen_at)
        if seen is None or now - seen > SEEN_EVERY:
            device.last_seen_at = now
            await session.commit()
    return Principal(user=user, org=org, sid=claims.sid)


async def optional_principal(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Principal | None:
    """The signed-in user, or None when nothing identifies one. A bad bearer token is 401."""
    authorization = request.headers.get("authorization")
    if authorization:
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not token.strip():
            raise _UNAUTHORIZED
        principal = await _principal_for(token.strip(), session)
        if principal is None:
            raise _UNAUTHORIZED
    else:
        cookie = request.cookies.get(SESSION_COOKIE)
        if not cookie:
            return None
        principal = await _principal_for(cookie, session)
        if principal is None:
            # An expired or revoked cookie: in anonymous mode the tools still work.
            if get_settings().auth_required:
                raise _UNAUTHORIZED
            return None
        if request.method not in SAFE_METHODS:
            sent = request.headers.get(CSRF_HEADER, "")
            expected = request.cookies.get(CSRF_COOKIE, "")
            if not expected or not hmac.compare_digest(sent, expected):
                raise HTTPException(status.HTTP_403_FORBIDDEN, "Missing or wrong CSRF token.")
    if principal.needs_2fa_enrolment and not request.url.path.startswith("/auth/"):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Your firm requires two-factor sign-in. Turn it on from your account menu.",
        )
    return principal


async def current_principal(
    principal: Annotated[Principal | None, Depends(optional_principal)],
) -> Principal:
    if principal is None:
        raise _UNAUTHORIZED
    return principal


async def tool_principal(
    principal: Annotated[Principal | None, Depends(optional_principal)],
) -> Principal | None:
    """For the GST tools: a user is required unless AUTH_REQUIRED=false (anonymous mode)."""
    if principal is None and get_settings().auth_required:
        raise _UNAUTHORIZED
    return principal


def require_role(role: str):  # type: ignore[no-untyped-def]
    """Dependency factory: 403 unless the user's role is `role` or higher."""

    async def check(principal: Annotated[Principal, Depends(current_principal)]) -> Principal:
        if not principal.at_least(role):
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"Needs the {role} role or higher.")
        return principal

    return check


CurrentUser = Annotated[Principal, Depends(current_principal)]
ToolUser = Annotated[Principal | None, Depends(tool_principal)]
Manager = Annotated[Principal, Depends(require_role("manager"))]
Admin = Annotated[Principal, Depends(require_role("admin"))]
Owner = Annotated[Principal, Depends(require_role("owner"))]
