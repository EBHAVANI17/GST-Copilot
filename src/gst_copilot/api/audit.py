"""GET /audit and GET /audit/verify: the tenant's tamper-evident audit trail (ADR 0030).

Both only ever read the caller's own tenant. /audit/verify recomputes every hash in the
chain and reports the first entry that was changed, inserted or removed.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel

from gst_copilot.governance.audit import AuditLog, get_audit_log, verify_chain
from gst_copilot.governance.tenant import get_tenant

router = APIRouter(tags=["audit"])
OFF = "The audit trail is switched off (AUDIT_LOG_ENABLED=false)."


class AuditEntryOut(BaseModel):
    seq: int
    created_at: str
    request_id: str | None
    action: str
    detail: dict[str, Any]
    prev_hash: str
    hash: str


class AuditListResponse(BaseModel):
    tenant: str
    entries: list[AuditEntryOut]  # newest first


class AuditVerifyResponse(BaseModel):
    tenant: str
    ok: bool
    entries: int
    first_bad_seq: int | None
    reason: str | None
    head_hash: str | None  # keep a copy elsewhere: a rewritten trail can't reproduce it


def _require(audit: AuditLog | None) -> AuditLog:
    if audit is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, OFF)
    return audit


@router.get("/audit", response_model=AuditListResponse)
async def list_audit(
    tenant: Annotated[str, Depends(get_tenant)],
    audit: Annotated[AuditLog | None, Depends(get_audit_log)],
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
) -> AuditListResponse:
    entries = await _require(audit).recent(tenant, limit)
    return AuditListResponse(tenant=tenant, entries=[AuditEntryOut(**e.public()) for e in entries])


@router.get("/audit/verify", response_model=AuditVerifyResponse)
async def verify_audit(
    tenant: Annotated[str, Depends(get_tenant)],
    audit: Annotated[AuditLog | None, Depends(get_audit_log)],
) -> AuditVerifyResponse:
    check = verify_chain(await _require(audit).all(tenant))
    return AuditVerifyResponse(
        tenant=tenant,
        ok=check.ok,
        entries=check.entries,
        first_bad_seq=check.first_bad_seq,
        reason=check.reason,
        head_hash=check.head_hash,
    )
