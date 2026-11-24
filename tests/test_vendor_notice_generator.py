"""Tests for Automated Vendor Discrepancy Notice Generator."""

from datetime import date
from decimal import Decimal

from gst_copilot.recon.matcher import Result
from gst_copilot.recon.models import Invoice
from gst_copilot.recon.notices import (
    generate_vendor_notices,
    section_16_4_cutoff_for_date,
)


def test_section_16_4_cutoff_calculation() -> None:
    # FY 2026-27 invoice (e.g. May 2026) -> Cutoff is 30th November 2027
    cutoff = section_16_4_cutoff_for_date(date(2026, 5, 15))
    assert cutoff == date(2027, 11, 30)

    # FY 2025-26 invoice (e.g. Feb 2026) -> Cutoff is 30th November 2026
    cutoff_prev = section_16_4_cutoff_for_date(date(2026, 2, 10))
    assert cutoff_prev == date(2026, 11, 30)


def test_vendor_notices_generation_for_discrepancies() -> None:
    # 1. Matched result (should NOT generate notice)
    matched_inv_b = Invoice(
        row_id="R0001",
        source="books",
        supplier_gstin="29WFQCA3362Q6ZT",
        supplier_name="Kaveri Industries",
        invoice_no="INV-OK-01",
        invoice_date=date(2026, 4, 15),
        taxable_value=Decimal("100000.00"),
        igst=Decimal("18000.00"),
    )
    matched_inv_g = Invoice(
        row_id="B0001",
        source="gstr2b",
        supplier_gstin="29WFQCA3362Q6ZT",
        supplier_name="Kaveri Industries",
        invoice_no="INV-OK-01",
        invoice_date=date(2026, 4, 15),
        taxable_value=Decimal("100000.00"),
        igst=Decimal("18000.00"),
    )
    res_matched = Result(
        books_id="R0001",
        gstr2b_id="B0001",
        label="matched",
        diffs={},
    )

    # 2. Missing in 2B from Supplier Alpha
    missing_inv = Invoice(
        row_id="R0002",
        source="books",
        supplier_gstin="29ZHGCQ8073L1ZL",
        supplier_name="Coral Distributors",
        invoice_no="INV-MISS-01",
        invoice_date=date(2026, 4, 20),
        taxable_value=Decimal("500000.00"),
        igst=Decimal("90000.00"),
    )
    res_missing = Result(
        books_id="R0002",
        gstr2b_id=None,
        label="missing_in_2b",
        diffs={"status": "not found in GSTR-2B"},
    )

    # 3. Amount diff from Supplier Beta (Books tax 36,000, 2B tax 20,000 -> Diff 16,000)
    diff_inv_b = Invoice(
        row_id="R0003",
        source="books",
        supplier_gstin="33SUGCL1596R2Z6",
        supplier_name="Lotus Agencies",
        invoice_no="INV-DIFF-01",
        invoice_date=date(2026, 4, 25),
        taxable_value=Decimal("200000.00"),
        igst=Decimal("36000.00"),
    )
    diff_inv_g = Invoice(
        row_id="B0003",
        source="gstr2b",
        supplier_gstin="33SUGCL1596R2Z6",
        supplier_name="Lotus Agencies",
        invoice_no="INV-DIFF-01",
        invoice_date=date(2026, 4, 25),
        taxable_value=Decimal("150000.00"),
        igst=Decimal("20000.00"),
    )
    res_diff = Result(
        books_id="R0003",
        gstr2b_id="B0003",
        label="amount_diff",
        diffs={"tax_diff": "16000.00"},
    )

    results = [res_matched, res_missing, res_diff]
    books = [matched_inv_b, missing_inv, diff_inv_b]
    twob = [matched_inv_g, diff_inv_g]
    notices = generate_vendor_notices(
        results=results,
        books=books,
        gstr2b=twob,
        recipient_gstin="29CORP1234F1Z5",
        recipient_name="Global Enterprise Ltd",
        reference_date=date(2026, 10, 1),
    )

    # Exactly 2 notices generated (Coral Distributors & Lotus Agencies; NOT Kaveri)
    assert len(notices) == 2

    # Check Coral Notice
    coral_notice = next(n for n in notices if n.supplier_gstin == "29ZHGCQ8073L1ZL")
    assert coral_notice.total_invoices_affected == 1
    assert coral_notice.total_tax_at_risk == Decimal("90000.00")
    assert coral_notice.supplier_name == "Coral Distributors"
    assert "Section 16(2)(aa)" in coral_notice.notice_text
    assert "Section 16(4)" in coral_notice.notice_text
    assert "Section 155" in coral_notice.notice_text
    assert "INR 90,000.00" in coral_notice.notice_text
    assert "<!DOCTYPE html>" in coral_notice.notice_html

    # Check Lotus Notice (Tax at risk should be variance: 16,000.00)
    lotus_notice = next(n for n in notices if n.supplier_gstin == "33SUGCL1596R2Z6")
    assert lotus_notice.total_invoices_affected == 1
    assert lotus_notice.total_tax_at_risk == Decimal("16000.00")
    assert "amount_diff" in lotus_notice.items[0].discrepancy_type
