"""Unit and service tests for Phase 1B: Canonical Financial Ledger & CDN Linking.

Verifies:
- Financial year derivation under Rule 46(b).
- Actor role verification (ACCOUNTANT or TENANT_ADMIN).
- Four-eyes and approved status prerequisite for canonical promotion.
- Statutory completeness checks for Tax Invoices and Bills of Entry.
- Idempotency replay (ALREADY_PROMOTED) for identical source records.
- Concurrency collision routing to DUPLICATE_REVIEW for duplicate uploads.
- Canonical invoice header, line, and tax summary creation.
- Monotonic supersession and ledger snapshot archiving.
- Automatic and manual Credit/Debit Note (CDN) linking.
"""

import uuid
from datetime import date
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import pytest

from gst_copilot.db.auth_models import TenantMembership
from gst_copilot.db.canonical_models import (
    CanonicalInvoice,
    CanonicalInvoiceEvent,
    CanonicalInvoiceLine,
    CanonicalInvoiceVersion,
    CanonicalTaxSummary,
)
from gst_copilot.db.document_models import (
    DocumentAuditLog,
    DocumentRecord,
    DocumentRecordLine,
    DocumentValidationIssue,
)
from gst_copilot.service.canonical_service import (
    CanonicalPromotionError,
    CanonicalSupersessionError,
    compute_financial_year,
    get_canonical_invoice,
    get_canonical_invoice_details,
    link_credit_debit_note,
    promote_record_to_canonical,
    supersede_canonical_invoice,
)
from gst_copilot.service.review_service import FourEyesViolationError

# ============================================================================
# 1. Financial Year Derivation Tests (Rule 46(b))
# ============================================================================


def test_compute_financial_year() -> None:
    assert compute_financial_year(date(2024, 4, 1)) == "2024-25"
    assert compute_financial_year(date(2024, 12, 31)) == "2024-25"
    assert compute_financial_year(date(2025, 3, 31)) == "2024-25"
    assert compute_financial_year(date(2024, 1, 15)) == "2023-24"
    assert compute_financial_year(date(2023, 11, 5)) == "2023-24"


def _make_session() -> AsyncMock:
    s = AsyncMock()
    s.add = MagicMock()
    s.flush = AsyncMock()
    return s


# ============================================================================
# 2. Canonical Promotion Authorization & Prerequisite Invariants
# ============================================================================


@pytest.mark.asyncio
async def test_promote_unauthorized_actor_rejected() -> None:
    session = _make_session()
    # Mock membership with unauthorized role (e.g., REVIEWER)
    unauth_mem = TenantMembership(
        id=uuid.uuid4(),
        tenant_id="tenant-alpha",
        user_id="user-reviewer",
        role="REVIEWER",
        status="ACTIVE",
    )
    session.scalar.return_value = unauth_mem

    with pytest.raises(FourEyesViolationError, match="not authorized"):
        await promote_record_to_canonical(
            session=session,
            tenant_id="tenant-alpha",
            record_id=uuid.uuid4(),
            promoted_by="user-reviewer",
        )


@pytest.mark.asyncio
async def test_promote_non_approved_status_rejected() -> None:
    session = _make_session()
    auth_mem = TenantMembership(
        id=uuid.uuid4(),
        tenant_id="tenant-alpha",
        user_id="user-accountant",
        role="ACCOUNTANT",
        status="ACTIVE",
    )
    rec = DocumentRecord(
        id=uuid.uuid4(),
        tenant_id="tenant-alpha",
        document_id=uuid.uuid4(),
        source_document_version_id=uuid.uuid4(),
        record_category="TAX_INVOICE",
        financial_year="2024-25",
        invoice_date=date(2024, 6, 1),
        processing_status="SIGNED_OFF",  # Must be APPROVED
    )
    session.scalar.side_effect = [auth_mem, rec]

    with pytest.raises(CanonicalPromotionError, match="must be in APPROVED status"):
        await promote_record_to_canonical(
            session=session,
            tenant_id="tenant-alpha",
            record_id=rec.id,
            promoted_by="user-accountant",
        )


