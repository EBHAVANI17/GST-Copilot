"""Four-eyes review, verification and approval service for Phase 1A Document Intelligence.

Enforces:
- Field-level candidate acceptance and manual correction audit trail.
- Procedural referential integrity for boe_total_candidate_id.
- Four-eyes separation invariant: signed_off_by != approved_by (DATA-005).
- Tenant membership role verification (REVIEWER, ACCOUNTANT, TENANT_ADMIN).
- Provenance auto-invalidation and re-verification handling.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from gst_copilot.db.auth_models import TenantMembership
from gst_copilot.db.document_models import (
    DocumentAuditLog,
    DocumentFieldCandidate,
    DocumentFieldCorrection,
    DocumentRecord,
)


class FourEyesViolationError(ValueError):
    """Raised when four-eyes separation or role authorization is violated."""

    pass


class ProvenanceIntegrityError(ValueError):
    """Raised when candidate provenance cannot be verified."""

    pass


async def verify_candidate(
    session: AsyncSession,
    tenant_id: str,
    user_id: str,
    candidate_id: uuid.UUID,
    decision: str,  # ACCEPTED, REJECTED
    override_value: str | None = None,
    correction_reason: str | None = None,
) -> DocumentFieldCandidate:
    """Verify or override an extracted field candidate.

    Args:
        session: Active async database session.
        tenant_id: Owning tenant identifier.
        user_id: Authenticated user making the verification decision.
        candidate_id: Unique candidate ID.
        decision: ACCEPTED or REJECTED.
        override_value: Optional human-corrected value if overriding.
        correction_reason: Mandatory reason when providing an override.

    Returns:
        The updated or newly created accepted candidate.
    """
    stmt = select(DocumentFieldCandidate).where(
        DocumentFieldCandidate.tenant_id == tenant_id,
        DocumentFieldCandidate.id == candidate_id,
    )
    cand = await session.scalar(stmt)
    if not cand:
        raise ValueError(f"Candidate {candidate_id} not found for tenant {tenant_id}")

    rec_stmt = select(DocumentRecord).where(
        DocumentRecord.tenant_id == tenant_id,
        DocumentRecord.id == cand.record_id,
    )
    rec = await session.scalar(rec_stmt)
    if not rec:
        raise ValueError(f"Document record {cand.record_id} not found")

    now = datetime.now(UTC)

    if decision == "ACCEPTED":
        cand.verification_decision = "ACCEPTED"
        cand.verification_decided_by = user_id
        cand.verification_decided_at = now

        # Update record field value and link provenance if BoE total
        _apply_candidate_to_record(rec, cand, user_id, now)

        await session.flush()
        return cand

    elif decision == "REJECTED":
        cand.verification_decision = "REJECTED"
        cand.verification_decided_by = user_id
        cand.verification_decided_at = now

        if override_value is not None:
            if not correction_reason:
                raise ValueError("Correction reason is required when overriding a candidate")

            # Create correction audit row
            correction = DocumentFieldCorrection(
                id=uuid.uuid4(),
                tenant_id=tenant_id,
                record_id=rec.id,
                field_name=cand.field_name,
                original_extracted_value=cand.raw_value,
                corrected_value=override_value,
                correction_reason=correction_reason,
                evidence_reference=f"Overridden candidate {candidate_id}",
                corrected_by=user_id,
                corrected_at=now,
            )
            session.add(correction)

            # Insert new verified manual candidate row
            new_cand = DocumentFieldCandidate(
                id=uuid.uuid4(),
                tenant_id=tenant_id,
                record_id=rec.id,
                document_version_id=cand.document_version_id,
                field_name=cand.field_name,
                raw_value=override_value,
                normalized_value=override_value,
                confidence=Decimal("1.0000"),
                page_number=cand.page_number,
                bounding_box=cand.bounding_box,
                source_coordinate=cand.source_coordinate,
                ocr_source="USER_MANUAL",
                is_inferred=False,
                verification_decision="ACCEPTED",
                verification_decided_by=user_id,
                verification_decided_at=now,
            )
            session.add(new_cand)
            await session.flush()

            # Apply override to record
            _apply_candidate_to_record(rec, new_cand, user_id, now)
            await session.flush()
            return new_cand

        await session.flush()
        return cand

    else:
        raise ValueError(f"Invalid verification decision: {decision}")


def _apply_candidate_to_record(
    rec: DocumentRecord, cand: DocumentFieldCandidate, user_id: str, now: datetime
) -> None:
    """Apply an accepted candidate value to the parent DocumentRecord."""
    f_name = cand.field_name
    val = cand.normalized_value

    if f_name == "supplier_gstin":
        rec.supplier_gstin = val
    elif f_name == "recipient_gstin":
        rec.recipient_gstin = val
    elif f_name == "invoice_number":
        rec.invoice_number = val
    elif f_name == "invoice_date":
        rec.invoice_date = date.fromisoformat(val) if val else None
    elif f_name == "taxable_value":
        rec.taxable_value = Decimal(val) if val else None
    elif f_name == "cgst":
        rec.cgst = Decimal(val) if val else None
    elif f_name == "sgst":
        rec.sgst = Decimal(val) if val else None
    elif f_name == "igst":
        rec.igst = Decimal(val) if val else None
    elif f_name == "cess":
        rec.cess = Decimal(val) if val else None
    elif f_name == "invoice_total":
        rec.invoice_total = Decimal(val) if val else None
    elif f_name in ("boe_total", "total_customs_duty_payable"):
        rec.total_customs_duty_payable = Decimal(val) if val else None
        rec.boe_total_candidate_id = cand.id
        rec.boe_total_provenance_verified = True
        rec.boe_total_verified_by = user_id
        rec.boe_total_verified_at = now
        rec.boe_total_verification_decision = "ACCEPTED"
        rec.boe_total_semantic_type = "DUTY_PAYABLE"
        rec.boe_total_bounding_box = cand.bounding_box
        rec.boe_total_source_page = cand.page_number
    elif f_name == "assessable_value":
        rec.assessable_value = Decimal(val) if val else None
    elif f_name == "basic_customs_duty":
        rec.basic_customs_duty = Decimal(val) if val else None
    elif f_name == "social_welfare_surcharge":
        rec.social_welfare_surcharge = Decimal(val) if val else None


async def sign_off_record(
    session: AsyncSession,
    tenant_id: str,
    user_id: str,
    record_id: uuid.UUID,
) -> DocumentRecord:
    """Transition a DocumentRecord to SIGNED_OFF status after review.

    Requires an active membership with REVIEWER, ACCOUNTANT, or TENANT_ADMIN role.
    """
    mem_stmt = select(TenantMembership).where(
        TenantMembership.tenant_id == tenant_id,
        TenantMembership.user_id == user_id,
        TenantMembership.status == "ACTIVE",
    )
    membership = await session.scalar(mem_stmt)
    if not membership or membership.role not in ("REVIEWER", "ACCOUNTANT", "TENANT_ADMIN"):
        raise FourEyesViolationError(
            f"User {user_id} does not hold an active review role in tenant {tenant_id}"
        )

    rec_stmt = select(DocumentRecord).where(
        DocumentRecord.tenant_id == tenant_id,
        DocumentRecord.id == record_id,
    )
    rec = await session.scalar(rec_stmt)
    if not rec:
        raise ValueError(f"Document record {record_id} not found")

    if rec.processing_status not in ("VALIDATED", "NEEDS_REVIEW"):
        raise ValueError(
            f"Cannot sign off record in {rec.processing_status} status "
            "(must be VALIDATED or NEEDS_REVIEW)"
        )

    now = datetime.now(UTC)

    # Set PostgreSQL context GUCs for database triggers
    await session.execute(text(f"SET LOCAL app.current_tenant_id = '{tenant_id}'"))
    await session.execute(text(f"SET LOCAL app.authenticated_user_id = '{user_id}'"))

    rec.signed_off_by = user_id
    rec.signed_off_at = now
    rec.processing_status = "SIGNED_OFF"

    # Log audit entry
    audit = DocumentAuditLog(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        document_id=rec.document_id,
        user_id=user_id,
        action="SIGNOFF",
        details={"record_id": str(record_id), "signed_off_at": now.isoformat()},
    )
    session.add(audit)
    await session.flush()

    return rec


async def approve_record(
    session: AsyncSession,
    tenant_id: str,
    user_id: str,
    record_id: uuid.UUID,
    idempotency_key: str | None = None,
    approval_reason: str = "Standard Approval",
) -> DocumentRecord:
    """Approve a SIGNED_OFF DocumentRecord into the official financial baseline.

    Enforces Four-Eyes separation: approved_by cannot be the same user as signed_off_by.
    Requires an active membership with ACCOUNTANT or TENANT_ADMIN role.
    """
    mem_stmt = select(TenantMembership).where(
        TenantMembership.tenant_id == tenant_id,
        TenantMembership.user_id == user_id,
        TenantMembership.status == "ACTIVE",
    )
    membership = await session.scalar(mem_stmt)
    if not membership or membership.role not in ("ACCOUNTANT", "TENANT_ADMIN"):
        raise FourEyesViolationError(
            f"User {user_id} does not hold an active approver role in tenant {tenant_id}"
        )

    rec_stmt = select(DocumentRecord).where(
        DocumentRecord.tenant_id == tenant_id,
        DocumentRecord.id == record_id,
    )
    rec = await session.scalar(rec_stmt)
    if not rec:
        raise ValueError(f"Document record {record_id} not found")

    if rec.processing_status != "SIGNED_OFF":
        raise ValueError(
            f"Cannot approve record in {rec.processing_status} status (must be SIGNED_OFF)"
        )

    # Strict Four-Eyes Separation: Sign-off user and Approver cannot be the same individual
    if rec.signed_off_by == user_id:
        raise FourEyesViolationError(
            f"Four-Eyes Violation: Approver {user_id} cannot be the same user "
            f"who signed off {rec.signed_off_by}"
        )

    now = datetime.now(UTC)

    # Set PostgreSQL context GUCs for database triggers
    await session.execute(text(f"SET LOCAL app.current_tenant_id = '{tenant_id}'"))
    await session.execute(text(f"SET LOCAL app.authenticated_user_id = '{user_id}'"))

    rec.approved_by = user_id
    rec.approved_at = now
    rec.approval_reason = approval_reason
    rec.approval_idempotency_key = idempotency_key or str(uuid.uuid4())
    rec.processing_status = "APPROVED"

    # Log audit entry
    audit = DocumentAuditLog(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        document_id=rec.document_id,
        user_id=user_id,
        action="APPROVE",
        details={
            "record_id": str(record_id),
            "approved_at": now.isoformat(),
            "signed_off_by": rec.signed_off_by,
        },
    )
    session.add(audit)
    await session.flush()

    return rec
