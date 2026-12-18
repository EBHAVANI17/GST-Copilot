"""The connection to a GST Suvidha Provider (GSP), which files returns with GSTN (ADR 0039).

Filing with GSTN takes the same steps through every GSP:

1. The taxpayer's GST portal username gets an OTP; with it the GSP opens a session.
2. The return JSON is saved (uploaded); GSTN checks it and reports errors per row.
3. The authorised signatory gets an EVC OTP; with their PAN and that OTP the return is
   filed and GSTN gives an ARN.

Each GSP wraps these in its own API and keys, so each needs a small adapter. Only the
sandbox adapter ships today: it walks through the steps without contacting anyone, so a
firm can try the workflow and a demo can show it. A live adapter is added once the firm
signs with a GSP and has its sandbox keys to test against.
"""

import hashlib
import secrets
import time
from dataclasses import dataclass, field
from typing import Any, Protocol

from gst_copilot.config import get_settings

SANDBOX_OTP = "575757"
SESSION_SECONDS = 6 * 3600


class GspError(Exception):
    """A step failed; the message is safe to show to the user."""


@dataclass
class SaveStatus:
    state: str  # "processed" | "error" | "pending"
    errors: list[str] = field(default_factory=list)


class Gsp(Protocol):
    name: str
    live: bool

    async def request_otp(self, gstin: str, username: str) -> None: ...

    async def open_session(self, gstin: str, username: str, otp: str) -> str: ...

    async def save_return(
        self, token: str, gstin: str, form: str, fp: str, payload: dict[str, Any]
    ) -> str: ...

    async def save_status(self, token: str, gstin: str, reference: str) -> SaveStatus: ...

    async def request_evc_otp(self, token: str, gstin: str, pan: str) -> None: ...

    async def file_return(
        self, token: str, gstin: str, form: str, fp: str, pan: str, evc_otp: str
    ) -> str: ...


def _check_payload(gstin: str, fp: str, payload: dict[str, Any]) -> list[str]:
    """The checks GSTN makes first; a live GSP reports them in its own words."""
    errors = []
    if payload.get("gstin") != gstin:
        errors.append("GSTIN in the return does not match the session's GSTIN.")
    if payload.get("fp", payload.get("ret_period")) != fp:
        errors.append("Return period in the JSON does not match the filing period.")
    for row in payload.get("b2cs", []):
        if row.get("txval", 0) < 0:
            errors.append(f"B2CS {row.get('pos')} at {row.get('rt')}%: negative taxable value.")
    for party in payload.get("b2b", []):
        if party.get("ctin") == gstin:
            errors.append(f"B2B: recipient {gstin} is the supplier itself.")
    return errors


class SandboxGsp:
    """Walks through the filing steps without contacting GSTN. The OTP is always 575757."""

    name = "sandbox"
    live = False

    def __init__(self) -> None:
        self._sessions: dict[str, tuple[str, float]] = {}
        self._saved: dict[str, tuple[str, str, dict[str, Any]]] = {}

    async def request_otp(self, gstin: str, username: str) -> None:
        if not username.strip():
            raise GspError("Enter the client's GST portal username.")

    async def open_session(self, gstin: str, username: str, otp: str) -> str:
        if otp.strip() != SANDBOX_OTP:
            raise GspError(f"Wrong OTP. In the sandbox the OTP is {SANDBOX_OTP}.")
        token = "sbx-" + secrets.token_hex(12)
        self._sessions[token] = (gstin, time.time() + SESSION_SECONDS)
        return token

    def _session(self, token: str, gstin: str) -> None:
        held = self._sessions.get(token)
        if held is None or held[0] != gstin or held[1] < time.time():
            raise GspError("The GST session has expired. Request a new OTP.")

    async def save_return(
        self, token: str, gstin: str, form: str, fp: str, payload: dict[str, Any]
    ) -> str:
        self._session(token, gstin)
        ref = "SBX" + hashlib.sha256(f"{gstin}{fp}{time.time()}".encode()).hexdigest()[:12].upper()
        self._saved[ref] = (gstin, fp, payload)
        return ref

    async def save_status(self, token: str, gstin: str, reference: str) -> SaveStatus:
        self._session(token, gstin)
        saved = self._saved.get(reference)
        if saved is None:
            raise GspError("No upload with that reference.")
        errors = _check_payload(gstin, saved[1], saved[2])
        return SaveStatus("error" if errors else "processed", errors)

    async def request_evc_otp(self, token: str, gstin: str, pan: str) -> None:
        self._session(token, gstin)

    async def file_return(
        self, token: str, gstin: str, form: str, fp: str, pan: str, evc_otp: str
    ) -> str:
        self._session(token, gstin)
        if evc_otp.strip() != SANDBOX_OTP:
            raise GspError(f"Wrong EVC OTP. In the sandbox the OTP is {SANDBOX_OTP}.")
        return f"SANDBOX-AA{gstin[:2]}{fp}{secrets.token_hex(3).upper()}"


_sandbox = SandboxGsp()


def get_gsp() -> Gsp | None:
    """The configured GSP, or None when filing goes through the portal by hand."""
    mode = get_settings().gsp_mode.strip().lower()
    if mode in ("", "off", "none"):
        return None
    if mode == "sandbox":
        return _sandbox
    raise GspError(
        f"GSP_MODE is '{mode}', but no adapter for that provider is installed yet. "
        "Set GSP_MODE=off or sandbox."
    )


def gsp_info() -> dict[str, Any]:
    try:
        gsp = get_gsp()
    except GspError as exc:
        return {
            "mode": get_settings().gsp_mode,
            "available": False,
            "live": False,
            "note": str(exc),
        }
    if gsp is None:
        return {
            "mode": "off",
            "available": False,
            "live": False,
            "note": "Download the JSON and upload it on the GST portal, then record the ARN.",
        }
    return {
        "mode": gsp.name,
        "available": True,
        "live": gsp.live,
        "note": f"Practice run: nothing is sent to GSTN. The OTP is {SANDBOX_OTP}."
        if not gsp.live
        else "Live filing with GSTN.",
    }
