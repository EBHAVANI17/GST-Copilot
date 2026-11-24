"""Cryptographic Identity Assertion utilities for Phase 1 Document Intelligence.

Implements Proposed Baseline v3.5 specifications:
- Canonical payload formulation:
    v1|<octets>:tenant|<octets>:user|<octets>:role|<nonce>|<issued_at>|<expires_at>|<request_hash>
- HMAC-SHA256 signing and verification
- 300s max lifetime and clock skew checks
"""

import base64
import hashlib
import hmac
import time
import uuid
from typing import Any


def format_canonical_payload(
    tenant_id: str,
    user_id: str,
    role: str,
    nonce: uuid.UUID | str,
    issued_at: int,
    expires_at: int,
    request_hash: str,
) -> bytes:
    """Format the canonical assertion payload byte-for-byte.

    Matches fn_verify_identity_assertion specification.
    """
    tenant_b = tenant_id.encode("utf-8")
    user_b = user_id.encode("utf-8")
    role_b = role.encode("utf-8")
    nonce_str = str(nonce)

    payload = (
        f"v1|{len(tenant_b)}:{tenant_id}|{len(user_b)}:{user_id}|{len(role_b)}:{role}|"
        f"{nonce_str}|{issued_at}|{expires_at}|{request_hash}"
    )
    return payload.encode("utf-8")


def mint_identity_assertion(
    key_id: str,
    key_material: bytes,
    tenant_id: str,
    user_id: str,
    role: str,
    request_hash: str,
    ttl_seconds: int = 300,
    nonce: uuid.UUID | None = None,
) -> dict[str, Any]:
    """Mint a signed identity assertion dictionary."""
    if len(key_material) != 32:
        raise ValueError(f"Key material must be exactly 32 bytes, got {len(key_material)}")
    if ttl_seconds <= 0 or ttl_seconds > 300:
        raise ValueError(f"TTL must be between 1 and 300 seconds, got {ttl_seconds}")
    if len(request_hash) != 64:
        raise ValueError("request_hash must be a 64-character lowercase hex string")

    now = int(time.time())
    exp = now + ttl_seconds
    if nonce is None:
        nonce = uuid.uuid4()

    payload = format_canonical_payload(
        tenant_id=tenant_id,
        user_id=user_id,
        role=role,
        nonce=nonce,
        issued_at=now,
        expires_at=exp,
        request_hash=request_hash,
    )
    signature = hmac.new(key_material, payload, hashlib.sha256).digest()
    sig_b64 = base64.b64encode(signature).decode("ascii")

    return {
        "v": "1",
        "key_id": key_id,
        "tenant_id": tenant_id,
        "user_id": user_id,
        "role": role,
        "nonce": str(nonce),
        "issued_at": now,
        "expires_at": exp,
        "request_hash": request_hash,
        "signature": sig_b64,
    }


def verify_identity_assertion_python(
    assertion: dict[str, Any],
    key_material: bytes,
    expected_tenant_id: str,
    expected_user_id: str,
) -> bool:
    """Verify an assertion dictionary against key material and expected caller context."""
    if not isinstance(assertion, dict):
        return False
    if assertion.get("v") != "1":
        return False
    if assertion.get("tenant_id") != expected_tenant_id:
        return False
    if assertion.get("user_id") != expected_user_id:
        return False

    role = assertion.get("role", "")
    if not role:
        return False

    reqhash = assertion.get("request_hash", "")
    if len(reqhash) != 64:
        return False

    try:
        iat = int(assertion["issued_at"])
        exp = int(assertion["expires_at"])
        nonce = uuid.UUID(assertion["nonce"])
        sig = base64.b64decode(assertion["signature"])
    except Exception:
        return False

    now = int(time.time())
    if exp <= iat or exp - iat > 300:
        return False
    if iat < now - 60 or exp < now:
        return False

    payload = format_canonical_payload(
        tenant_id=expected_tenant_id,
        user_id=expected_user_id,
        role=role,
        nonce=nonce,
        issued_at=iat,
        expires_at=exp,
        request_hash=reqhash,
    )
    expected_sig = hmac.new(key_material, payload, hashlib.sha256).digest()
    return hmac.compare_digest(sig, expected_sig)
