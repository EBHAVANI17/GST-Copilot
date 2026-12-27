"""Sign in with Google or Microsoft: OpenID Connect, authorization code flow (ADR 0047).

The ID token comes straight from the provider's token endpoint over TLS, in exchange
for the one-time code and the PKCE verifier. OpenID Connect Core 3.1.3.7 lets a client
rely on that TLS connection instead of checking the token's signature. The issuer,
audience, expiry and nonce are still checked here.

Only people a firm has already added can sign in this way: the provider's verified email
must match an active user. The first sign-in links the provider's stable subject to that
user. Later sign-ins are matched by that subject, not by email.
"""

import base64
import hashlib
import json
import secrets
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import httpx

from gst_copilot.config import get_settings

# Personal Microsoft accounts (Outlook.com, Hotmail) sign in under this tenant. Their
# email is the account itself, so Microsoft has verified it.
MS_CONSUMER_TENANT = "9188040d-6c67-4c5b-b112-36a304b66dad"
STATE_SECONDS = 600
CLOCK_SKEW = 120


class SsoError(Exception):
    """Why a sign-in failed. `code` goes in the URL the browser returns to; it is one of
    the keys of the sign-in page's messages, never provider text."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Provider:
    name: str
    label: str
    client_id: str
    client_secret: str
    authorize_url: str
    token_url: str


@dataclass(frozen=True)
class Identity:
    provider: str
    subject: str
    email: str
    name: str


def providers() -> dict[str, Provider]:
    """The providers this server has credentials for."""
    s = get_settings()
    out: dict[str, Provider] = {}
    if s.google_client_id and s.google_client_secret:
        out["google"] = Provider(
            "google",
            "Google",
            s.google_client_id,
            s.google_client_secret,
            "https://accounts.google.com/o/oauth2/v2/auth",
            "https://oauth2.googleapis.com/token",
        )
    if s.microsoft_client_id and s.microsoft_client_secret:
        tenant = s.microsoft_tenant or "common"
        base = f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0"
        out["microsoft"] = Provider(
            "microsoft",
            "Microsoft",
            s.microsoft_client_id,
            s.microsoft_client_secret,
            f"{base}/authorize",
            f"{base}/token",
        )
    return out


def redirect_uri(provider: str) -> str:
    return f"{get_settings().app_base_url.rstrip('/')}/auth/sso/{provider}/callback"


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def start(p: Provider) -> tuple[str, dict[str, object]]:
    """The provider URL to send the browser to, and what to keep (signed) until it returns."""
    state = secrets.token_urlsafe(24)
    nonce = secrets.token_urlsafe(24)
    verifier = secrets.token_urlsafe(48)
    challenge = _b64url(hashlib.sha256(verifier.encode()).digest())
    params = {
        "client_id": p.client_id,
        "response_type": "code",
        "redirect_uri": redirect_uri(p.name),
        "scope": "openid email profile",
        "state": state,
        "nonce": nonce,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "prompt": "select_account",
    }
    keep: dict[str, object] = {"p": p.name, "s": state, "n": nonce, "v": verifier}
    return f"{p.authorize_url}?{urlencode(params)}", keep


async def exchange_code(p: Provider, code: str, verifier: str) -> dict[str, Any]:
    """POST the code to the provider's token endpoint; its JSON answer. Tests replace this."""
    async with httpx.AsyncClient(timeout=15) as client:
        r = await client.post(
            p.token_url,
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri(p.name),
                "client_id": p.client_id,
                "client_secret": p.client_secret,
                "code_verifier": verifier,
            },
            headers={"Accept": "application/json"},
        )
    if r.status_code != 200:
        raise SsoError("failed")
    data: dict[str, Any] = r.json()
    return data


def _claims(id_token: str) -> dict[str, Any]:
    try:
        payload = id_token.split(".")[1]
        data = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except (IndexError, ValueError):
        raise SsoError("failed") from None
    if not isinstance(data, dict):
        raise SsoError("failed")
    return data


def identity_from(p: Provider, token_response: dict[str, Any], nonce: str) -> Identity:
    """Check the ID token and return who signed in. Raises SsoError."""
    id_token = token_response.get("id_token")
    if not isinstance(id_token, str):
        raise SsoError("failed")
    c = _claims(id_token)
    aud = c.get("aud")
    if not (aud == p.client_id or (isinstance(aud, list) and p.client_id in aud)):
        raise SsoError("failed")
    now = time.time()
    try:
        exp = float(c["exp"])
    except (KeyError, TypeError, ValueError):
        raise SsoError("failed") from None
    if exp < now - CLOCK_SKEW:
        raise SsoError("failed")
    if not isinstance(c.get("nonce"), str) or not secrets.compare_digest(c["nonce"], nonce):
        raise SsoError("failed")
    subject = c.get("sub")
    if not isinstance(subject, str) or not subject:
        raise SsoError("failed")
    email = c.get("email")
    if p.name == "google":
        if c.get("iss") not in ("https://accounts.google.com", "accounts.google.com"):
            raise SsoError("failed")
        verified = c.get("email_verified") in (True, "true")
    else:
        tid = c.get("tid")
        if not isinstance(tid, str) or c.get("iss") != (
            f"https://login.microsoftonline.com/{tid}/v2.0"
        ):
            raise SsoError("failed")
        tenant = get_settings().microsoft_tenant or "common"
        if tenant not in ("common", "organizations", "consumers") and tid != tenant:
            raise SsoError("failed")
        # A work account's email claim is whatever its admin typed, unless Microsoft says
        # the domain's owner verified it (the optional xms_edov claim).
        verified = tid == MS_CONSUMER_TENANT or c.get("xms_edov") in (True, "true", 1, "1")
    if not isinstance(email, str) or "@" not in email:
        raise SsoError("unverified")
    if not verified:
        raise SsoError("unverified")
    name = c.get("name") if isinstance(c.get("name"), str) else ""
    return Identity(p.name, subject, email.strip().lower(), name or "")
