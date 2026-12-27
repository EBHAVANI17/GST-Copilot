"""Passwords and login tokens, with the standard library only.

Passwords: scrypt (memory-hard), random 16-byte salt, stored as
``scrypt$n$r$p$salt$hash`` so the cost can be raised later without breaking old hashes.

Tokens: ``base64url(payload).base64url(HMAC-SHA256(secret, payload))``. The payload holds
the user id, organization id, the user's token_version and an expiry. Bumping
token_version (password change, deactivation, "sign out everywhere") revokes every
older token without a token store.
"""

import asyncio
import base64
import hashlib
import hmac
import json
import secrets
import time
from dataclasses import dataclass

from gst_copilot.config import get_settings

_N, _R, _P = 2**14, 8, 1
MIN_PASSWORD_CHARS = 10


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P, dklen=32)
    return f"scrypt${_N}${_R}${_P}${salt.hex()}${digest.hex()}"


async def hash_password_async(password: str) -> str:
    """hash_password in a worker thread: scrypt takes tens of milliseconds of CPU (far
    more on a small shared instance), and in the event loop it would stall every other
    request meanwhile."""
    return await asyncio.to_thread(hash_password, password)


async def verify_password_async(password: str, stored: str) -> bool:
    """verify_password in a worker thread (see hash_password_async)."""
    return await asyncio.to_thread(verify_password, password, stored)


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, n, r, p, salt_hex, hash_hex = stored.split("$")
        if algo != "scrypt":
            return False
        digest = hashlib.scrypt(
            password.encode(),
            salt=bytes.fromhex(salt_hex),
            n=int(n),
            r=int(r),
            p=int(p),
            dklen=len(hash_hex) // 2,
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(digest.hex(), hash_hex)


def password_problem(password: str) -> str | None:
    """A reason the password is too weak, or None."""
    if len(password) < MIN_PASSWORD_CHARS:
        return f"Password must have at least {MIN_PASSWORD_CHARS} characters."
    if len(password) > 200:
        return "Password must have at most 200 characters."
    if password.isdigit() or password.isalpha():
        return "Password must mix letters with numbers or symbols."
    return None


def temporary_password() -> str:
    """A one-time password an admin hands to a new employee."""
    return secrets.token_urlsafe(12) + "-1a"


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _sign(body: str) -> str:
    key = get_settings().secret_key.encode()
    return _b64(hmac.new(key, body.encode(), hashlib.sha256).digest())


@dataclass(frozen=True)
class TokenClaims:
    user_id: int
    org_id: int
    version: int
    expires_at: int
    sid: str | None = None  # ADR 0054: the signed-in device; None in older tokens


def create_token(
    user_id: int,
    org_id: int,
    version: int,
    ttl_seconds: int | None = None,
    purpose: str = "access",
    sid: str | None = None,
) -> str:
    """A signed token. purpose "access" signs a user in; "setpw" only lets them set a
    password once (invite and reset links). Each is refused where the other is expected."""
    ttl = ttl_seconds if ttl_seconds is not None else get_settings().access_token_ttl_minutes * 60
    payload = {
        "sub": user_id,
        "org": org_id,
        "ver": version,
        "exp": int(time.time()) + ttl,
        "pur": purpose,
    }
    if sid:
        payload["sid"] = sid
    body = _b64(json.dumps(payload, separators=(",", ":")).encode())
    return f"{body}.{_sign(body)}"


def decode_token(token: str, purpose: str = "access") -> TokenClaims | None:
    """The claims of a valid, unexpired token for `purpose` signed with our key; else None."""
    try:
        body, signature = token.split(".")
        if not hmac.compare_digest(signature, _sign(body)):
            return None
        data = json.loads(_unb64(body))
        if data.get("pur", "access") != purpose:
            return None
        claims = TokenClaims(
            user_id=int(data["sub"]),
            org_id=int(data["org"]),
            version=int(data["ver"]),
            expires_at=int(data["exp"]),
            sid=str(data["sid"]) if data.get("sid") else None,
        )
    except (ValueError, KeyError, TypeError):
        return None
    if claims.expires_at < time.time():
        return None
    return claims


def sign_blob(data: dict[str, object], ttl_seconds: int, purpose: str) -> str:
    """A small signed, expiring JSON value (e.g. the sign-in-with-Google state cookie)."""
    payload = {"d": data, "exp": int(time.time()) + ttl_seconds, "pur": purpose}
    body = _b64(json.dumps(payload, separators=(",", ":")).encode())
    return f"{body}.{_sign(body)}"


def read_blob(token: str, purpose: str) -> dict[str, object] | None:
    """The data of a valid, unexpired sign_blob value for `purpose`; else None."""
    try:
        body, signature = token.split(".")
        if not hmac.compare_digest(signature, _sign(body)):
            return None
        payload = json.loads(_unb64(body))
        if payload.get("pur") != purpose or int(payload["exp"]) < time.time():
            return None
        data = payload["d"]
    except (ValueError, KeyError, TypeError):
        return None
    return data if isinstance(data, dict) else None
