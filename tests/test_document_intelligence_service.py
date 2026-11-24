"""Unit and service tests for Milestone 1.2: Candidate Extraction & Four-Eyes Review Routing."""

import uuid
from datetime import date
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

import fitz
import pytest
from httpx import ASGITransport, AsyncClient

from gst_copilot.api.main import create_app
from gst_copilot.db.auth_models import TenantMembership
from gst_copilot.db.document_models import (
    DocumentFieldCandidate,
    DocumentFieldCorrection,
    DocumentRecord,
    DocumentValidationIssue,
)
from gst_copilot.db.session import get_session
from gst_copilot.invoice.candidates import CandidateExtraction, extract_pdf_candidates
from gst_copilot.service.document_service import derive_financial_year, ingest_document
from gst_copilot.service.review_service import (
    FourEyesViolationError,
    approve_record,
    sign_off_record,
    verify_candidate,
)


def _make_sample_invoice_pdf(is_boe: bool = False) -> bytes:
    """Helper to create a PDF with synthetic statutory invoice text."""
    doc = fitz.open()
    page = doc.new_page(width=612, height=792)

    if is_boe:
        text = (
            "ICEGATE Bill of Entry Document\n"
            "Port Code: INNSA1\n"
            "Bill of Entry No: 7654321\n"
            "Bill of Entry Date: 2024-05-12\n"
            "Assessable Value: 1000000.00\n"
            "Basic Customs Duty: 100000.00\n"
            "Social Welfare Surcharge: 10000.00\n"
            "Total Amount: 110000.00\n"
        )
    else:
        text = (
            "Tax Invoice\n"
            "Supplier GSTIN: 27AAAAA0000A1Z5\n"
            "Recipient GSTIN: 29BBBBB1111B2Z3\n"
            "Invoice No: INV-2024-889\n"
            "Invoice Date: 2024-06-20\n"
            "Taxable Value: 50000.00\n"
            "CGST: 4500.00\n"
            "SGST: 4500.00\n"
            "Grand Total: 59000.00\n"
        )
    page.insert_text((50, 72), text, fontsize=12)
    return doc.tobytes()


# ============================================================================
# 1. Financial Year Derivation Tests (Rule 46(b))
# ============================================================================


def test_derive_financial_year() -> None:
    # After April 1
    assert derive_financial_year(date(2024, 4, 1)) == "2024-25"
    assert derive_financial_year(date(2024, 10, 15)) == "2024-25"
    assert derive_financial_year("2024-05-20") == "2024-25"
    assert derive_financial_year("20-05-2024") == "2024-25"

    # Before April 1
    assert derive_financial_year(date(2024, 3, 31)) == "2023-24"
    assert derive_financial_year(date(2024, 1, 10)) == "2023-24"
    assert derive_financial_year("2024-01-15") == "2023-24"
    assert derive_financial_year("15-02-2024") == "2023-24"


# ============================================================================
# 2. Candidate Extraction Tests
# ============================================================================


def test_extract_pdf_candidates_tax_invoice() -> None:
    pdf_bytes = _make_sample_invoice_pdf(is_boe=False)
    candidates = extract_pdf_candidates(pdf_bytes)
    assert len(candidates) >= 5

    names = {c.field_name: c for c in candidates}
    assert "supplier_gstin" in names
    assert names["supplier_gstin"].normalized_value == "27AAAAA0000A1Z5"
    assert names["supplier_gstin"].confidence >= Decimal("0.9000")
    assert names["supplier_gstin"].bounding_box is not None

    assert "recipient_gstin" in names
    assert names["recipient_gstin"].normalized_value == "29BBBBB1111B2Z3"

    assert "invoice_number" in names
    assert names["invoice_number"].normalized_value == "INV-2024-889"

    assert "taxable_value" in names
    assert names["taxable_value"].normalized_value == "50000.00"

    assert "invoice_total" in names
    assert names["invoice_total"].normalized_value == "59000.00"


