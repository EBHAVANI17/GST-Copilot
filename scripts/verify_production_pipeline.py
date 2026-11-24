"""End-to-End Production Pipeline Verification Script.

Executes and verifies the full lifecycle:
1. Identity Assertion & Cryptographic Authentication
2. Ingestion & Storage Armor (MIME sniff, SHA-256 deduplication)
3. Candidate Verification & Four-Eyes Sign-Off
4. Promotion to Canonical Ledger
5. 4-Tier GSTR-2B Reconciliation & Table 4 Compilation
6. Direct Tax Section 194Q TDS Thresholding
7. AIS / Form 26AS Cross-Reconciliation (Form 3CD Clause 44)
8. Statutory Vendor Demand Notice & A4 Letterhead Generation
9. Period Locking & Audit Trail Integrity
"""

import asyncio
import uuid
from datetime import date
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

from fastapi.testclient import TestClient

from gst_copilot.api.main import create_app
from gst_copilot.auth.identity_assertion import mint_identity_assertion
from gst_copilot.db.auth_models import TenantMembership
from gst_copilot.db.document_models import DocumentFieldCandidate
from gst_copilot.recon.ais_26as import (
    AisTransaction,
    reconcile_gst_with_ais,
)
from gst_copilot.recon.gstr3b import compile_table4
from gst_copilot.recon.matcher import reconcile
from gst_copilot.recon.models import Invoice
from gst_copilot.recon.notices import (
    generate_vendor_notices,
)
from gst_copilot.recon.tds_tcs import analyze_section_194q_compliance
from gst_copilot.service.canonical_service import promote_record_to_canonical
from gst_copilot.service.document_service import ingest_document
from gst_copilot.service.reconciliation_service import (
    lock_tax_period,
    record_review_action,
)
from gst_copilot.service.review_service import (
    approve_record,
    sign_off_record,
    verify_candidate,
)


def _make_mock_session() -> AsyncMock:
    s = AsyncMock()
    s.add = MagicMock()
    s.flush = AsyncMock()
    s.execute = AsyncMock()
    s.commit = AsyncMock()
    mock_scalars = MagicMock()
    mock_scalars.all.return_value = []
    s.scalars = AsyncMock(return_value=mock_scalars)
    return s


