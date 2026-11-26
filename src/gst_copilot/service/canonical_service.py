"""Canonical Financial Ledger and CDN Linking Service for Phase 1B.

Enforces:
- Deterministic canonical promotion under statutory FY Rule 46(b).
- Concurrency serialization via transaction advisory locking.
- Idempotent replay handling for previously promoted source records.
- Automatic conflict routing to DUPLICATE_REVIEW upon duplicate upload collisions.
- Monotonic supersession and strict append-only audit trail.
- Bidirectional Credit/Debit Note (CDN) linking to original invoices.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from gst_copilot.db.auth_models import TenantMembership
from gst_copilot.db.canonical_models import (
    CanonicalInvoice,
    CanonicalInvoiceEvent,
    CanonicalInvoiceLine,
    CanonicalInvoiceVersion,
    CanonicalTaxSummary,
    CreditDebitNoteLink,
)
from gst_copilot.db.document_models import (
    DocumentAuditLog,
    DocumentRecord,
    DocumentRecordLine,
    DocumentValidationIssue,
)
from gst_copilot.service.review_service import FourEyesViolationError as FourEyesViolationError


class CanonicalPromotionError(ValueError):
    """Raised when canonical promotion violates statutory invariants."""

    pass


class CanonicalSupersessionError(ValueError):
    """Raised when canonical supersession violates immutability or lineage rules."""

    pass


@dataclass
class CanonicalPromotionResult:
    """Outcome of promoting an approved DocumentRecord to the canonical ledger."""

    canonical_id: uuid.UUID | None
    promotion_status: str  # SUCCESS, ALREADY_PROMOTED, DUPLICATE_REVIEW_ROUTED, FAILED
    conflict_canonical_id: uuid.UUID | None
    message: str


def compute_financial_year(effective_date: date | str) -> str:
    """Compute statutory financial year under GST Rule 46(b) (e.g., '2024-25')."""
    if isinstance(effective_date, str):
        try:
            effective_date = date.fromisoformat(effective_date[:10])
        except Exception:
            return "2024-25"
    if effective_date.month >= 4:
        return f"{effective_date.year}-{str((effective_date.year + 1) % 100).zfill(2)}"
    else:
        return f"{effective_date.year - 1}-{str(effective_date.year % 100).zfill(2)}"


async def promote_record_to_canonical(
    session: AsyncSession,
    tenant_id: str,
    record_id: uuid.UUID,
    promoted_by: str,
) -> CanonicalPromotionResult:
    """Promote an APPROVED DocumentRecord to an authoritative CanonicalInvoice.

    Args:
        session: Active async database session.
        tenant_id: Tenant identifier.
        record_id: DocumentRecord primary key.
        promoted_by: User ID performing the promotion (must be ACCOUNTANT or TENANT_ADMIN).

    Returns:
        CanonicalPromotionResult with promotion status and canonical ID.
    """
    # 1. Tenant Context & Role Authorization Verification
    mem_stmt = select(TenantMembership).where(
        TenantMembership.tenant_id == tenant_id,
        TenantMembership.user_id == promoted_by,
        TenantMembership.status == "ACTIVE",
    )
    membership = await session.scalar(mem_stmt)
    if not membership or membership.role not in ("ACCOUNTANT", "TENANT_ADMIN"):
        raise FourEyesViolationError(
            f"User {promoted_by} is not authorized to promote records to canonical "
            f"(must be ACCOUNTANT or TENANT_ADMIN in tenant {tenant_id})"
        )

    # 2. Lock and Fetch Parent Document Record
    rec_stmt = (
        select(DocumentRecord)
        .where(
            DocumentRecord.tenant_id == tenant_id,
            DocumentRecord.id == record_id,
        )
        .with_for_update()
    )
    rec = await session.scalar(rec_stmt)
    if not rec:
        raise ValueError(f"Document record {record_id} not found in tenant {tenant_id}")

    # Determine statutory financial year
    effective_date = rec.invoice_date or rec.boe_date
    if effective_date is None:
        raise CanonicalPromotionError(
            f"Promotion rejected: Document record {record_id} has no invoice_date or "
            "boe_date to determine statutory financial year."
        )
    fin_year = compute_financial_year(effective_date)

    # Set PostgreSQL context GUCs for triggers
    is_postgres = session.bind is not None and session.bind.dialect.name == "postgresql"
    if is_postgres:
        await session.execute(text(f"SET LOCAL app.current_tenant_id = '{tenant_id}'"))
        await session.execute(text(f"SET LOCAL app.authenticated_user_id = '{promoted_by}'"))
        identity_key = json.dumps(
            [
                rec.record_category,
                rec.supplier_gstin or "",
                rec.recipient_gstin or "",
                rec.port_code or "",
                rec.invoice_number or "",
                rec.boe_number or "",
                fin_year,
                str(rec.boe_date) if rec.boe_date else "",
            ]
        )
        await session.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:tid), hashtext(:key))"),
            {"tid": tenant_id, "key": identity_key},
        )

    # 4. Status and Completeness Validation
    if rec.processing_status != "APPROVED":
        raise CanonicalPromotionError(
            f"Promotion rejected: Document record {record_id} must be in APPROVED status "
            f"(current status: {rec.processing_status})"
        )

    if rec.record_category == "BILL_OF_ENTRY":
        if (
            not rec.port_code
            or not rec.boe_number
            or not rec.boe_date
            or rec.assessable_value is None
            or rec.customs_igst_taxable_base is None
            or rec.taxable_value is None
            or rec.invoice_total is None
        ):
            raise CanonicalPromotionError(
                f"Promotion rejected: Bill of Entry record {record_id} has incomplete customs "
                "identity or valuation (port_code, boe_number, boe_date, assessable_value, totals)."
            )
    elif rec.record_category == "ISD_DISTRIBUTION":
        if (
            not rec.supplier_gstin
            or not rec.invoice_number
            or not rec.invoice_date
            or rec.invoice_total is None
        ):
            raise CanonicalPromotionError(
                f"Promotion rejected: ISD distribution record {record_id} has incomplete "
                "distribution identity."
            )
    else:
        if (
            not rec.supplier_gstin
            or not rec.invoice_number
            or not rec.invoice_date
            or rec.taxable_value is None
            or rec.invoice_total is None
        ):
            raise CanonicalPromotionError(
                f"Promotion rejected: Document record {record_id} has incomplete statutory "
                "identity or financial totals."
            )

    # 5. State Recheck: Case 1 — Idempotent Replay (Same Source Record)
    existing_by_source_stmt = select(CanonicalInvoice).where(
        CanonicalInvoice.tenant_id == tenant_id,
        CanonicalInvoice.source_record_id == record_id,
    )
    existing_by_source = await session.scalar(existing_by_source_stmt)
    if existing_by_source is not None:
        return CanonicalPromotionResult(
            canonical_id=existing_by_source.id,
            promotion_status="ALREADY_PROMOTED",
            conflict_canonical_id=None,
            message="Record was already promoted to canonical ledger",
        )

    # 6. State Recheck: Case 2 — Different Source Record Duplicate / Conflict Collision
    conflict_query = select(CanonicalInvoice).where(
        CanonicalInvoice.tenant_id == tenant_id,
        CanonicalInvoice.status == "ACTIVE",
    )
    if rec.record_category == "BILL_OF_ENTRY":
        conflict_query = conflict_query.where(
            CanonicalInvoice.doc_type == "BILL_OF_ENTRY",
            CanonicalInvoice.port_code == rec.port_code,
            CanonicalInvoice.boe_number == rec.boe_number,
            CanonicalInvoice.boe_date == rec.boe_date,
        )
    elif rec.record_category == "RCM_SELF_INVOICE":
        conflict_query = conflict_query.where(
            CanonicalInvoice.doc_type == "RCM_SELF_INVOICE",
            CanonicalInvoice.recipient_gstin == rec.recipient_gstin,
            CanonicalInvoice.invoice_number == rec.invoice_number,
            CanonicalInvoice.financial_year == fin_year,
        )
    else:
        conflict_query = conflict_query.where(
            CanonicalInvoice.doc_type == rec.record_category,
            CanonicalInvoice.supplier_gstin == rec.supplier_gstin,
            CanonicalInvoice.invoice_number == rec.invoice_number,
            CanonicalInvoice.financial_year == fin_year,
        )

    conflicting_can = await session.scalar(conflict_query)
    if conflicting_can is not None and conflicting_can.source_record_id != record_id:
        # Route to DUPLICATE_REVIEW and record audit log and validation issue
        rec.processing_status = "DUPLICATE_REVIEW"
        conflict_notes = (
            f"Duplicate canonical conflict: active canonical invoice {conflicting_can.id} "
            f"from source record {conflicting_can.source_record_id} in FY {fin_year}"
        )
        rec.duplicate_review_notes = conflict_notes

        issue = DocumentValidationIssue(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            record_id=record_id,
            issue_code="DUPLICATE_CANONICAL_CONFLICT",
            severity="ERROR",
            field_name="invoice_number",
            message=(
                f"Promotion conflict: An active canonical invoice ({conflicting_can.id}) "
                f"already exists with the same business identity in FY {fin_year} "
                f"(from source record {conflicting_can.source_record_id}). "
                "Record routed to DUPLICATE_REVIEW."
            ),
        )
        session.add(issue)

        audit = DocumentAuditLog(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            document_id=rec.document_id,
            user_id=promoted_by,
            action="STATUS_CHANGE",
            details={
                "record_id": str(record_id),
                "actor_role": membership.role,
                "previous_state": {"processing_status": "APPROVED"},
                "new_state": {
                    "processing_status": "DUPLICATE_REVIEW",
                    "conflict_canonical_id": str(conflicting_can.id),
                },
                "justification": (
                    "Automatic routing to DUPLICATE_REVIEW due to active canonical conflict"
                ),
            },
            timestamp=datetime.now(UTC),
        )
        session.add(audit)
        await session.flush()

        return CanonicalPromotionResult(
            canonical_id=None,
            promotion_status="DUPLICATE_REVIEW_ROUTED",
            conflict_canonical_id=conflicting_can.id,
            message=(
                f"Duplicate commercial upload detected: Conflicting canonical record "
                f"{conflicting_can.id} exists. Source record {record_id} routed to "
                "DUPLICATE_REVIEW."
            ),
        )

    # 7. Case 3: Clean New Promotion — Insert Canonical Invoice Header
    now = datetime.now(UTC)
    new_can_id = uuid.uuid4()
    is_boe = rec.record_category == "BILL_OF_ENTRY"
    can_invoice = CanonicalInvoice(
        id=new_can_id,
        tenant_id=tenant_id,
        source_record_id=record_id,
        doc_type=rec.record_category,
        supplier_gstin=rec.supplier_gstin,
        recipient_gstin=rec.recipient_gstin,
        invoice_number=rec.invoice_number,
        invoice_date=rec.invoice_date,
        financial_year=fin_year,
        foreign_currency_code=rec.foreign_currency_code,
        foreign_currency_amount=rec.foreign_currency_amount,
        exchange_rate=rec.exchange_rate,
        port_code=rec.port_code,
        boe_number=rec.boe_number,
        boe_date=rec.boe_date,
        assessable_value=rec.assessable_value,
        basic_customs_duty=rec.basic_customs_duty or Decimal("0.00"),
        agriculture_infra_cess=rec.agriculture_infra_cess or Decimal("0.00"),
        anti_dumping_duty=rec.anti_dumping_duty or Decimal("0.00"),
        safeguard_duty=rec.safeguard_duty or Decimal("0.00"),
        countervailing_duty=rec.countervailing_duty or Decimal("0.00"),
        social_welfare_surcharge=rec.social_welfare_surcharge or Decimal("0.00"),
        customs_other_charges=rec.customs_other_charges or Decimal("0.00"),
        customs_igst_taxable_base=rec.customs_igst_taxable_base,
        customs_igst=rec.igst or Decimal("0.00") if is_boe else Decimal("0.00"),
        customs_compensation_cess=rec.cess or Decimal("0.00") if is_boe else Decimal("0.00"),
        total_customs_duty_payable=rec.total_customs_duty_payable,
        total_landed_cost=rec.total_landed_cost,
        is_warehoused_goods_sale=rec.is_warehoused_goods_sale or False,
        in_bond_transaction_value=rec.in_bond_transaction_value,
        provisional_assessment_status=rec.provisional_assessment_status or "FINAL",
        place_of_supply=rec.place_of_supply or "99",
        taxability=rec.taxability or "TAXABLE",
        liability_mechanism=rec.liability_mechanism or "FORWARD_CHARGE",
        taxable_value=rec.taxable_value or Decimal("0.00"),
        cgst=rec.cgst or Decimal("0.00"),
        sgst=rec.sgst or Decimal("0.00"),
        utgst=rec.utgst or Decimal("0.00"),
        igst=rec.igst or Decimal("0.00"),
        cess=rec.cess or Decimal("0.00"),
        round_off=rec.round_off or Decimal("0.00"),
        invoice_total=rec.invoice_total or Decimal("0.00"),
        version_number=1,
        status="ACTIVE",
        superseded_by=None,
        promoted_by=promoted_by,
        promoted_at=now,
    )
    session.add(can_invoice)

    # 8. Insert Canonical Invoice Lines
    lines_stmt = (
        select(DocumentRecordLine)
        .where(
            DocumentRecordLine.tenant_id == tenant_id,
            DocumentRecordLine.record_id == record_id,
        )
        .order_by(DocumentRecordLine.line_number)
    )
    lines = (await session.scalars(lines_stmt)).all()

    tax_sums: dict[Decimal, dict[str, Decimal]] = {}
    for line_item in lines:
        c_line = CanonicalInvoiceLine(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            canonical_id=new_can_id,
            line_number=line_item.line_number,
            hsn_sac=line_item.hsn_sac,
            description=line_item.description,
            quantity=line_item.quantity,
            unit_price=line_item.unit_price,
            taxable_value=line_item.taxable_value,
            tax_rate=line_item.tax_rate,
            cgst=line_item.cgst or Decimal("0.00"),
            sgst=line_item.sgst or Decimal("0.00"),
            utgst=line_item.utgst or Decimal("0.00"),
            igst=line_item.igst or Decimal("0.00"),
            cess=line_item.cess or Decimal("0.00"),
            created_at=now,
        )
        session.add(c_line)

        # Aggregate for CanonicalTaxSummary
        rate = line_item.tax_rate
        if rate not in tax_sums:
            tax_sums[rate] = {
                "taxable_value": Decimal("0.00"),
                "cgst": Decimal("0.00"),
                "sgst": Decimal("0.00"),
                "utgst": Decimal("0.00"),
                "igst": Decimal("0.00"),
                "cess": Decimal("0.00"),
            }
        tax_sums[rate]["taxable_value"] += line_item.taxable_value
        tax_sums[rate]["cgst"] += line_item.cgst or Decimal("0.00")
        tax_sums[rate]["sgst"] += line_item.sgst or Decimal("0.00")
        tax_sums[rate]["utgst"] += line_item.utgst or Decimal("0.00")
        tax_sums[rate]["igst"] += line_item.igst or Decimal("0.00")
        tax_sums[rate]["cess"] += line_item.cess or Decimal("0.00")

    # 9. Insert Canonical Tax Summaries aggregated by tax rate
    for rate, sums in tax_sums.items():
        summary = CanonicalTaxSummary(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            canonical_id=new_can_id,
            tax_rate=rate,
            taxable_value=sums["taxable_value"],
            cgst=sums["cgst"],
            sgst=sums["sgst"],
            utgst=sums["utgst"],
            igst=sums["igst"],
            cess=sums["cess"],
        )
        session.add(summary)

    # 10. Append Canonical Event
    event = CanonicalInvoiceEvent(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        canonical_id=new_can_id,
        event_type="PROMOTED",
        performed_by=promoted_by,
        event_payload={
            "source_record_id": str(record_id),
            "promoted_by": promoted_by,
            "doc_type": rec.record_category,
            "financial_year": fin_year,
            "invoice_number": rec.invoice_number,
            "boe_number": rec.boe_number,
            "taxable_value": str(rec.taxable_value),
            "round_off": str(rec.round_off or Decimal("0.00")),
            "invoice_total": str(rec.invoice_total),
        },
        timestamp=now,
    )
    session.add(event)
    await session.flush()

    return CanonicalPromotionResult(
        canonical_id=new_can_id,
        promotion_status="SUCCESS",
        conflict_canonical_id=None,
        message="Record successfully promoted to canonical invoice",
    )


async def supersede_canonical_invoice(
    session: AsyncSession,
    tenant_id: str,
    old_canonical_id: uuid.UUID,
    new_canonical_id: uuid.UUID,
    change_reason: str,
    user_id: str,
) -> CanonicalInvoice:
    """Supersede an ACTIVE canonical invoice with a successor version.

    Enforces:
    - Actor authorization (ACCOUNTANT or TENANT_ADMIN).
    - Monotonic version progression (v2 = v1 + 1).
    - Matching business identity between superseded and successor records.
    - Full ledger snapshot archiving into canonical_invoice_versions.
    """
    mem_stmt = select(TenantMembership).where(
        TenantMembership.tenant_id == tenant_id,
        TenantMembership.user_id == user_id,
        TenantMembership.status == "ACTIVE",
    )
    membership = await session.scalar(mem_stmt)
    if not membership or membership.role not in ("ACCOUNTANT", "TENANT_ADMIN"):
        raise FourEyesViolationError(
            f"User {user_id} is not authorized to supersede canonical records in tenant {tenant_id}"
        )

    if old_canonical_id == new_canonical_id:
        raise CanonicalSupersessionError("Cannot supersede a canonical invoice with itself.")

    old_inv = await session.scalar(
        select(CanonicalInvoice)
        .where(
            CanonicalInvoice.tenant_id == tenant_id,
            CanonicalInvoice.id == old_canonical_id,
        )
        .with_for_update()
    )
    if not old_inv:
        raise ValueError(f"Historical canonical invoice {old_canonical_id} not found.")

    new_inv = await session.scalar(
        select(CanonicalInvoice)
        .where(
            CanonicalInvoice.tenant_id == tenant_id,
            CanonicalInvoice.id == new_canonical_id,
        )
        .with_for_update()
    )
    if not new_inv:
        raise ValueError(f"Successor canonical invoice {new_canonical_id} not found.")

    if old_inv.status != "ACTIVE":
        raise CanonicalSupersessionError(
            f"Historical invoice {old_canonical_id} is in status {old_inv.status} (must be ACTIVE)."
        )
    if new_inv.status != "ACTIVE":
        raise CanonicalSupersessionError(
            f"Successor invoice {new_canonical_id} is in status {new_inv.status} (must be ACTIVE)."
        )
    if old_inv.superseded_by is not None:
        raise CanonicalSupersessionError(
            f"Invoice {old_canonical_id} has already been superseded by {old_inv.superseded_by}."
        )

    # Validate business identity match
    if old_inv.doc_type != new_inv.doc_type:
        raise CanonicalSupersessionError(
            f"Document type mismatch: {old_inv.doc_type} != {new_inv.doc_type}"
        )

    if old_inv.doc_type == "BILL_OF_ENTRY":
        if old_inv.port_code != new_inv.port_code or old_inv.boe_number != new_inv.boe_number:
            raise CanonicalSupersessionError("Customs BoE identity mismatch for supersession.")
    else:
        if (
            old_inv.supplier_gstin != new_inv.supplier_gstin
            or old_inv.invoice_number != new_inv.invoice_number
        ):
            raise CanonicalSupersessionError("Invoice number or GSTIN mismatch for supersession.")

    if new_inv.version_number != old_inv.version_number + 1:
        raise CanonicalSupersessionError(
            f"Non-monotonic version succession: Successor version must be exactly "
            f"{old_inv.version_number + 1} (got {new_inv.version_number})"
        )

    now = datetime.now(UTC)

    # Create immutable snapshot of historical version
    snapshot: dict[str, Any] = {
        "id": str(old_inv.id),
        "source_record_id": str(old_inv.source_record_id),
        "doc_type": old_inv.doc_type,
        "supplier_gstin": old_inv.supplier_gstin,
        "recipient_gstin": old_inv.recipient_gstin,
        "invoice_number": old_inv.invoice_number,
        "invoice_date": old_inv.invoice_date.isoformat() if old_inv.invoice_date else None,
        "financial_year": old_inv.financial_year,
        "taxable_value": str(old_inv.taxable_value),
        "cgst": str(old_inv.cgst),
        "sgst": str(old_inv.sgst),
        "utgst": str(old_inv.utgst),
        "igst": str(old_inv.igst),
        "cess": str(old_inv.cess),
        "invoice_total": str(old_inv.invoice_total),
        "version_number": old_inv.version_number,
        "promoted_by": old_inv.promoted_by,
        "promoted_at": old_inv.promoted_at.isoformat() if old_inv.promoted_at else None,
    }

    version_archive = CanonicalInvoiceVersion(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        canonical_id=old_inv.id,
        version_number=old_inv.version_number,
        ledger_snapshot=snapshot,
        change_reason=change_reason,
        created_by=user_id,
        created_at=now,
    )
    session.add(version_archive)

    # Update historical record to SUPERSEDED
    old_inv.status = "SUPERSEDED"
    old_inv.superseded_by = new_inv.id

    # Append events
    session.add(
        CanonicalInvoiceEvent(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            canonical_id=old_inv.id,
            event_type="SUPERSEDED",
            performed_by=user_id,
            event_payload={"superseded_by": str(new_inv.id), "reason": change_reason},
            timestamp=now,
        )
    )
    session.add(
        CanonicalInvoiceEvent(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            canonical_id=new_inv.id,
            event_type="SUPERSEDED_PREVIOUS",
            performed_by=user_id,
            event_payload={"supersedes": str(old_inv.id), "reason": change_reason},
            timestamp=now,
        )
    )

    await session.flush()
    return old_inv


async def link_credit_debit_note(
    session: AsyncSession,
    tenant_id: str,
    note_canonical_id: uuid.UUID,
    original_invoice_number: str,
    original_supplier_gstin: str,
    reason_code: str,
    user_id: str,
    original_canonical_id: uuid.UUID | None = None,
    original_invoice_date: date | None = None,
) -> CreditDebitNoteLink:
    """Link a Credit or Debit Note to its parent original commercial invoice."""
    note = await session.scalar(
        select(CanonicalInvoice).where(
            CanonicalInvoice.tenant_id == tenant_id,
            CanonicalInvoice.id == note_canonical_id,
        )
    )
    if not note:
        raise ValueError(f"Credit/Debit Note canonical record {note_canonical_id} not found.")

    if note.doc_type not in ("CREDIT_NOTE", "DEBIT_NOTE"):
        raise ValueError(
            f"Record {note_canonical_id} is of type {note.doc_type} "
            "(must be CREDIT_NOTE or DEBIT_NOTE)."
        )

    matched_can_id = original_canonical_id
    match_status = "UNLINKED"

    if matched_can_id is not None:
        orig = await session.scalar(
            select(CanonicalInvoice).where(
                CanonicalInvoice.tenant_id == tenant_id,
                CanonicalInvoice.id == matched_can_id,
            )
        )
        if not orig:
            raise ValueError(f"Original canonical invoice {matched_can_id} not found.")
        match_status = "LINKED_MANUAL"
    else:
        # Search for active canonical original invoice
        orig = await session.scalar(
            select(CanonicalInvoice).where(
                CanonicalInvoice.tenant_id == tenant_id,
                CanonicalInvoice.supplier_gstin == original_supplier_gstin,
                CanonicalInvoice.invoice_number == original_invoice_number,
                CanonicalInvoice.status == "ACTIVE",
            )
        )
        if orig:
            matched_can_id = orig.id
            match_status = "LINKED_AUTOMATIC"

    now = datetime.now(UTC)

    # Check for existing link
    existing_link = await session.scalar(
        select(CreditDebitNoteLink).where(
            CreditDebitNoteLink.note_canonical_id == note_canonical_id,
            CreditDebitNoteLink.original_invoice_number == original_invoice_number,
            CreditDebitNoteLink.original_supplier_gstin == original_supplier_gstin,
        )
    )

    if existing_link:
        existing_link.original_canonical_id = matched_can_id
        orig_date = original_invoice_date or existing_link.original_invoice_date
        existing_link.original_invoice_date = orig_date
        existing_link.reason_code = reason_code
        existing_link.match_status = match_status
        existing_link.matched_by = user_id if matched_can_id else None
        existing_link.matched_at = now if matched_can_id else None
        target_link = existing_link
    else:
        target_link = CreditDebitNoteLink(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            note_canonical_id=note_canonical_id,
            original_canonical_id=matched_can_id,
            original_invoice_number=original_invoice_number,
            original_invoice_date=original_invoice_date,
            original_supplier_gstin=original_supplier_gstin,
            reason_code=reason_code,
            match_status=match_status,
            matched_by=user_id if matched_can_id else None,
            matched_at=now if matched_can_id else None,
        )
        session.add(target_link)

    # Append event
    session.add(
        CanonicalInvoiceEvent(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            canonical_id=note_canonical_id,
            event_type="CDN_LINKED",
            performed_by=user_id,
            event_payload={
                "original_invoice_number": original_invoice_number,
                "original_supplier_gstin": original_supplier_gstin,
                "original_canonical_id": str(matched_can_id) if matched_can_id else None,
                "match_status": match_status,
                "reason_code": reason_code,
            },
            timestamp=now,
        )
    )

    await session.flush()
    return target_link


async def get_canonical_invoice(
    session: AsyncSession,
    tenant_id: str,
    canonical_id: uuid.UUID,
) -> CanonicalInvoice | None:
    """Retrieve an individual CanonicalInvoice by primary key."""
    return await session.scalar(
        select(CanonicalInvoice).where(
            CanonicalInvoice.tenant_id == tenant_id,
            CanonicalInvoice.id == canonical_id,
        )
    )


async def get_canonical_invoice_details(
    session: AsyncSession,
    tenant_id: str,
    canonical_id: uuid.UUID,
) -> dict[str, Any] | None:
    """Retrieve full details of a CanonicalInvoice including lines, tax summaries, and events."""
    invoice = await get_canonical_invoice(session, tenant_id, canonical_id)
    if not invoice:
        return None

    lines = (
        await session.scalars(
            select(CanonicalInvoiceLine)
            .where(
                CanonicalInvoiceLine.tenant_id == tenant_id,
                CanonicalInvoiceLine.canonical_id == canonical_id,
            )
            .order_by(CanonicalInvoiceLine.line_number)
        )
    ).all()

    tax_summaries = (
        await session.scalars(
            select(CanonicalTaxSummary)
            .where(
                CanonicalTaxSummary.tenant_id == tenant_id,
                CanonicalTaxSummary.canonical_id == canonical_id,
            )
            .order_by(CanonicalTaxSummary.tax_rate)
        )
    ).all()

    events = (
        await session.scalars(
            select(CanonicalInvoiceEvent)
            .where(
                CanonicalInvoiceEvent.tenant_id == tenant_id,
                CanonicalInvoiceEvent.canonical_id == canonical_id,
            )
            .order_by(CanonicalInvoiceEvent.timestamp.desc())
        )
    ).all()

    cdn_links = (
        await session.scalars(
            select(CreditDebitNoteLink).where(
                CreditDebitNoteLink.tenant_id == tenant_id,
                CreditDebitNoteLink.note_canonical_id == canonical_id,
            )
        )
    ).all()

    return {
        "invoice": invoice,
        "lines": lines,
        "tax_summaries": tax_summaries,
        "events": events,
        "cdn_links": cdn_links,
    }