def test_extract_pdf_candidates_bill_of_entry() -> None:
    pdf_bytes = _make_sample_invoice_pdf(is_boe=True)
    candidates = extract_pdf_candidates(pdf_bytes)

    names = {c.field_name: c for c in candidates}
    assert "boe_number" in names
    assert names["boe_number"].normalized_value == "7654321"

    assert "port_code" in names
    assert names["port_code"].normalized_value == "INNSA1"

    assert "assessable_value" in names
    assert names["assessable_value"].normalized_value == "1000000.00"

    assert "basic_customs_duty" in names
    assert names["basic_customs_duty"].normalized_value == "100000.00"

    assert "social_welfare_surcharge" in names
    assert names["social_welfare_surcharge"].normalized_value == "10000.00"


# ============================================================================
# 3. Document Ingestion Service Tests
# ============================================================================


@pytest.mark.asyncio
async def test_ingest_document_csv() -> None:
    session = AsyncMock()
    session.add = MagicMock()
    session.flush = AsyncMock()

    csv_data = (
        b"Supplier GSTIN,Invoice Number,Invoice Date,Taxable Value,CGST,SGST,Invoice Total\n"
        b"27AAAAA0000A1Z5,INV-001,2024-05-10,1000.00,90.00,90.00,1180.00\n"
        b"27BBBBB1111B1Z2,INV-002,2024-05-11,2000.00,180.00,180.00,2360.00\n"
    )

    doc, records = await ingest_document(
        session=session,
        tenant_id="tenant-alpha",
        user_id="user-1",
        file_name="register.csv",
        file_bytes=csv_data,
    )

    assert doc.tenant_id == "tenant-alpha"
    assert doc.file_name == "register.csv"
    assert doc.record_count == 2
    assert len(records) == 2

    r0 = records[0]
    assert r0.supplier_gstin == "27AAAAA0000A1Z5"
    assert r0.invoice_number == "INV-001"
    assert r0.financial_year == "2024-25"
    assert r0.processing_status == "VALIDATED"


@pytest.mark.asyncio
async def test_ingest_document_pdf() -> None:
    session = AsyncMock()
    session.add = MagicMock()
    session.flush = AsyncMock()

    pdf_bytes = _make_sample_invoice_pdf(is_boe=False)

    doc, records = await ingest_document(
        session=session,
        tenant_id="tenant-alpha",
        user_id="user-1",
        file_name="invoice.pdf",
        file_bytes=pdf_bytes,
    )

    assert doc.tenant_id == "tenant-alpha"
    assert doc.doc_category == "TAX_INVOICE"
    assert len(records) == 1
    r = records[0]
    assert r.supplier_gstin == "27AAAAA0000A1Z5"
    assert r.invoice_number == "INV-2024-889"


@pytest.mark.asyncio
async def test_low_confidence_routing_to_needs_review() -> None:
    session = AsyncMock()
    session.add = MagicMock()
    session.flush = AsyncMock()

    low_conf_cands = [
        CandidateExtraction(
            field_name="supplier_gstin",
            raw_value="27AAAAA0000A1Z5",
            normalized_value="27AAAAA0000A1Z5",
            confidence=Decimal("0.3500"),
        )
    ]
    with patch(
        "gst_copilot.service.document_service.extract_pdf_candidates",
        return_value=low_conf_cands,
    ):
        pdf_bytes = _make_sample_invoice_pdf(is_boe=False)
        _doc, records = await ingest_document(
            session=session,
            tenant_id="tenant-alpha",
            user_id="user-1",
            file_name="invoice.pdf",
            file_bytes=pdf_bytes,
        )

        assert len(records) == 1
        r = records[0]
        assert r.processing_status == "NEEDS_REVIEW"
        assert r.overall_confidence == Decimal("0.3500")

        added_objs = [call.args[0] for call in session.add.call_args_list]
        issues = [o for o in added_objs if isinstance(o, DocumentValidationIssue)]
        assert len(issues) == 1
        assert issues[0].issue_code == "LOW_CONFIDENCE_EXTRACTION"
        assert issues[0].severity == "HIGH"


# ============================================================================
# 4. Review & Four-Eyes Workflow Tests
# ============================================================================