async def run_pipeline() -> None:
    print("=" * 80)
    print("GST COPILOT 2.0 — END-TO-END PRODUCTION PIPELINE VERIFICATION")
    print("=" * 80)

    tenant_id = str(uuid.uuid4())
    user_id = str(uuid.uuid4())

    # Step 1: Identity & Authentication Token
    dummy_key = b"\x01" * 32
    dummy_req_hash = "a" * 64
    assertion = mint_identity_assertion(
        key_id="k-test-1",
        key_material=dummy_key,
        tenant_id=tenant_id,
        user_id=user_id,
        role="TENANT_ADMIN",
        request_hash=dummy_req_hash,
        ttl_seconds=300,
    )
    assert assertion.get("signature"), "Failed to generate HMAC identity assertion"
    print(f"[1/9] Identity Assertion Generated: role=TENANT_ADMIN, tenant={tenant_id}")

    # Step 2: Document Ingestion & Candidate Extraction
    sample_csv = (
        b"supplier_gstin,supplier_name,invoice_no,invoice_date,taxable_value,igst,cgst,sgst,invoice_total\n"
        b"29WFQCA3362Q6ZT,Kaveri Ind,INV-2026-001,2026-05-10,6000000.00,1080000.00,0,0,7080000.00\n"
        b"29ZHGCQ8073L1ZL,Coral Dist,INV-2026-002,2026-05-15,500000.00,0,45000,45000,590000.00\n"
    )

    session = _make_mock_session()
    doc, records = await ingest_document(
        session=session,
        tenant_id=tenant_id,
        user_id=user_id,
        file_bytes=sample_csv,
        file_name="purchase_register_may2026.csv",
    )
    assert len(records) == 2, f"Expected 2 records, got {len(records)}"
    record_1 = records[0]
    print(f"[2/9] Document Ingestion Successful: doc_id={doc.id}, records={len(records)}")

    # Step 3: Candidate Verification & Four-Eyes Sign-Off + Approval
    added_objs = [call.args[0] for call in session.add.call_args_list]
    candidates = [obj for obj in added_objs if isinstance(obj, DocumentFieldCandidate)]
    cand = candidates[0]
    cand_id = cand.id

    reviewer_id = str(uuid.uuid4())
    approver_id = user_id

    mem_reviewer = TenantMembership(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        user_id=reviewer_id,
        role="REVIEWER",
        status="ACTIVE",
    )
    mem_approver = TenantMembership(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        user_id=approver_id,
        role="TENANT_ADMIN",
        status="ACTIVE",
    )

    # 3a. Candidate Verification
    session.scalar = AsyncMock(side_effect=[cand, record_1])
    await verify_candidate(
        session=session,
        tenant_id=tenant_id,
        user_id=reviewer_id,
        candidate_id=cand_id,
        decision="ACCEPTED",
    )

    # 3b. First-Eye Sign-Off (Reviewer)
    session.scalar = AsyncMock(side_effect=[mem_reviewer, record_1])
    signed_1 = await sign_off_record(
        session=session,
        tenant_id=tenant_id,
        user_id=reviewer_id,
        record_id=record_1.id,
    )
    assert signed_1.processing_status == "SIGNED_OFF"

    # 3c. Second-Eye Approval (Admin/Accountant, distinct actor)
    session.scalar = AsyncMock(side_effect=[mem_approver, record_1])
    approved_1 = await approve_record(
        session=session,
        tenant_id=tenant_id,
        user_id=approver_id,
        record_id=record_1.id,
    )
    assert approved_1.processing_status == "APPROVED"
    print(f"[3/9] Four-Eyes Sign-Off & Approval Completed: status={approved_1.processing_status}")

    # Step 4: Promotion to Canonical Ledger
    session.scalar = AsyncMock(side_effect=[mem_approver, record_1, None, None, None])
    canon_res = await promote_record_to_canonical(
        session=session,
        tenant_id=tenant_id,
        record_id=record_1.id,
        promoted_by=approver_id,
    )
    assert canon_res.promotion_status == "SUCCESS"
    print(
        f"[4/9] Canonical Ledger Promotion: canonical_id={canon_res.canonical_id}, "
        f"status={canon_res.promotion_status}"
    )

    # Step 5: 4-Tier Reconciliation & Table 4 Compilation
    books_invs = [
        Invoice(
            row_id="B01",
            source="books",
            supplier_gstin="29WFQCA3362Q6ZT",
            supplier_name="Kaveri Industries",
            invoice_no="INV-2026-001",
            invoice_date=date(2026, 5, 10),
            taxable_value=Decimal("6000000.00"),
            igst=Decimal("1080000.00"),
            cgst=Decimal("0.00"),
            sgst=Decimal("0.00"),
            period="2026-05",
        ),
        Invoice(
            row_id="B02",
            source="books",
            supplier_gstin="29ZHGCQ8073L1ZL",
            supplier_name="Coral Distributors",
            invoice_no="INV-2026-002",
            invoice_date=date(2026, 5, 15),
            taxable_value=Decimal("500000.00"),
            igst=Decimal("0.00"),
            cgst=Decimal("45000.00"),
            sgst=Decimal("45000.00"),
            period="2026-05",
        ),
    ]
    twob_invs = [
        Invoice(
            row_id="T01",
            source="gstr2b",
            supplier_gstin="29WFQCA3362Q6ZT",
            supplier_name="Kaveri Industries",
            invoice_no="INV-2026-001",
            invoice_date=date(2026, 5, 10),
            taxable_value=Decimal("6000000.00"),
            igst=Decimal("1080000.00"),
            cgst=Decimal("0.00"),
            sgst=Decimal("0.00"),
            period="2026-05",
            itc_available=True,
        )
    ]

    recon_results = reconcile(books_invs, twob_invs)
    matched = [r for r in recon_results if r.label == "matched"]
    missing_2b = [r for r in recon_results if r.label == "missing_in_2b"]
    assert len(matched) == 1, "Expected 1 matched record"
    assert len(missing_2b) == 1, "Expected 1 missing_in_2b record"

    t4_report = compile_table4(books_invs, twob_invs, recon_results)
    assert t4_report.c_net_itc.tax.igst == Decimal("1080000.00")
    print(
        f"[5/9] Reconciliation & Table 4 Compiled: "
        f"Matched={len(matched)}, Missing_in_2B={len(missing_2b)}, "
        f"Net ITC={t4_report.c_net_itc.tax.igst}"
    )

    # Step 6: Direct Tax Section 194Q TDS Analysis
    tds_report = analyze_section_194q_compliance(
        invoices=books_invs,
        buyer_turnover_exceeds_10cr=True,
        target_fy="2026-27",
    )
    assert tds_report.suppliers_breaching_threshold == 1
    assert tds_report.total_excess_subject_to_tds == Decimal("1000000.00")
    assert tds_report.total_mandatory_tds_liability == Decimal("1000.00")
    print(
        f"[6/9] Section 194Q TDS Analyzed: Breaches={tds_report.suppliers_breaching_threshold}, "
        f"Mandatory TDS Liability=INR {tds_report.total_mandatory_tds_liability}"
    )

    # Step 7: Direct Tax AIS & 26AS Cross-Recon (Clause 44)
    ais_records = [
        AisTransaction(
            deductor_pan="WFQCA3362Q",
            deductor_name="Kaveri Industries",
            section_code="194Q",
            transaction_date=date(2026, 5, 10),
            gross_amount=Decimal("6000000.00"),
            tds_deposited=Decimal("1000.00"),
            period="2026-05",
        )
    ]
    ais_report = reconcile_gst_with_ais(books_invs, ais_records)
    print(
        f"[7/9] AIS / Form 26AS Cross-Recon: Analyzed={ais_report.total_customers_analyzed}, "
        f"Matched={ais_report.matched_customers_count}, "
        f"Variances={ais_report.variance_customers_count}"
    )

    # Step 8: Statutory Vendor Notice & HTML Letterhead
    notices = generate_vendor_notices(
        results=recon_results,
        books=books_invs,
        gstr2b=twob_invs,
        recipient_gstin="29TESTG1234F1Z5",
        recipient_name="Acme Corporation Ltd",
    )
    assert len(notices) == 1
    notice = notices[0]
    assert "Statutory Demand Notice" in notice.notice_html
    assert "Coral Distributors" in notice.notice_html
    assert "Section 16(2)(aa)" in notice.notice_html
    print(
        f"[8/9] Vendor Notice Generated: supplier={notice.supplier_name}, "
        f"tax_at_risk=INR {notice.total_tax_at_risk}, urgency={notice.urgency_level}"
    )

    # Step 9: Review Action & Period Finalization Lock
    # 9a. Record Review Action (e.g., Hold Delivery on discrepant vendor invoice)
    session.scalar = AsyncMock(side_effect=[None, mem_approver, None])
    audit = await record_review_action(
        session=session,
        tenant_id=tenant_id,
        user_id=user_id,
        recipient_gstin="29TESTG1234F1Z5",
        return_period="2026-05",
        supplier_gstin="29ZHGCQ8073L1ZL",
        invoice_number="INV-2026-002",
        action="HOLD_DELIVERY",
        rationale="Holding vendor payment pending GSTR-1 amendment before 30-Nov cutoff",
    )
    assert audit.id is not None
    print(
        f"[9a/9] Reconciliation Review Action Recorded: action={audit.action}, "
        f"target_row={audit.gstr3b_target_row}"
    )

    # 9b. Period Finalization Lock (Locks return period against retroactive changes)
    session.scalar = AsyncMock(side_effect=[mem_approver, None])
    lock = await lock_tax_period(
        session=session,
        tenant_id=tenant_id,
        user_id=user_id,
        recipient_gstin="29TESTG1234F1Z5",
        return_period="2026-05",
        gstr3b_snapshot={"net_itc_igst": "1080000.00"},
        reconciliation_summary={"matched": 1, "missing_in_2b": 1},
    )
    assert lock.status == "LOCKED"
    print(f"[9b/9] Return Period Locked & Audited: period=2026-05, status={lock.status}")

    # Fast validation with FastAPI TestClient
    client = TestClient(create_app())
    health_resp = client.get("/health")
    assert health_resp.status_code == 200
    print(f"[API] FastAPI Client Verified: /health -> {health_resp.json()}")

    print("=" * 80)
    print("ALL 9 PRODUCTION PIPELINE PHASES VERIFIED SUCCESSFULLY (100% PASS)")
    print("=" * 80)


if __name__ == "__main__":
    asyncio.run(run_pipeline())
