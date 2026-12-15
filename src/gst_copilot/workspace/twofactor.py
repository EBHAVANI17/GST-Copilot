"""Two-factor sign-in with an authenticator app (TOTP, RFC 6238), standard library only.

- Codes: 6 digits, 30-second steps, HMAC-SHA1. These are the defaults every
  authenticator app (Google Authenticator, Microsoft Authenticator, 1Password...) uses.
  One step either side is accepted for clock drift. A step is never accepted twice.
- The secret is stored sealed: XOR with an HMAC-SHA256 keystream (counter mode) under a key
  derived from SECRET_KEY and a random per-secret nonce, plus an HMAC tag. A database dump
  alone does not reveal it. Changing SECRET_KEY makes every sealed secret unreadable, so
  users must enrol again (ADR 0034).
- Recovery codes: 10 single-use codes, stored only as SHA-256 hashes.
"""

import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote

from gst_copilot.config import get_settings

STEP_SECONDS = 30
DIGITS = 6
RECOVERY_CODES = 10


def new_secret() -> str:
    """A random 160-bit secret in base32, as authenticator apps expect."""
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def _b32decode(secret: str) -> bytes:
    s = secret.upper().replace(" ", "")
    return base64.b32decode(s + "=" * (-len(s) % 8))


def code_at(secret: str, step: int) -> str:
    digest = hmac.new(_b32decode(secret), struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    value = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(value % 10**DIGITS).zfill(DIGITS)


def current_step(now: float | None = None) -> int:
    return int((time.time() if now is None else now) // STEP_SECONDS)


def verify_code(
    secret: str, code: str, last_step: int | None, now: float | None = None
) -> int | None:
    """The time step the code belongs to, if it is valid and newer than last_step; else None."""
    code = code.strip().replace(" ", "")
    if not (len(code) == DIGITS and code.isdigit()):
        return None
    step = current_step(now)
    for candidate in (step - 1, step, step + 1):
        if last_step is not None and candidate <= last_step:
            continue
        if hmac.compare_digest(code_at(secret, candidate), code):
            return candidate
    return None


def otpauth_uri(secret: str, account: str, issuer: str = "GST Copilot") -> str:
    label = quote(f"{issuer}:{account}")
    return (
        f"otpauth://totp/{label}?secret={secret}&issuer={quote(issuer)}"
        f"&algorithm=SHA1&digits={DIGITS}&period={STEP_SECONDS}"
    )


# --- sealing the secret at rest ------------------------------------------------------


def _keys() -> tuple[bytes, bytes]:
    root = hashlib.sha256(("totp-seal:" + get_settings().secret_key).encode()).digest()
    enc = hmac.new(root, b"enc", hashlib.sha256).digest()
    mac = hmac.new(root, b"mac", hashlib.sha256).digest()
    return enc, mac


def _stream(key: bytes, nonce: bytes, length: int) -> bytes:
    out = b""
    counter = 0
    while len(out) < length:
        out += hmac.new(key, nonce + struct.pack(">I", counter), hashlib.sha256).digest()
        counter += 1
    return out[:length]


def seal(secret: str) -> str:
    enc, mac = _keys()
    nonce = secrets.token_bytes(16)
    data = secret.encode()
    body = bytes(a ^ b for a, b in zip(data, _stream(enc, nonce, len(data)), strict=True))
    tag = hmac.new(mac, nonce + body, hashlib.sha256).digest()[:16]
    return "v1$" + base64.urlsafe_b64encode(nonce + tag + body).decode()


def unseal(sealed: str) -> str | None:
    """The secret, or None if it was sealed under another SECRET_KEY or was tampered with."""
    try:
        version, payload = sealed.split("$", 1)
        if version != "v1":
            return None
        raw = base64.urlsafe_b64decode(payload)
    except (ValueError, TypeError):
        return None
    nonce, tag, body = raw[:16], raw[16:32], raw[32:]
    enc, mac = _keys()
    if not hmac.compare_digest(tag, hmac.new(mac, nonce + body, hashlib.sha256).digest()[:16]):
        return None
    return bytes(a ^ b for a, b in zip(body, _stream(enc, nonce, len(body)), strict=True)).decode()


# --- recovery codes -------------------------------------------------------------------


def _norm(code: str) -> str:
    return code.strip().lower().replace("-", "").replace(" ", "")


def hash_recovery(code: str) -> str:
    return hashlib.sha256(("recovery:" + _norm(code)).encode()).hexdigest()


def new_recovery_codes() -> tuple[list[str], list[str]]:
    """(codes to show the user once, hashes to store)."""
    codes = []
    for _ in range(RECOVERY_CODES):
        raw = secrets.token_hex(5)  # 10 hex characters
        codes.append(f"{raw[:5]}-{raw[5:]}")
    return codes, [hash_recovery(c) for c in codes]


def use_recovery_code(code: str, stored: list[str] | None) -> list[str] | None:
    """The remaining hashes if `code` is one of them (it is used up); else None."""
    if not stored or len(_norm(code)) != 10:
        return None
    h = hash_recovery(code)
    for item in stored:
        if hmac.compare_digest(item, h):
            return [x for x in stored if x != item]
    return None
