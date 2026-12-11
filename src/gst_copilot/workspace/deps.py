"""FastAPI dependencies: who is calling, and may they do this?"""

from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from gst_copilot.config import get_settings
from gst_copilot.db.models import Organization, User
from gst_copilot.db.session import get_session
from gst_copilot.workspace.security import decode_token

# Higher number = more rights. Each role can do everything the roles below it can.
ROLE_RANK = {"staff": 1, "manager": 2, "admin": 3, "owner": 4}

_UNAUTHORIZED = HTTPException(
    status.HTTP_401_UNAUTHORIZED,
    "Sign in required.",
    headers={"WWW-Authenticate": "Bearer"},
)


@dataclass
class Principal:
    user: User
    org: Organization

    @property
    def rank(self) -> int:
        return ROLE_RANK.get(self.user.role, 0)

    def at_least(self, role: str) -> bool:
        return self.rank >= ROLE_RANK[role]


async def _principal_from_header(
    authorization: str | None, session: AsyncSession
) -> Principal | None:
    if not authorization:
        return None
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise _UNAUTHORIZED
    claims = decode_token(token.strip())
    if claims is None:
        raise _UNAUTHORIZED
    user = await session.get(User, claims.user_id)
    if (
        user is None
        or not user.is_active
        or user.org_id != claims.org_id
        or user.token_version != claims.version
    ):
        raise _UNAUTHORIZED
    org = await session.get(Organization, user.org_id)
    if org is None or not org.is_active:
        raise _UNAUTHORIZED
    return Principal(user=user, org=org)


async def optional_principal(
    session: Annotated[AsyncSession, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> Principal | None:
    """The signed-in user, or None when no token was sent. A bad token is still 401."""
    return await _principal_from_header(authorization, session)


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