@pytest.mark.asyncio
async def test_promote_incomplete_identity_rejected() -> None:
    session = _make_session()
    auth_mem = TenantMembership(
        id=uuid.uuid4(),
        tenant_id="tenant-alpha",
        user_id="user-admin",
        role="TENANT_ADMIN",
        status="ACTIVE",
    )
    # Missing supplier_gstin and invoice_number
    rec = DocumentRecord(
        id=uuid.uuid4(),
        tenant_id="tenant-alpha",
        document_id=uuid.uuid4(),
        source_document_version_id=uuid.uuid4(),
        record_category="TAX_INVOICE",
        financial_year="2024-25",
        invoice_date=date(2024, 6, 1),
        processing_status="APPROVED",
        taxable_value=Decimal("1000.00"),
        invoice_total=Decimal("1180.00"),
    )
    session.scalar.side_effect = [auth_mem, rec]

    with pytest.raises(CanonicalPromotionError, match="incomplete statutory identity"):
        await promote_record_to_canonical(
            session=session,
            tenant_id="tenant-alpha",
            record_id=rec.id,
            promoted_by="user-admin",
        )


# ============================================================================
# 3. Idempotency & Concurrency Collision Tests
# ============================================================================


@pytest.mark.asyncio
async def test_promote_idempotent_replay() -> None:
    session = _make_session()
    auth_mem = TenantMembership(
        id=uuid.uuid4(),
        tenant_id="tenant-alpha",
        user_id="user-accountant",
        role="ACCOUNTANT",
        status="ACTIVE",
    )
    rec_id = uuid.uuid4()
    rec = DocumentRecord(
        id=rec_id,
        tenant_id="tenant-alpha",
        document_id=uuid.uuid4(),
        source_document_version_id=uuid.uuid4(),
        record_category="TAX_INVOICE",
        financial_year="2024-25",
        supplier_gstin="27AAAAA0000A1Z5",
        invoice_number="INV-001",
        invoice_date=date(2024, 6, 1),
        taxable_value=Decimal("1000.00"),
        invoice_total=Decimal("1180.00"),
        processing_status="APPROVED",
    )
    existing_can = CanonicalInvoice(
        id=uuid.uuid4(),
        tenant_id="tenant-alpha",
        source_record_id=rec_id,
        doc_type="TAX_INVOICE",
        supplier_gstin="27AAAAA0000A1Z5",
        invoice_number="INV-001",
        financial_year="2024-25",
        place_of_supply="27",
        taxability="TAXABLE",
        liability_mechanism="FORWARD_CHARGE",
        taxable_value=Decimal("1000.00"),
        cgst=Decimal("90.00"),
        sgst=Decimal("90.00"),
        utgst=Decimal("0.00"),
        igst=Decimal("0.00"),
        cess=Decimal("0.00"),
        invoice_total=Decimal("1180.00"),
        promoted_by="user-accountant",
    )
    # 1. membership, 2. record, 3. existing_by_source
    session.scalar.side_effect = [auth_mem, rec, existing_can]

    result = await promote_record_to_canonical(
        session=session,
        tenant_id="tenant-alpha",
        record_id=rec_id,
        promoted_by="user-accountant",
    )

    assert result.promotion_status == "ALREADY_PROMOTED"
    assert result.canonical_id == existing_can.id
    assert result.conflict_canonical_id is None