@pytest.mark.asyncio
async def test_verify_candidate_accept() -> None:
    session = AsyncMock()
    session.flush = AsyncMock()

    rec_id = uuid.uuid4()
    cand_id = uuid.uuid4()

    rec = DocumentRecord(
        id=rec_id,
        tenant_id="tenant-alpha",
        document_id=uuid.uuid4(),
        source_document_version_id=uuid.uuid4(),
        record_category="TAX_INVOICE",
        financial_year="2024-25",
        processing_status="VALIDATED",
    )
    cand = DocumentFieldCandidate(
        id=cand_id,
        tenant_id="tenant-alpha",
        record_id=rec_id,
        document_version_id=rec.source_document_version_id,
        field_name="taxable_value",
        raw_value="1,000.00",
        normalized_value="1000.00",
        confidence=Decimal("0.9000"),
        verification_decision="PENDING",
    )

    async def mock_scalar(stmt):
        s = str(stmt)
        if "document_field_candidates" in s:
            return cand
        elif "document_records" in s:
            return rec
        return None

    session.scalar = AsyncMock(side_effect=mock_scalar)

    result_cand = await verify_candidate(
        session=session,
        tenant_id="tenant-alpha",
        user_id="reviewer-1",
        candidate_id=cand_id,
        decision="ACCEPTED",
    )

    assert result_cand.verification_decision == "ACCEPTED"
    assert result_cand.verification_decided_by == "reviewer-1"
    assert rec.taxable_value == Decimal("1000.00")


@pytest.mark.asyncio
async def test_verify_candidate_reject_with_correction() -> None:
    session = AsyncMock()
    session.add = MagicMock()
    session.flush = AsyncMock()

    rec_id = uuid.uuid4()
    cand_id = uuid.uuid4()

    rec = DocumentRecord(
        id=rec_id,
        tenant_id="tenant-alpha",
        document_id=uuid.uuid4(),
        source_document_version_id=uuid.uuid4(),
        record_category="TAX_INVOICE",
        financial_year="2024-25",
        processing_status="VALIDATED",
    )
    cand = DocumentFieldCandidate(
        id=cand_id,
        tenant_id="tenant-alpha",
        record_id=rec_id,
        document_version_id=rec.source_document_version_id,
        field_name="invoice_number",
        raw_value="INV/100",
        normalized_value="INV/100",
        confidence=Decimal("0.8500"),
        verification_decision="PENDING",
    )

    async def mock_scalar(stmt):
        s = str(stmt)
        if "document_field_candidates" in s:
            return cand
        elif "document_records" in s:
            return rec
        return None

    session.scalar = AsyncMock(side_effect=mock_scalar)

    result_cand = await verify_candidate(
        session=session,
        tenant_id="tenant-alpha",
        user_id="reviewer-1",
        candidate_id=cand_id,
        decision="REJECTED",
        override_value="INV-100-CORRECTED",
        correction_reason="Slash was OCR artifact for hyphen",
    )

    assert cand.verification_decision == "REJECTED"
    assert result_cand.verification_decision == "ACCEPTED"
    assert result_cand.raw_value == "INV-100-CORRECTED"
    assert rec.invoice_number == "INV-100-CORRECTED"

    added_objs = [call.args[0] for call in session.add.call_args_list]
    corrections = [o for o in added_objs if isinstance(o, DocumentFieldCorrection)]
    assert len(corrections) == 1
    assert corrections[0].corrected_value == "INV-100-CORRECTED"
    assert corrections[0].corrected_by == "reviewer-1"


@pytest.mark.asyncio
async def test_verify_candidate_boe_total_procedural_provenance() -> None:
    session = AsyncMock()
    session.flush = AsyncMock()

    rec_id = uuid.uuid4()
    cand_id = uuid.uuid4()

    rec = DocumentRecord(
        id=rec_id,
        tenant_id="tenant-alpha",
        document_id=uuid.uuid4(),
        source_document_version_id=uuid.uuid4(),
        record_category="BILL_OF_ENTRY",
        financial_year="2024-25",
        processing_status="VALIDATED",
    )
    cand = DocumentFieldCandidate(
        id=cand_id,
        tenant_id="tenant-alpha",
        record_id=rec_id,
        document_version_id=rec.source_document_version_id,
        field_name="total_customs_duty_payable",
        raw_value="1,50,000.00",
        normalized_value="150000.00",
        confidence=Decimal("0.9500"),
        page_number=1,
        bounding_box={"x0": 0.5, "y0": 0.8, "x1": 0.9, "y1": 0.85},
        verification_decision="PENDING",
    )

    async def mock_scalar(stmt):
        s = str(stmt)
        if "document_field_candidates" in s:
            return cand
        elif "document_records" in s:
            return rec
        return None

    session.scalar = AsyncMock(side_effect=mock_scalar)

    result_cand = await verify_candidate(
        session=session,
        tenant_id="tenant-alpha",
        user_id="ca-reviewer",
        candidate_id=cand_id,
        decision="ACCEPTED",
    )

    assert result_cand.verification_decision == "ACCEPTED"
    assert rec.boe_total_provenance_verified is True
    assert rec.boe_total_candidate_id == cand_id
    assert rec.boe_total_verified_by == "ca-reviewer"
    assert rec.boe_total_verification_decision == "ACCEPTED"
    assert rec.boe_total_bounding_box == {"x0": 0.5, "y0": 0.8, "x1": 0.9, "y1": 0.85}


