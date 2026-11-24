"""Tests for Section 194Q TDS & Section 206C(1H) TCS Compliance Engine."""

from datetime import date
from decimal import Decimal

from gst_copilot.recon.gstin import pan_from_gstin
from gst_copilot.recon.models import Invoice
from gst_copilot.recon.tds_tcs import (
    PENALTY_TDS_RATE_206AA,
    STANDARD_TDS_RATE,
    analyze_section_194q_compliance,
    financial_year_for_date,
    is_valid_pan,
)


def test_pan_extraction_and_validation() -> None:
    # 29AABCU9603R1Z2 -> PAN is AABCU9603R
    gstin = "29AABCU9603R1Z2"
    pan = pan_from_gstin(gstin)
    assert pan == "AABCU9603R"
    assert is_valid_pan(pan) is True

    # Invalid PANs
    assert is_valid_pan("INVALID12") is False
    assert is_valid_pan("1234567890") is False
    assert is_valid_pan("ABCDE12345") is False
    assert is_valid_pan("") is False


def test_financial_year_mapping() -> None:
    # April 2026 is FY 2026-27
    assert financial_year_for_date(date(2026, 4, 1)) == "2026-27"
    assert financial_year_for_date(date(2026, 12, 31)) == "2026-27"

    # January-March 2026 is FY 2025-26
    assert financial_year_for_date(date(2026, 1, 15)) == "2025-26"
    assert financial_year_for_date(date(2026, 3, 31)) == "2025-26"


def test_tds_194q_below_threshold_is_exempt() -> None:
    # 2 invoices totaling INR 35 Lakhs (< INR 50 Lakhs)
    invoices = [
        Invoice(
            row_id="R0001",
            source="books",
            supplier_gstin="29AABCU9603R1Z2",
            supplier_name="Kaveri Enterprises",
            invoice_no="INV-001",
            invoice_date=date(2026, 5, 10),
            taxable_value=Decimal("2000000.00"),
            igst=Decimal("360000.00"),
        ),
        Invoice(
            row_id="R0002",
            source="books",
            supplier_gstin="29AABCU9603R1Z2",
            supplier_name="Kaveri Enterprises",
            invoice_no="INV-002",
            invoice_date=date(2026, 6, 15),
            taxable_value=Decimal("1500000.00"),
            igst=Decimal("270000.00"),
        ),
    ]

    report = analyze_section_194q_compliance(invoices, buyer_turnover_exceeds_10cr=True)
    assert report.financial_year == "2026-27"
    assert report.total_suppliers_analyzed == 1
    assert report.suppliers_breaching_threshold == 0
    assert report.total_mandatory_tds_liability == Decimal("0.00")

    summary = report.supplier_summaries[0]
    assert summary.supplier_pan == "AABCU9603R"
    assert summary.total_taxable_value == Decimal("3500000.00")
    assert summary.threshold_breached is False
    assert summary.mandatory_tds_amount == Decimal("0.00")
    assert summary.status == "EXEMPT_BELOW_50L"


def test_tds_194q_breach_calculates_mandatory_tds() -> None:
    # Invoices totaling INR 70 Lakhs (> INR 50 Lakhs threshold by INR 20 Lakhs)
    invoices = [
        Invoice(
            row_id="R0001",
            source="books",
            supplier_gstin="29AABCU9603R1Z2",
            supplier_name="Kaveri Enterprises",
            invoice_no="INV-001",
            invoice_date=date(2026, 5, 10),
            taxable_value=Decimal("4000000.00"),
            igst=Decimal("720000.00"),
        ),
        Invoice(
            row_id="R0002",
            source="books",
            supplier_gstin="29AABCU9603R1Z2",
            supplier_name="Kaveri Enterprises",
            invoice_no="INV-002",
            invoice_date=date(2026, 8, 20),
            taxable_value=Decimal("3000000.00"),
            igst=Decimal("540000.00"),
        ),
    ]

    report = analyze_section_194q_compliance(invoices, buyer_turnover_exceeds_10cr=True)
    assert report.suppliers_breaching_threshold == 1
    assert report.total_excess_subject_to_tds == Decimal("2000000.00")  # 70L - 50L

    # 0.1% of INR 20,00,000 = INR 2,000.00
    expected_tds = Decimal("2000000.00") * STANDARD_TDS_RATE
    assert report.total_mandatory_tds_liability == expected_tds
    assert report.total_mandatory_tds_liability == Decimal("2000.00")

    summary = report.supplier_summaries[0]
    assert summary.threshold_breached is True
    assert summary.status == "THRESHOLD_BREACHED_TDS_MANDATORY"
    assert "Deduct 0.1% TDS (INR 2,000.00) under Section 194Q" in summary.action_required
    assert "Challan ITNS 281" in summary.action_required
    assert summary.tcs_206c1h_applicable is False