@pytest.mark.asyncio
async def test_promote_duplicate_collision_routes_to_duplicate_review() -> None:
    session = _make_session()
    session.flush = AsyncMock()
    auth_mem = TenantMembership(
        id=uuid.uuid4(),
        tenant_id="tenant-alpha",
        user_id="user-accountant",
        role="ACCOUNTANT",
        status="ACTIVE",
    )
    # Record 2 being promoted
    rec_id = uuid.uuid4()
    rec = DocumentRecord(
        id=rec_id,
        tenant_id="tenant-alpha",
        document_id=uuid.uuid4(),
        source_document_version_id=uuid.uuid4(),
        record_category="TAX_INVOICE",
        financial_year="2024-25",
        supplier_gstin="27AAAAA0000A1Z5",
        invoice_number="INV-001",
        invoice_date=date(2024, 6, 1),
        taxable_value=Decimal("1000.00"),
        invoice_total=Decimal("1180.00"),
        processing_status="APPROVED",
    )
    # An active canonical invoice already exists from Record 1
    record_1_id = uuid.uuid4()
    conflicting_can = CanonicalInvoice(
        id=uuid.uuid4(),
        tenant_id="tenant-alpha",
        source_record_id=record_1_id,
        doc_type="TAX_INVOICE",
        supplier_gstin="27AAAAA0000A1Z5",
        invoice_number="INV-001",
        financial_year="2024-25",
        status="ACTIVE",
        place_of_supply="27",
        taxability="TAXABLE",
        liability_mechanism="FORWARD_CHARGE",
        taxable_value=Decimal("1000.00"),
        cgst=Decimal("90.00"),
        sgst=Decimal("90.00"),
        utgst=Decimal("0.00"),
        igst=Decimal("0.00"),
        cess=Decimal("0.00"),
        invoice_total=Decimal("1180.00"),
        promoted_by="user-accountant",
    )
    # 1. membership, 2. record, 3. existing_by_source (None), 4. conflicting_can
    session.scalar.side_effect = [auth_mem, rec, None, conflicting_can]

    result = await promote_record_to_canonical(
        session=session,
        tenant_id="tenant-alpha",
        record_id=rec_id,
        promoted_by="user-accountant",
    )

    assert result.promotion_status == "DUPLICATE_REVIEW_ROUTED"
    assert result.canonical_id is None
    assert result.conflict_canonical_id == conflicting_can.id
    assert rec.processing_status == "DUPLICATE_REVIEW"
    assert "Duplicate canonical conflict" in rec.duplicate_review_notes

    # Verify audit log and validation issue were added
    added = [call.args[0] for call in session.add.call_args_list]
    issues = [o for o in added if isinstance(o, DocumentValidationIssue)]
    assert len(issues) == 1
    assert issues[0].issue_code == "DUPLICATE_CANONICAL_CONFLICT"

    audits = [o for o in added if isinstance(o, DocumentAuditLog)]
    assert len(audits) == 1
    assert audits[0].action == "STATUS_CHANGE"
    assert audits[0].details["new_state"]["processing_status"] == "DUPLICATE_REVIEW"


# ============================================================================
# 4. Clean Canonical Promotion Tests (Tax Invoice & Bill of Entry)
# ============================================================================