@pytest.mark.asyncio
async def test_four_eyes_separation_workflow() -> None:
    session = AsyncMock()
    session.add = MagicMock()
    session.flush = AsyncMock()
    session.execute = AsyncMock()

    rec_id = uuid.uuid4()
    rec = DocumentRecord(
        id=rec_id,
        tenant_id="tenant-alpha",
        document_id=uuid.uuid4(),
        source_document_version_id=uuid.uuid4(),
        record_category="TAX_INVOICE",
        financial_year="2024-25",
        processing_status="VALIDATED",
    )

    membership_reviewer = TenantMembership(
        id=uuid.uuid4(),
        tenant_id="tenant-alpha",
        user_id="user-maker",
        role="ACCOUNTANT",
        status="ACTIVE",
    )
    membership_checker = TenantMembership(
        id=uuid.uuid4(),
        tenant_id="tenant-alpha",
        user_id="user-checker",
        role="TENANT_ADMIN",
        status="ACTIVE",
    )

    async def mock_scalar(stmt):
        s = str(stmt)
        if "tenant_memberships" in s:
            compiled = stmt.compile()
            uid = compiled.params.get("user_id_1") or compiled.params.get("user_id")
            if uid == "user-checker":
                return membership_checker
            return membership_reviewer
        elif "document_records" in s:
            return rec
        return None

    session.scalar = AsyncMock(side_effect=mock_scalar)

    # 1. Sign off by Maker
    rec_signed = await sign_off_record(
        session=session,
        tenant_id="tenant-alpha",
        user_id="user-maker",
        record_id=rec_id,
    )
    assert rec_signed.processing_status == "SIGNED_OFF"
    assert rec_signed.signed_off_by == "user-maker"

    # 2. Reject self-approval (Four-Eyes violation)
    with pytest.raises(FourEyesViolationError) as exc_info:
        await approve_record(
            session=session,
            tenant_id="tenant-alpha",
            user_id="user-maker",
            record_id=rec_id,
        )
    assert "Four-Eyes" in str(exc_info.value)

    # 3. Approve by Checker (different user)
    rec_approved = await approve_record(
        session=session,
        tenant_id="tenant-alpha",
        user_id="user-checker",
        record_id=rec_id,
    )
    assert rec_approved.processing_status == "APPROVED"
    assert rec_approved.approved_by == "user-checker"


# ============================================================================
# 5. API Upload Integration
# ============================================================================


@pytest.mark.asyncio
async def test_api_upload_document() -> None:
    app = create_app()

    mock_session = AsyncMock()
    mock_session.add = MagicMock()
    mock_session.flush = AsyncMock()
    mock_session.commit = AsyncMock()

    app.dependency_overrides[get_session] = lambda: mock_session

    csv_bytes = (
        b"Supplier GSTIN,Invoice Number,Invoice Date,Taxable Value,Total\n"
        b"27AAAAA0000A1Z5,INV-101,2024-05-15,1000,1180\n"
    )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(
            "/api/v1/documents/upload",
            files={"file": ("invoices.csv", csv_bytes, "text/csv")},
            headers={"X-Tenant-ID": "tenant-test", "X-User-ID": "user-1"},
        )

    assert response.status_code == 201
    data = response.json()
    assert data["file_name"] == "invoices.csv"
    assert data["record_count"] == 1
    assert len(data["records"]) == 1
    assert data["records"][0]["supplier_gstin"] == "27AAAAA0000A1Z5"
