"""Accounts: sign up a firm, sign in, who am I, change password (M7, ADR 0030)."""

import re
import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from gst_copilot.api.plans import start_on_default_plan
from gst_copilot.config import get_settings
from gst_copilot.db.models import Organization, User, UserSession
from gst_copilot.db.session import get_session
from gst_copilot.recon.gstin import is_valid as gstin_is_valid
from gst_copilot.workspace import sso, twofactor
from gst_copilot.workspace.activity import add_activity
from gst_copilot.workspace.deps import CSRF_COOKIE, SESSION_COOKIE, CurrentUser
from gst_copilot.workspace.devices import aware, open_session, revoke_all, revoke_sid
from gst_copilot.workspace.mailer import email_enabled, link, reset_body, send_email
from gst_copilot.workspace.schemas import OrgOut, UserOut
from gst_copilot.workspace.security import (
    create_token,
    decode_token,
    hash_password,
    hash_password_async,
    password_problem,
    read_blob,
    sign_blob,
    verify_password_async,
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
    # The firm requires two-factor sign-in and this user has not turned it on yet: only
    # /auth/* answers until they do (M10).
    must_enroll_2fa: bool = False
    platform_admin: bool = False  # sees the Platform console (M11)
    retention_defaults: dict[str, int] = {}  # platform retention, days (0 = forever)


class PasswordChange(BaseModel):
    current_password: str = Field(max_length=200)
    new_password: str

    _new = field_validator("new_password")(check_password)


def _cookie_secure() -> bool:
    s = get_settings()
    return (
        s.cookie_secure if s.cookie_secure is not None else s.app_env in ("staging", "production")
    )


def set_session_cookies(response: Response, token: str, ttl: int) -> None:
    """The web UI's session: the token in an HttpOnly cookie, and a readable CSRF cookie
    the UI echoes in X-CSRF-Token on every change (ADR 0034)."""
    secure = _cookie_secure()
    response.set_cookie(
        SESSION_COOKIE, token, max_age=ttl, httponly=True, secure=secure, samesite="lax", path="/"
    )
    response.set_cookie(
        CSRF_COOKIE,
        secrets.token_urlsafe(24),
        max_age=ttl,
        httponly=False,
        secure=secure,
        samesite="lax",
        path="/",
    )


async def _session_out(
    session: AsyncSession, user: User, org: Organization, response: Response
) -> SessionOut:
    ttl = get_settings().access_token_ttl_minutes * 60
    sid = await open_session(session, user.id, ttl)  # ADR 0054: a signed-in device
    await session.commit()
    token = create_token(user.id, org.id, user.token_version, ttl, sid=sid)
    set_session_cookies(response, token, ttl)
    return SessionOut(
        token=token,
        expires_in=ttl,
        user=UserOut.of(user),
        org=OrgOut.of(org, await seats_used(session, org.id)),
    )


class AuthConfig(BaseModel):
    auth_required: bool
    allow_signup: bool
    min_password_chars: int
    email_enabled: bool  # "Forgot password?" and email invites are available
    sso_providers: list[str] = []  # "google", "microsoft": buttons on the sign-in page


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
        sso_providers=list(sso.providers()),
    )