@pytest.mark.asyncio
async def test_promote_tax_invoice_success() -> None:
    session = _make_session()
    session.flush = AsyncMock()
    auth_mem = TenantMembership(
        id=uuid.uuid4(),
        tenant_id="tenant-alpha",
        user_id="user-accountant",
        role="ACCOUNTANT",
        status="ACTIVE",
    )
    rec_id = uuid.uuid4()
    rec = DocumentRecord(
        id=rec_id,
        tenant_id="tenant-alpha",
        document_id=uuid.uuid4(),
        source_document_version_id=uuid.uuid4(),
        record_category="TAX_INVOICE",
        financial_year="2024-25",
        supplier_gstin="27AAAAA0000A1Z5",
        recipient_gstin="29BBBBB1111B2Z3",
        invoice_number="INV-999",
        invoice_date=date(2024, 7, 10),
        place_of_supply="29",
        taxability="TAXABLE",
        liability_mechanism="FORWARD_CHARGE",
        taxable_value=Decimal("10000.00"),
        cgst=Decimal("0.00"),
        sgst=Decimal("0.00"),
        utgst=Decimal("0.00"),
        igst=Decimal("1800.00"),
        cess=Decimal("0.00"),
        round_off=Decimal("0.00"),
        invoice_total=Decimal("11800.00"),
        processing_status="APPROVED",
    )
    # Lines
    line1 = DocumentRecordLine(
        id=uuid.uuid4(),
        tenant_id="tenant-alpha",
        record_id=rec_id,
        line_number=1,
        hsn_sac="998311",
        description="IT Consulting",
        quantity=Decimal("10.0000"),
        unit_price=Decimal("1000.0000"),
        taxable_value=Decimal("10000.00"),
        tax_rate=Decimal("18.00"),
        igst=Decimal("1800.00"),
    )
    # 1. membership, 2. record, 3. existing_by_source (None), 4. conflict (None)
    session.scalar.side_effect = [auth_mem, rec, None, None]
    mock_scalars = MagicMock()
    mock_scalars.all.return_value = [line1]
    session.scalars.return_value = mock_scalars

    result = await promote_record_to_canonical(
        session=session,
        tenant_id="tenant-alpha",
        record_id=rec_id,
        promoted_by="user-accountant",
    )

    assert result.promotion_status == "SUCCESS"
    assert result.canonical_id is not None

    added = [call.args[0] for call in session.add.call_args_list]
    can_invoices = [o for o in added if isinstance(o, CanonicalInvoice)]
    assert len(can_invoices) == 1
    ci = can_invoices[0]
    assert ci.supplier_gstin == "27AAAAA0000A1Z5"
    assert ci.invoice_number == "INV-999"
    assert ci.financial_year == "2024-25"
    assert ci.taxable_value == Decimal("10000.00")
    assert ci.igst == Decimal("1800.00")
    assert ci.status == "ACTIVE"
    assert ci.version_number == 1

    can_lines = [o for o in added if isinstance(o, CanonicalInvoiceLine)]
    assert len(can_lines) == 1
    assert can_lines[0].line_number == 1
    assert can_lines[0].tax_rate == Decimal("18.00")
    assert can_lines[0].igst == Decimal("1800.00")

    tax_sums = [o for o in added if isinstance(o, CanonicalTaxSummary)]
    assert len(tax_sums) == 1
    assert tax_sums[0].tax_rate == Decimal("18.00")
    assert tax_sums[0].taxable_value == Decimal("10000.00")
    assert tax_sums[0].igst == Decimal("1800.00")

    events = [o for o in added if isinstance(o, CanonicalInvoiceEvent)]
    assert len(events) == 1
    assert events[0].event_type == "PROMOTED"


@pytest.mark.asyncio
async def test_promote_bill_of_entry_success() -> None:
    session = _make_session()
    session.flush = AsyncMock()
    auth_mem = TenantMembership(
        id=uuid.uuid4(),
        tenant_id="tenant-alpha",
        user_id="user-accountant",
        role="ACCOUNTANT",
        status="ACTIVE",
    )
    rec_id = uuid.uuid4()
    rec = DocumentRecord(
        id=rec_id,
        tenant_id="tenant-alpha",
        document_id=uuid.uuid4(),
        source_document_version_id=uuid.uuid4(),
        record_category="BILL_OF_ENTRY",
        financial_year="2024-25",
        port_code="INNSA1",
        boe_number="8881234",
        boe_date=date(2024, 8, 15),
        assessable_value=Decimal("500000.00"),
        basic_customs_duty=Decimal("50000.00"),
        social_welfare_surcharge=Decimal("5000.00"),
        customs_igst_taxable_base=Decimal("555000.00"),
        taxable_value=Decimal("555000.00"),
        igst=Decimal("99900.00"),
        total_customs_duty_payable=Decimal("154900.00"),
        invoice_total=Decimal("654900.00"),
        processing_status="APPROVED",
    )
    session.scalar.side_effect = [auth_mem, rec, None, None]
    mock_scalars = MagicMock()
    mock_scalars.all.return_value = []
    session.scalars.return_value = mock_scalars

    result = await promote_record_to_canonical(
        session=session,
        tenant_id="tenant-alpha",
        record_id=rec_id,
        promoted_by="user-accountant",
    )

    assert result.promotion_status == "SUCCESS"
    assert result.canonical_id is not None

    added = [call.args[0] for call in session.add.call_args_list]
    can_invoices = [o for o in added if isinstance(o, CanonicalInvoice)]
    assert len(can_invoices) == 1
    ci = can_invoices[0]
    assert ci.doc_type == "BILL_OF_ENTRY"
    assert ci.port_code == "INNSA1"
    assert ci.boe_number == "8881234"
    assert ci.assessable_value == Decimal("500000.00")
    assert ci.basic_customs_duty == Decimal("50000.00")
    assert ci.customs_igst == Decimal("99900.00")
    assert ci.total_customs_duty_payable == Decimal("154900.00")