def test_tds_194q_aggregates_multiple_gstins_under_single_pan() -> None:
    # Same supplier PAN (AABCU9603R) registered in Karnataka (29) and Maharashtra (27)
    # KA: 30 Lakhs, MH: 30 Lakhs -> Total 60 Lakhs (> 50 Lakhs by 10 Lakhs)
    invoices = [
        Invoice(
            row_id="R0001",
            source="books",
            supplier_gstin="29AABCU9603R1Z2",
            supplier_name="National Supplies Ltd (KA)",
            invoice_no="INV-KA-01",
            invoice_date=date(2026, 6, 1),
            taxable_value=Decimal("3000000.00"),
            cgst=Decimal("270000.00"),
            sgst=Decimal("270000.00"),
        ),
        Invoice(
            row_id="R0002",
            source="books",
            supplier_gstin="27AABCU9603R1Z5",
            supplier_name="National Supplies Ltd (MH)",
            invoice_no="INV-MH-01",
            invoice_date=date(2026, 7, 15),
            taxable_value=Decimal("3000000.00"),
            igst=Decimal("540000.00"),
        ),
    ]

    report = analyze_section_194q_compliance(invoices, buyer_turnover_exceeds_10cr=True)
    assert report.total_suppliers_analyzed == 1  # Aggregated under single PAN!
    summary = report.supplier_summaries[0]
    assert summary.supplier_pan == "AABCU9603R"
    assert len(summary.gstins) == 2
    assert "29AABCU9603R1Z2" in summary.gstins
    assert "27AABCU9603R1Z5" in summary.gstins
    assert summary.total_taxable_value == Decimal("6000000.00")
    assert summary.excess_over_threshold == Decimal("1000000.00")
    assert summary.mandatory_tds_amount == Decimal("1000.00")  # 0.1% of 10L


def test_tds_194q_penalty_rate_for_invalid_pan() -> None:
    # Malformed GSTIN with invalid PAN (numbers instead of letters): triggers Sec 206AA rate
    invoices = [
        Invoice(
            row_id="R0001",
            source="books",
            supplier_gstin="2912345678901Z2",  # invalid PAN: 1234567890
            supplier_name="Unknown Vendor",
            invoice_no="INV-999",
            invoice_date=date(2026, 5, 1),
            taxable_value=Decimal("6000000.00"),
        ),
    ]

    report = analyze_section_194q_compliance(invoices, buyer_turnover_exceeds_10cr=True)
    summary = report.supplier_summaries[0]
    assert summary.pan_valid is False
    assert summary.tds_rate == PENALTY_TDS_RATE_206AA  # 5.0%
    # Excess 10 Lakhs * 5.0% = 50,000.00
    assert summary.mandatory_tds_amount == Decimal("50000.00")
    assert "Sec 206AA rate" in summary.action_required


def test_buyer_turnover_not_exceeding_10cr_exempts_from_194q() -> None:
    invoices = [
        Invoice(
            row_id="R0001",
            source="books",
            supplier_gstin="29AABCU9603R1Z2",
            supplier_name="Kaveri Enterprises",
            invoice_no="INV-001",
            invoice_date=date(2026, 5, 10),
            taxable_value=Decimal("6000000.00"),
        ),
    ]

    report = analyze_section_194q_compliance(invoices, buyer_turnover_exceeds_10cr=False)
    summary = report.supplier_summaries[0]
    assert summary.threshold_breached is True
    # Exempt because buyer turnover <= 10 Cr
    assert summary.mandatory_tds_amount == Decimal("0.00")
    assert summary.tcs_206c1h_applicable is True
    assert "Section 194Q TDS is NOT mandatory" in summary.action_required
