"""Sign in with Google or Microsoft (ADR 0047).

GET /auth/sso/{provider}/start sends the browser to the provider. The provider sends it
back to /auth/sso/{provider}/callback, which signs the user in and returns to /ui/.
Failures return to /ui/#sso-error=<code>. A user with two-factor sign-in returns to
/ui/#mfa=<token> and enters their code as after a password.
"""

import hmac
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, HTTPException, status
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from gst_copilot.api.auth import MFA_TOKEN_SECONDS, _cookie_secure, _finish_login, _locked
from gst_copilot.db.models import Organization, User, UserIdentity
from gst_copilot.db.session import get_session
from gst_copilot.workspace import sso
from gst_copilot.workspace.activity import add_activity
from gst_copilot.workspace.security import create_token, read_blob, sign_blob

router = APIRouter(prefix="/auth/sso", tags=["auth"])
Session = Annotated[AsyncSession, Depends(get_session)]
STATE_COOKIE = "gstc_sso"
_PURPOSE = "sso-state"


def _provider(name: str) -> sso.Provider:
    p = sso.providers().get(name)
    if p is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not Found")
    return p


def _back(fragment: str) -> RedirectResponse:
    r = RedirectResponse(f"/ui/#{fragment}", status_code=status.HTTP_303_SEE_OTHER)
    r.delete_cookie(STATE_COOKIE, path="/auth/sso")
    return r


@router.get("/{provider}/start", include_in_schema=False)
async def sso_start(provider: str) -> RedirectResponse:
    p = _provider(provider)
    url, keep = sso.start(p)
    r = RedirectResponse(url, status_code=status.HTTP_303_SEE_OTHER)
    r.set_cookie(
        STATE_COOKIE,
        sign_blob(keep, sso.STATE_SECONDS, _PURPOSE),
        max_age=sso.STATE_SECONDS,
        httponly=True,
        secure=_cookie_secure(),
        samesite="lax",  # sent on the provider's top-level redirect back to us
        path="/auth/sso",
    )
    return r


@router.get("/{provider}/callback", include_in_schema=False)
async def sso_callback(
    provider: str,
    session: Session,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    gstc_sso: Annotated[str | None, Cookie()] = None,
) -> RedirectResponse:
    p = _provider(provider)
    if error:
        return _back("sso-error=cancelled")
    keep = read_blob(gstc_sso or "", _PURPOSE)
    if (
        keep is None
        or keep.get("p") != p.name
        or not code
        or not state
        or not isinstance(keep.get("s"), str)
        or not hmac.compare_digest(str(keep["s"]), state)
    ):
        return _back("sso-error=expired")
    try:
        answer = await sso.exchange_code(p, code, str(keep["v"]))
        who = sso.identity_from(p, answer, str(keep["n"]))
    except sso.SsoError as exc:
        return _back(f"sso-error={exc.code}")
    except Exception:  # network trouble talking to the provider
        return _back("sso-error=failed")

    linked = (
        await session.execute(
            select(UserIdentity).where(
                UserIdentity.provider == who.provider, UserIdentity.subject == who.subject
            )
        )
    ).scalar_one_or_none()
    if linked is not None:
        user = await session.get(User, linked.user_id)
    else:
        user = (
            await session.execute(select(User).where(User.email == who.email))
        ).scalar_one_or_none()
        if user is None:
            return _back("sso-error=no-account")
        other = (
            await session.execute(
                select(UserIdentity.id).where(
                    UserIdentity.user_id == user.id, UserIdentity.provider == who.provider
                )
            )
        ).first()
        if other is not None:
            # This user is already linked to a different account at the same provider.
            return _back("sso-error=other-account")
    if user is None:
        return _back("sso-error=no-account")
    org = await session.get(Organization, user.org_id)
    if not user.is_active or org is None or not org.is_active:
        return _back("sso-error=deactivated")
    if _locked(user):
        return _back("sso-error=locked")
    now = datetime.now(UTC)
    if linked is None:
        linked = UserIdentity(
            user_id=user.id, provider=who.provider, subject=who.subject, email=who.email
        )
        session.add(linked)
        add_activity(
            session,
            org_id=org.id,
            user_id=user.id,
            kind="user.sso_linked",
            summary=f"{user.full_name} linked their {p.label} account ({who.email})",
        )
    linked.last_used_at = now
    # ADR 0054: Google and Microsoft confirmed this address for us.
    if user.email_verified_at is None and who.email.lower() == user.email:
        user.email_verified_at = now
    if user.totp_enabled:
        await session.commit()
        token = create_token(user.id, org.id, user.token_version, MFA_TOKEN_SECONDS, "mfa")
        return _back(f"mfa={token}")
    r = _back("signedin")
    await _finish_login(session, user, org, r, via=p.label)
    return r