# ============================================================================
# 5. Monotonic Supersession Tests
# ============================================================================


@pytest.mark.asyncio
async def test_supersede_canonical_invoice_success() -> None:
    session = _make_session()
    session.flush = AsyncMock()
    auth_mem = TenantMembership(
        id=uuid.uuid4(),
        tenant_id="tenant-alpha",
        user_id="user-accountant",
        role="ACCOUNTANT",
        status="ACTIVE",
    )
    old_id = uuid.uuid4()
    new_id = uuid.uuid4()

    old_inv = CanonicalInvoice(
        id=old_id,
        tenant_id="tenant-alpha",
        source_record_id=uuid.uuid4(),
        doc_type="TAX_INVOICE",
        supplier_gstin="27AAAAA0000A1Z5",
        invoice_number="INV-REV-01",
        invoice_date=date(2024, 5, 1),
        financial_year="2024-25",
        place_of_supply="27",
        taxability="TAXABLE",
        liability_mechanism="FORWARD_CHARGE",
        taxable_value=Decimal("1000.00"),
        cgst=Decimal("90.00"),
        sgst=Decimal("90.00"),
        utgst=Decimal("0.00"),
        igst=Decimal("0.00"),
        cess=Decimal("0.00"),
        round_off=Decimal("0.00"),
        invoice_total=Decimal("1180.00"),
        version_number=1,
        status="ACTIVE",
        superseded_by=None,
        promoted_by="user-accountant",
    )
    new_inv = CanonicalInvoice(
        id=new_id,
        tenant_id="tenant-alpha",
        source_record_id=uuid.uuid4(),
        doc_type="TAX_INVOICE",
        supplier_gstin="27AAAAA0000A1Z5",
        invoice_number="INV-REV-01",
        invoice_date=date(2024, 5, 1),
        financial_year="2024-25",
        place_of_supply="27",
        taxability="TAXABLE",
        liability_mechanism="FORWARD_CHARGE",
        taxable_value=Decimal("1200.00"),
        cgst=Decimal("108.00"),
        sgst=Decimal("108.00"),
        utgst=Decimal("0.00"),
        igst=Decimal("0.00"),
        cess=Decimal("0.00"),
        round_off=Decimal("0.00"),
        invoice_total=Decimal("1416.00"),
        version_number=2,  # Exactly version 1 + 1
        status="ACTIVE",
        superseded_by=None,
        promoted_by="user-accountant",
    )
    session.scalar.side_effect = [auth_mem, old_inv, new_inv]

    res = await supersede_canonical_invoice(
        session=session,
        tenant_id="tenant-alpha",
        old_canonical_id=old_id,
        new_canonical_id=new_id,
        change_reason="Supplier amended taxable value",
        user_id="user-accountant",
    )

    assert res.status == "SUPERSEDED"
    assert res.superseded_by == new_id

    added = [call.args[0] for call in session.add.call_args_list]
    versions = [o for o in added if isinstance(o, CanonicalInvoiceVersion)]
    assert len(versions) == 1
    assert versions[0].version_number == 1
    assert versions[0].change_reason == "Supplier amended taxable value"
    assert versions[0].ledger_snapshot["taxable_value"] == "1000.00"

    events = [o for o in added if isinstance(o, CanonicalInvoiceEvent)]
    assert len(events) == 2


