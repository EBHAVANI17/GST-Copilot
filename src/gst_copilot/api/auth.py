"""Accounts: sign up a firm, sign in, who am I, change password (M7, ADR 0030)."""

import re
import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from gst_copilot.config import get_settings
from gst_copilot.db.models import Organization, User
from gst_copilot.db.session import get_session
from gst_copilot.recon.gstin import is_valid as gstin_is_valid
from gst_copilot.workspace.activity import add_activity
from gst_copilot.workspace.deps import CurrentUser
from gst_copilot.workspace.mailer import email_enabled, link, reset_body, send_email
from gst_copilot.workspace.schemas import OrgOut, UserOut
from gst_copilot.workspace.security import (
    create_token,
    decode_token,
    hash_password,
    password_problem,
    verify_password,
)

router = APIRouter(prefix="/auth", tags=["auth"])
Session = Annotated[AsyncSession, Depends(get_session)]
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
# A real-looking hash to compare against when the email is unknown, so a login for an
# unknown email takes as long as one with a wrong password (no account enumeration).
_DUMMY_HASH = hash_password(secrets.token_urlsafe(16))


def normalize_email(value: str) -> str:
    value = value.strip().lower()
    if not _EMAIL.match(value) or len(value) > 254:
        raise ValueError("not a valid email address")
    return value


def check_password(value: str) -> str:
    problem = password_problem(value)
    if problem:
        raise ValueError(problem)
    return value


async def seats_used(session: AsyncSession, org_id: int) -> int:
    q = select(func.count()).select_from(User).where(User.org_id == org_id, User.is_active)
    return int((await session.execute(q)).scalar_one())


async def unique_slug(session: AsyncSession, name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:60] or "firm"
    slug, n = base, 1
    while (await session.execute(select(Organization.id).where(Organization.slug == slug))).first():
        n += 1
        slug = f"{base}-{n}"
    return slug


class SignupRequest(BaseModel):
    firm_name: str = Field(min_length=2, max_length=200)
    firm_gstin: str | None = Field(default=None, max_length=15)
    full_name: str = Field(min_length=2, max_length=200)
    email: str
    password: str

    _email = field_validator("email")(normalize_email)
    _password = field_validator("password")(check_password)

    @field_validator("firm_gstin")
    @classmethod
    def _gstin(cls, v: str | None) -> str | None:
        if v is None or not v.strip():
            return None
        v = v.strip().upper()
        if not gstin_is_valid(v):
            raise ValueError("not a valid GSTIN (format or check character)")
        return v


class LoginRequest(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)


class SessionOut(BaseModel):
    token: str
    expires_in: int
    user: UserOut
    org: OrgOut


class MeOut(BaseModel):
    user: UserOut
    org: OrgOut
    permissions: dict[str, bool]


class PasswordChange(BaseModel):
    current_password: str = Field(max_length=200)
    new_password: str

    _new = field_validator("new_password")(check_password)


async def _session_out(session: AsyncSession, user: User, org: Organization) -> SessionOut:
    ttl = get_settings().access_token_ttl_minutes * 60
    return SessionOut(
        token=create_token(user.id, org.id, user.token_version, ttl),
        expires_in=ttl,
        user=UserOut.of(user),
        org=OrgOut.of(org, await seats_used(session, org.id)),
    )


class AuthConfig(BaseModel):
    auth_required: bool
    allow_signup: bool
    min_password_chars: int
    email_enabled: bool  # "Forgot password?" and email invites are available


@router.get("/config", response_model=AuthConfig)
async def auth_config() -> AuthConfig:
    """What the sign-in screen should offer. Public."""
    from gst_copilot.workspace.security import MIN_PASSWORD_CHARS

    s = get_settings()
    return AuthConfig(
        auth_required=s.auth_required,
        allow_signup=s.allow_signup,
        min_password_chars=MIN_PASSWORD_CHARS,
        email_enabled=email_enabled(),
    )


@router.post("/signup", response_model=SessionOut, status_code=201)
async def signup(body: SignupRequest, session: Session) -> SessionOut:
    """Create a new firm with you as its owner."""
    s = get_settings()
    if not s.allow_signup:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Sign-up is closed on this server.")
    if (await session.execute(select(User.id).where(User.email == body.email))).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "An account with this email exists.")
    org = Organization(
        name=body.firm_name.strip(),
        slug=await unique_slug(session, body.firm_name),
        gstin=body.firm_gstin,
        seat_limit=s.default_seat_limit,
        is_active=True,
    )
    session.add(org)
    await session.flush()
    user = User(
        org_id=org.id,
        email=body.email,
        full_name=body.full_name.strip(),
        password_hash=hash_password(body.password),
        role="owner",
        is_active=True,
        token_version=0,
        must_change_password=False,
        failed_logins=0,
        last_login_at=datetime.now(UTC),
    )
    session.add(user)
    await session.flush()
    add_activity(
        session,
        org_id=org.id,
        user_id=user.id,
        kind="org.created",
        summary=f"{user.full_name} created the firm {org.name}",
    )
    await session.commit()
    return await _session_out(session, user, org)