@router.post("/signup", response_model=SessionOut, status_code=201)
async def signup(body: SignupRequest, session: Session, response: Response) -> SessionOut:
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
    await start_on_default_plan(session, org)  # ADR 0052: plan, seats and trial
    session.add(org)
    await session.flush()
    user = User(
        org_id=org.id,
        email=body.email,
        full_name=body.full_name.strip(),
        password_hash=await hash_password_async(body.password),
        role="owner",
        is_active=True,
        token_version=0,
        must_change_password=False,
        failed_logins=0,
        last_login_at=datetime.now(UTC),
        # ADR 0054: with email on, the owner proves the address with a link.
        email_verified_at=None if email_enabled() else datetime.now(UTC),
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
    out = await _session_out(session, user, org, response)
    if user.email_verified_at is None:
        await send_verification(user)
    return out


async def _count_failure(session: AsyncSession, user: User) -> None:
    """A wrong password or code: after too many, lock sign-in for a while."""
    s = get_settings()
    user.failed_logins = (user.failed_logins or 0) + 1
    if user.failed_logins >= s.login_max_failures:
        user.locked_until = datetime.now(UTC) + timedelta(minutes=s.login_lockout_minutes)
        user.failed_logins = 0
    await session.commit()


def _locked(user: User) -> bool:
    locked = user.locked_until
    if locked is not None and locked.tzinfo is None:  # SQLite returns naive datetimes
        locked = locked.replace(tzinfo=UTC)
    return locked is not None and locked > datetime.now(UTC)


_LOCKED = HTTPException(
    status.HTTP_429_TOO_MANY_REQUESTS,
    "Too many failed sign-ins. Try again later or ask your admin to reset your password.",
)


class MfaChallenge(BaseModel):
    """The password was right; now the code from the authenticator app (or a recovery code)
    goes to POST /auth/login/2fa with this short-lived token."""

    mfa_required: bool = True
    mfa_token: str
    expires_in: int


MFA_TOKEN_SECONDS = 300


@router.post("/login", response_model=SessionOut | MfaChallenge)
async def login(
    body: LoginRequest, session: Session, response: Response
) -> SessionOut | MfaChallenge:
    email = body.email.strip().lower()
    user = (await session.execute(select(User).where(User.email == email))).scalar_one_or_none()
    bad = HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong email or password.")
    if user is None:
        await verify_password_async(body.password, _DUMMY_HASH)
        raise bad
    if _locked(user):
        raise _LOCKED
    if not await verify_password_async(body.password, user.password_hash):
        await _count_failure(session, user)
        raise bad
    org = await session.get(Organization, user.org_id)
    if not user.is_active or org is None or not org.is_active:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This account is deactivated.")
    if user.totp_enabled:
        await session.commit()
        token = create_token(user.id, org.id, user.token_version, MFA_TOKEN_SECONDS, "mfa")
        return MfaChallenge(mfa_token=token, expires_in=MFA_TOKEN_SECONDS)
    return await _finish_login(session, user, org, response)


async def _finish_login(
    session: AsyncSession, user: User, org: Organization, response: Response, via: str = ""
) -> SessionOut:
    now = datetime.now(UTC)
    user.failed_logins = 0
    user.locked_until = None
    user.last_login_at = now
    add_activity(
        session,
        org_id=org.id,
        user_id=user.id,
        kind="user.login",
        summary=f"{user.full_name} signed in{f' with {via}' if via else ''}",
    )
    await session.commit()
    return await _session_out(session, user, org, response)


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
    from gst_copilot.api.platform import is_platform_admin

    return MeOut(
        user=UserOut.of(principal.user),
        org=OrgOut.of(principal.org, await seats_used(session, principal.org.id)),
        permissions=permissions(principal.rank),
        must_enroll_2fa=principal.needs_2fa_enrolment,
        platform_admin=is_platform_admin(principal),
        retention_defaults={
            "activity": get_settings().retention_activity_days,
            "ask_logs": get_settings().retention_ask_log_days,
        },
    )


@router.post("/password", response_model=SessionOut)
async def change_password(
    body: PasswordChange, principal: CurrentUser, session: Session, response: Response
) -> SessionOut:
    """Change your password. Signs you out everywhere else; returns a fresh token."""
    user = principal.user
    if not await verify_password_async(body.current_password, user.password_hash):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Current password is wrong.")
    if body.current_password == body.new_password:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Choose a different password.")
    user.password_hash = await hash_password_async(body.new_password)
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
    return await _session_out(session, user, principal.org, response)


@router.post("/logout-all", status_code=204)
async def logout_all(principal: CurrentUser, session: Session) -> None:
    """Revoke every token of yours, on every device."""
    principal.user.token_version += 1
    await revoke_all(session, principal.user.id)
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
            kind="reset",
            org_id=user.org_id,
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
async def set_password(
    body: SetPasswordRequest, session: Session, response: Response
) -> SessionOut:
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
    user.password_hash = await hash_password_async(body.new_password)
    user.token_version += 1  # the link, and every older session, stop working
    user.must_change_password = False
    user.failed_logins = 0
    user.locked_until = None
    user.last_login_at = datetime.now(UTC)
    user.email_verified_at = user.email_verified_at or datetime.now(UTC)  # the link was emailed
    await revoke_all(session, user.id)
    add_activity(
        session,
        org_id=org.id,
        user_id=user.id,
        kind="user.password",
        summary=f"{user.full_name} set their password from an email link",
    )
    await session.commit()
    return await _session_out(session, user, org, response)


# --- M10: sign out, two-factor sign-in (ADR 0034) ------------------------------------


@router.post("/logout", status_code=204)
async def logout(request: Request, response: Response, session: Session) -> None:
    """Sign this browser out: clear its cookies and end its session on the server
    (ADR 0054), so a copied token stops working too. /auth/logout-all ends every one."""
    auth = request.headers.get("authorization", "")
    token = auth[7:].strip() if auth.lower().startswith("bearer ") else None
    claims = decode_token(token or request.cookies.get(SESSION_COOKIE) or "")
    if claims is not None and claims.sid:
        await revoke_sid(session, claims.sid)
        await session.commit()
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.delete_cookie(CSRF_COOKIE, path="/")


class MfaLogin(BaseModel):
    mfa_token: str = Field(max_length=2000)
    code: str = Field(min_length=6, max_length=20)  # 6-digit app code or a recovery code


def _check_second_factor(user: User, code: str) -> bool:
    """Accept an authenticator code (once per time step) or an unused recovery code."""
    secret = twofactor.unseal(user.totp_secret) if user.totp_secret else None
    if secret is not None:
        step = twofactor.verify_code(secret, code, user.totp_last_step)
        if step is not None:
            user.totp_last_step = step
            return True
    remaining = twofactor.use_recovery_code(code, user.recovery_codes)
    if remaining is not None:
        user.recovery_codes = remaining
        return True
    return False


@router.post("/login/2fa", response_model=SessionOut)
async def login_second_factor(body: MfaLogin, session: Session, response: Response) -> SessionOut:
    expired = HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign-in expired. Start again.")
    claims = decode_token(body.mfa_token, purpose="mfa")
    if claims is None:
        raise expired
    user = await session.get(User, claims.user_id)
    org = await session.get(Organization, claims.org_id)
    if (
        user is None
        or org is None
        or not user.is_active
        or not org.is_active
        or user.org_id != org.id
        or user.token_version != claims.version
        or not user.totp_enabled
    ):
        raise expired
    if _locked(user):
        raise _LOCKED
    if not _check_second_factor(user, body.code):
        await _count_failure(session, user)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong code.")
    return await _finish_login(session, user, org, response)


class PasswordConfirm(BaseModel):
    password: str = Field(max_length=200)


class TwoFactorSetup(BaseModel):
    secret: str  # for typing into the app by hand
    otpauth_uri: str  # for a QR code


class CodeIn(BaseModel):
    code: str = Field(min_length=6, max_length=20)


class DisableIn(BaseModel):
    password: str = Field(max_length=200)
    code: str = Field(min_length=6, max_length=20)


class RecoveryCodes(BaseModel):
    recovery_codes: list[str]  # shown once; store them somewhere safe


@router.post("/2fa/setup", response_model=TwoFactorSetup)
async def two_factor_setup(
    body: PasswordConfirm, principal: CurrentUser, session: Session
) -> TwoFactorSetup:
    """Start turning on two-factor sign-in: add this secret to an authenticator app."""
    user = principal.user
    if user.totp_enabled:
        raise HTTPException(status.HTTP_409_CONFLICT, "Two-factor sign-in is already on.")
    if not await verify_password_async(body.password, user.password_hash):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Password is wrong.")
    secret = twofactor.new_secret()
    user.totp_secret = twofactor.seal(secret)
    user.totp_last_step = None
    await session.commit()
    return TwoFactorSetup(secret=secret, otpauth_uri=twofactor.otpauth_uri(secret, user.email))


@router.post("/2fa/enable", response_model=RecoveryCodes)
async def two_factor_enable(
    body: CodeIn, principal: CurrentUser, session: Session
) -> RecoveryCodes:
    """Finish turning it on with the first code the app shows. Returns recovery codes once."""
    user = principal.user
    if user.totp_enabled:
        raise HTTPException(status.HTTP_409_CONFLICT, "Two-factor sign-in is already on.")
    secret = twofactor.unseal(user.totp_secret) if user.totp_secret else None
    if secret is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Start setup first.")
    step = twofactor.verify_code(secret, body.code, None)
    if step is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Wrong code. Check the phone's clock.")
    codes, hashes = twofactor.new_recovery_codes()
    user.totp_enabled = True
    user.totp_last_step = step
    user.recovery_codes = hashes
    add_activity(
        session,
        org_id=user.org_id,
        user_id=user.id,
        kind="user.2fa_on",
        summary=f"{user.full_name} turned on two-factor sign-in",
    )
    await session.commit()
    return RecoveryCodes(recovery_codes=codes)


@router.post("/2fa/recovery-codes", response_model=RecoveryCodes)
async def two_factor_new_codes(
    body: CodeIn, principal: CurrentUser, session: Session
) -> RecoveryCodes:
    """Replace your recovery codes (the old ones stop working)."""
    user = principal.user
    if not user.totp_enabled:
        raise HTTPException(status.HTTP_409_CONFLICT, "Two-factor sign-in is off.")
    if not _check_second_factor(user, body.code):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Wrong code.")
    codes, hashes = twofactor.new_recovery_codes()
    user.recovery_codes = hashes
    await session.commit()
    return RecoveryCodes(recovery_codes=codes)


@router.post("/2fa/disable", status_code=204)
async def two_factor_disable(body: DisableIn, principal: CurrentUser, session: Session) -> None:
    user = principal.user
    if not user.totp_enabled:
        raise HTTPException(status.HTTP_409_CONFLICT, "Two-factor sign-in is off.")
    if principal.org.require_2fa:
        raise HTTPException(status.HTTP_409_CONFLICT, "Your firm requires two-factor sign-in.")
    if not await verify_password_async(
        body.password, user.password_hash
    ) or not _check_second_factor(user, body.code):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Wrong password or code.")
    user.totp_enabled = False
    user.totp_secret = None
    user.totp_last_step = None
    user.recovery_codes = None
    add_activity(
        session,
        org_id=user.org_id,
        user_id=user.id,
        kind="user.2fa_off",
        summary=f"{user.full_name} turned off two-factor sign-in",
    )
    await session.commit()


# --- ADR 0054: email verification and signed-in devices -------------------------------

VERIFY_DAYS = 3


async def send_verification(user: User) -> bool:
    token = sign_blob({"uid": user.id, "email": user.email}, VERIFY_DAYS * 86400, "verify-email")
    url = link(f"/ui/#verify={token}")
    return await send_email(
        user.email,
        "Confirm your email for GST Copilot",
        f"Hello {user.full_name},\n\nConfirm that this is your email address:\n\n{url}\n\n"
        f"The link works for {VERIFY_DAYS} days. If you did not sign up for GST Copilot, "
        "ignore this email.\n",
        kind="verify",
        org_id=user.org_id,
    )


class VerifyIn(BaseModel):
    token: str = Field(max_length=2000)


@router.post("/verify-email", status_code=204)
async def verify_email(body: VerifyIn, session: Session) -> None:
    """The link from the confirmation email. Works signed in or not."""
    data = read_blob(body.token, "verify-email")
    user = await session.get(User, int(str(data["uid"]))) if data else None
    # The address must still be the one the link was sent to.
    if data is None or user is None or user.email != data.get("email"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "This link has expired or is not valid.")
    if user.email_verified_at is None:
        user.email_verified_at = datetime.now(UTC)
        add_activity(
            session,
            org_id=user.org_id,
            user_id=user.id,
            kind="user.email_verified",
            summary=f"{user.full_name} confirmed their email address",
        )
        await session.commit()


@router.post("/verify-email/resend", status_code=202)
async def resend_verification(principal: CurrentUser) -> dict[str, str]:
    if principal.user.email_verified_at is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Your email is already confirmed.")
    if not email_enabled():
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Email is not set up.")
    await send_verification(principal.user)
    return {"detail": f"We sent a new link to {principal.user.email}."}


class DeviceOut(BaseModel):
    id: int
    device: str
    ip_hint: str
    created_at: str
    last_seen_at: str
    current: bool


@router.get("/sessions", response_model=list[DeviceOut])
async def list_sessions(principal: CurrentUser, session: Session) -> list[DeviceOut]:
    """Where you are signed in now."""
    now = datetime.now(UTC)
    rows = (
        (
            await session.execute(
                select(UserSession)
                .where(UserSession.user_id == principal.user.id, UserSession.revoked_at.is_(None))
                .order_by(UserSession.last_seen_at.desc())
            )
        )
        .scalars()
        .all()
    )
    out = []
    for r in rows:
        expires = aware(r.expires_at)
        if expires is not None and expires < now:
            continue
        out.append(
            DeviceOut(
                id=r.id,
                device=r.device or "Unknown device",
                ip_hint=r.ip_hint,
                created_at=(aware(r.created_at) or now).isoformat(),
                last_seen_at=(aware(r.last_seen_at) or now).isoformat(),
                current=r.sid == principal.sid,
            )
        )
    return out


@router.delete("/sessions/{session_id}", status_code=204)
async def end_session(session_id: int, principal: CurrentUser, session: Session) -> None:
    r = await session.get(UserSession, session_id)
    if r is None or r.user_id != principal.user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such session.")
    if r.revoked_at is None:
        r.revoked_at = datetime.now(UTC)
        await session.commit()