@pytest.mark.asyncio
async def test_supersede_non_monotonic_version_rejected() -> None:
    session = _make_session()
    auth_mem = TenantMembership(
        id=uuid.uuid4(),
        tenant_id="tenant-alpha",
        user_id="user-accountant",
        role="ACCOUNTANT",
        status="ACTIVE",
    )
    old_inv = CanonicalInvoice(
        id=uuid.uuid4(),
        tenant_id="tenant-alpha",
        source_record_id=uuid.uuid4(),
        doc_type="TAX_INVOICE",
        supplier_gstin="27AAAAA0000A1Z5",
        invoice_number="INV-001",
        financial_year="2024-25",
        place_of_supply="27",
        taxability="TAXABLE",
        liability_mechanism="FORWARD_CHARGE",
        taxable_value=Decimal("1000.00"),
        cgst=Decimal("90.00"),
        sgst=Decimal("90.00"),
        utgst=Decimal("0.00"),
        igst=Decimal("0.00"),
        cess=Decimal("0.00"),
        invoice_total=Decimal("1180.00"),
        version_number=1,
        status="ACTIVE",
        promoted_by="user-accountant",
    )
    new_inv = CanonicalInvoice(
        id=uuid.uuid4(),
        tenant_id="tenant-alpha",
        source_record_id=uuid.uuid4(),
        doc_type="TAX_INVOICE",
        supplier_gstin="27AAAAA0000A1Z5",
        invoice_number="INV-001",
        financial_year="2024-25",
        place_of_supply="27",
        taxability="TAXABLE",
        liability_mechanism="FORWARD_CHARGE",
        taxable_value=Decimal("1200.00"),
        cgst=Decimal("108.00"),
        sgst=Decimal("108.00"),
        utgst=Decimal("0.00"),
        igst=Decimal("0.00"),
        cess=Decimal("0.00"),
        invoice_total=Decimal("1416.00"),
        version_number=3,  # Invalid: jumps from 1 to 3
        status="ACTIVE",
        promoted_by="user-accountant",
    )
    session.scalar.side_effect = [auth_mem, old_inv, new_inv]

    with pytest.raises(CanonicalSupersessionError, match="Non-monotonic version succession"):
        await supersede_canonical_invoice(
            session=session,
            tenant_id="tenant-alpha",
            old_canonical_id=old_inv.id,
            new_canonical_id=new_inv.id,
            change_reason="Invalid version jump",
            user_id="user-accountant",
        )


# ============================================================================
# 6. Credit/Debit Note (CDN) Linking Tests
# ============================================================================


@pytest.mark.asyncio
async def test_link_cdn_automatic_match() -> None:
    session = _make_session()
    session.flush = AsyncMock()

    note_can_id = uuid.uuid4()
    note_inv = CanonicalInvoice(
        id=note_can_id,
        tenant_id="tenant-alpha",
        source_record_id=uuid.uuid4(),
        doc_type="CREDIT_NOTE",
        supplier_gstin="27AAAAA0000A1Z5",
        invoice_number="CN-2024-001",
        financial_year="2024-25",
        place_of_supply="27",
        taxability="TAXABLE",
        liability_mechanism="FORWARD_CHARGE",
        taxable_value=Decimal("200.00"),
        cgst=Decimal("18.00"),
        sgst=Decimal("18.00"),
        utgst=Decimal("0.00"),
        igst=Decimal("0.00"),
        cess=Decimal("0.00"),
        invoice_total=Decimal("236.00"),
        promoted_by="user-accountant",
    )
    orig_can_id = uuid.uuid4()
    orig_inv = CanonicalInvoice(
        id=orig_can_id,
        tenant_id="tenant-alpha",
        source_record_id=uuid.uuid4(),
        doc_type="TAX_INVOICE",
        supplier_gstin="27AAAAA0000A1Z5",
        invoice_number="INV-2024-100",
        financial_year="2024-25",
        status="ACTIVE",
        place_of_supply="27",
        taxability="TAXABLE",
        liability_mechanism="FORWARD_CHARGE",
        taxable_value=Decimal("1000.00"),
        cgst=Decimal("90.00"),
        sgst=Decimal("90.00"),
        utgst=Decimal("0.00"),
        igst=Decimal("0.00"),
        cess=Decimal("0.00"),
        invoice_total=Decimal("1180.00"),
        promoted_by="user-accountant",
    )
    # 1. note_inv, 2. orig_inv (search), 3. existing_link (None)
    session.scalar.side_effect = [note_inv, orig_inv, None]

    link = await link_credit_debit_note(
        session=session,
        tenant_id="tenant-alpha",
        note_canonical_id=note_can_id,
        original_invoice_number="INV-2024-100",
        original_supplier_gstin="27AAAAA0000A1Z5",
        reason_code="01_SALES_RETURN",
        user_id="user-accountant",
    )

    assert link.match_status == "LINKED_AUTOMATIC"
    assert link.original_canonical_id == orig_can_id
    assert link.reason_code == "01_SALES_RETURN"