@router.post("/login", response_model=SessionOut)
async def login(body: LoginRequest, session: Session) -> SessionOut:
    s = get_settings()
    email = body.email.strip().lower()
    user = (await session.execute(select(User).where(User.email == email))).scalar_one_or_none()
    bad = HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong email or password.")
    now = datetime.now(UTC)
    if user is None:
        verify_password(body.password, _DUMMY_HASH)
        raise bad
    locked = user.locked_until
    if locked is not None and locked.tzinfo is None:  # SQLite returns naive datetimes
        locked = locked.replace(tzinfo=UTC)
    if locked is not None and locked > now:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many failed sign-ins. Try again later or ask your admin to reset your password.",
        )
    if not verify_password(body.password, user.password_hash):
        user.failed_logins = (user.failed_logins or 0) + 1
        if user.failed_logins >= s.login_max_failures:
            user.locked_until = now + timedelta(minutes=s.login_lockout_minutes)
            user.failed_logins = 0
        await session.commit()
        raise bad
    org = await session.get(Organization, user.org_id)
    if not user.is_active or org is None or not org.is_active:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This account is deactivated.")
    user.failed_logins = 0
    user.locked_until = None
    user.last_login_at = now
    add_activity(
        session,
        org_id=org.id,
        user_id=user.id,
        kind="user.login",
        summary=f"{user.full_name} signed in",
    )
    await session.commit()
    return await _session_out(session, user, org)


def permissions(role_rank: int) -> dict[str, bool]:
    return {
        "manage_team": role_rank >= 3,
        "manage_clients": role_rank >= 2,
        "assign_tasks": role_rank >= 2,
        "view_all_activity": role_rank >= 2,
        "manage_firm": role_rank >= 4,
    }


@router.get("/me", response_model=MeOut)
async def me(principal: CurrentUser, session: Session) -> MeOut:
    return MeOut(
        user=UserOut.of(principal.user),
        org=OrgOut.of(principal.org, await seats_used(session, principal.org.id)),
        permissions=permissions(principal.rank),
    )


@router.post("/password", response_model=SessionOut)
async def change_password(
    body: PasswordChange, principal: CurrentUser, session: Session
) -> SessionOut:
    """Change your password. Signs you out everywhere else; returns a fresh token."""
    user = principal.user
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Current password is wrong.")
    if body.current_password == body.new_password:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Choose a different password.")
    user.password_hash = hash_password(body.new_password)
    user.token_version += 1
    user.must_change_password = False
    add_activity(
        session,
        org_id=user.org_id,
        user_id=user.id,
        kind="user.password",
        summary=f"{user.full_name} changed their password",
    )
    await session.commit()
    return await _session_out(session, user, principal.org)


@router.post("/logout-all", status_code=204)
async def logout_all(principal: CurrentUser, session: Session) -> None:
    """Revoke every token of yours, on every device."""
    principal.user.token_version += 1
    await session.commit()


class ProfileUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=200)
    email_reminders: bool | None = None


@router.patch("/me", response_model=UserOut)
async def update_me(body: ProfileUpdate, principal: CurrentUser, session: Session) -> UserOut:
    """Your name, and whether you get the daily due-date email."""
    user = principal.user
    if body.full_name is not None:
        user.full_name = body.full_name.strip()
    if body.email_reminders is not None:
        user.email_reminders = body.email_reminders
    await session.commit()
    return UserOut.of(user)


class ForgotRequest(BaseModel):
    email: str = Field(max_length=254)


class SetPasswordRequest(BaseModel):
    token: str = Field(max_length=1000)
    new_password: str

    _new = field_validator("new_password")(check_password)


@router.post("/forgot", status_code=202)
async def forgot_password(body: ForgotRequest, session: Session) -> dict[str, bool]:
    """Email a one-time link to choose a new password.

    Always answers 202, whether or not the email has an account (no enumeration).
    """
    if not email_enabled():
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Email is not set up on this server. Ask your firm's admin to reset your password.",
        )
    email = body.email.strip().lower()
    user = (await session.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if user is not None and user.is_active:
        minutes = get_settings().reset_link_minutes
        token = create_token(user.id, user.org_id, user.token_version, minutes * 60, "setpw")
        await send_email(
            user.email,
            "Reset your GST Copilot password",
            reset_body(user.full_name, link(f"/ui/#setpw={token}"), minutes),
        )
        add_activity(
            session,
            org_id=user.org_id,
            user_id=user.id,
            kind="user.forgot",
            summary=f"{user.full_name} asked for a password reset email",
        )
        await session.commit()
    return {"ok": True}


@router.post("/set-password", response_model=SessionOut)
async def set_password(body: SetPasswordRequest, session: Session) -> SessionOut:
    """Use an invite or reset link: choose a password and sign in. Each link works once."""
    invalid = HTTPException(
        status.HTTP_400_BAD_REQUEST, "This link has expired or was already used."
    )
    claims = decode_token(body.token, purpose="setpw")
    if claims is None:
        raise invalid
    user = await session.get(User, claims.user_id)
    org = await session.get(Organization, claims.org_id)
    if (
        user is None
        or org is None
        or not user.is_active
        or not org.is_active
        or user.org_id != org.id
        or user.token_version != claims.version
    ):
        raise invalid
    user.password_hash = hash_password(body.new_password)
    user.token_version += 1  # the link, and every older session, stop working
    user.must_change_password = False
    user.failed_logins = 0
    user.locked_until = None
    user.last_login_at = datetime.now(UTC)
    add_activity(
        session,
        org_id=org.id,
        user_id=user.id,
        kind="user.password",
        summary=f"{user.full_name} set their password from an email link",
    )
    await session.commit()
    return await _session_out(session, user, org)