@pytest.mark.asyncio
async def test_link_cdn_unlinked_when_parent_not_found() -> None:
    session = _make_session()
    session.flush = AsyncMock()

    note_can_id = uuid.uuid4()
    note_inv = CanonicalInvoice(
        id=note_can_id,
        tenant_id="tenant-alpha",
        source_record_id=uuid.uuid4(),
        doc_type="DEBIT_NOTE",
        supplier_gstin="27AAAAA0000A1Z5",
        invoice_number="DN-2024-001",
        financial_year="2024-25",
        place_of_supply="27",
        taxability="TAXABLE",
        liability_mechanism="FORWARD_CHARGE",
        taxable_value=Decimal("100.00"),
        cgst=Decimal("9.00"),
        sgst=Decimal("9.00"),
        utgst=Decimal("0.00"),
        igst=Decimal("0.00"),
        cess=Decimal("0.00"),
        invoice_total=Decimal("118.00"),
        promoted_by="user-accountant",
    )
    # 1. note_inv, 2. orig_inv (not found), 3. existing_link (None)
    session.scalar.side_effect = [note_inv, None, None]

    link = await link_credit_debit_note(
        session=session,
        tenant_id="tenant-alpha",
        note_canonical_id=note_can_id,
        original_invoice_number="INV-UNKNOWN",
        original_supplier_gstin="27AAAAA0000A1Z5",
        reason_code="02_POST_SALE_DISCOUNT",
        user_id="user-accountant",
    )

    assert link.match_status == "UNLINKED"
    assert link.original_canonical_id is None


# ============================================================================
# 7. Query Helpers Tests
# ============================================================================


@pytest.mark.asyncio
async def test_get_canonical_invoice() -> None:
    session = _make_session()
    can_id = uuid.uuid4()
    inv = CanonicalInvoice(
        id=can_id,
        tenant_id="tenant-alpha",
        source_record_id=uuid.uuid4(),
        doc_type="TAX_INVOICE",
        supplier_gstin="27AAAAA0000A1Z5",
        invoice_number="INV-001",
        financial_year="2024-25",
        place_of_supply="27",
        taxability="TAXABLE",
        liability_mechanism="FORWARD_CHARGE",
        taxable_value=Decimal("1000.00"),
        cgst=Decimal("90.00"),
        sgst=Decimal("90.00"),
        utgst=Decimal("0.00"),
        igst=Decimal("0.00"),
        cess=Decimal("0.00"),
        invoice_total=Decimal("1180.00"),
        promoted_by="user-accountant",
    )
    session.scalar.return_value = inv

    res = await get_canonical_invoice(session, "tenant-alpha", can_id)
    assert res is not None
    assert res.id == can_id
    assert res.invoice_number == "INV-001"


@pytest.mark.asyncio
async def test_get_canonical_invoice_details() -> None:
    session = _make_session()
    can_id = uuid.uuid4()
    inv = CanonicalInvoice(
        id=can_id,
        tenant_id="tenant-alpha",
        source_record_id=uuid.uuid4(),
        doc_type="TAX_INVOICE",
        supplier_gstin="27AAAAA0000A1Z5",
        invoice_number="INV-001",
        financial_year="2024-25",
        place_of_supply="27",
        taxability="TAXABLE",
        liability_mechanism="FORWARD_CHARGE",
        taxable_value=Decimal("1000.00"),
        cgst=Decimal("90.00"),
        sgst=Decimal("90.00"),
        utgst=Decimal("0.00"),
        igst=Decimal("0.00"),
        cess=Decimal("0.00"),
        invoice_total=Decimal("1180.00"),
        promoted_by="user-accountant",
    )
    session.scalar.return_value = inv

    mock_scalars = MagicMock()
    mock_scalars.all.return_value = []
    session.scalars.return_value = mock_scalars

    res = await get_canonical_invoice_details(session, "tenant-alpha", can_id)
    assert res is not None
    assert res["invoice"].id == can_id
    assert res["lines"] == []
    assert res["tax_summaries"] == []
    assert res["events"] == []
    assert res["cdn_links"] == []
