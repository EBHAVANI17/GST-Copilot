"""Statutory Scenario Verification Matrix Tests for Form GSTR-3B Table 4.

Strictly verifies all 11 statutory scenarios under CBIC Circular No. 170/02/2022-GST
(dated 06.07.2022) and GSTN Advisory on Table 4 Changes.

Every scenario verifies:
1. Source invoice facts (books & GSTR-2B)
2. Table 4(A), 4(B), 4(C), 4(D) and pending_review output
3. Exact rupee amounts across IGST, CGST, SGST
"""

from datetime import date
from decimal import Decimal

from gst_copilot.recon.gstr3b import compile_table4
from gst_copilot.recon.matcher import Result
from gst_copilot.recon.models import ZERO, Invoice


def test_scenario_01_eligible_matched() -> None:
    """Scenario 1: Standard eligible inward supply matching between books and GSTR-2B.

    Statutory Basis: Section 16(1), 16(2)(aa), 16(2)(c).
    Impact: Gross in 4(A)(5), 0 in 4(B), full net credit in 4(C).
    """
    b = Invoice(
        row_id="R0001",
        source="books",
        supplier_gstin="27AAPFU0939F1ZV",
        supplier_name="Alpha Tech",
        invoice_no="INV-1001",
        invoice_date=date(2026, 4, 10),
        taxable_value=Decimal("100000.00"),
        igst=Decimal("18000.00"),
    )
    g = Invoice(
        row_id="B0001",
        source="gstr2b",
        supplier_gstin="27AAPFU0939F1ZV",
        supplier_name="Alpha Tech",
        invoice_no="INV-1001",
        invoice_date=date(2026, 4, 10),
        taxable_value=Decimal("100000.00"),
        igst=Decimal("18000.00"),
    )
    t4 = compile_table4([b], [g], [Result("R0001", "B0001", "matched")])

    assert t4.a5_all_other_itc.tax.igst == Decimal("18000.00")
    assert t4.b1_permanent_reversals.tax.total == ZERO
    assert t4.b2_temporary_reversals.tax.total == ZERO
    assert t4.c_net_itc.tax.igst == Decimal("18000.00")
    assert t4.d1_reclaimed.tax.total == ZERO
    assert t4.d2_ineligible.tax.total == ZERO
    assert t4.pending_review.tax.total == ZERO


def test_scenario_02_section_17_5_blocked() -> None:
    """Scenario 2: Blocked credit under Section 17(5) (e.g. employee motor vehicles / food).

    Statutory Basis: Section 17(5) read with Circular 170 (Para 4.3(B)).
    Impact: Auto-populates in 4(A)(5), permanently reversed in 4(B)(1), Net 4(C) = 0.
    Must NOT be reported in 4(D)(1) or 4(D)(2).
    """
    b = Invoice(
        row_id="R0002",
        source="books",
        supplier_gstin="27AAPFU0939F1ZV",
        supplier_name="Auto Motors Ltd",
        invoice_no="INV-BLOCKED-1",
        invoice_date=date(2026, 4, 12),
        taxable_value=Decimal("50000.00"),
        igst=Decimal("9000.00"),
        extra={"blocked_section": "17(5)"},
    )
    g = Invoice(
        row_id="B0002",
        source="gstr2b",
        supplier_gstin="27AAPFU0939F1ZV",
        supplier_name="Auto Motors Ltd",
        invoice_no="INV-BLOCKED-1",
        invoice_date=date(2026, 4, 12),
        taxable_value=Decimal("50000.00"),
        igst=Decimal("9000.00"),
    )
    t4 = compile_table4([b], [g], [Result("R0002", "B0002", "matched")])

    assert t4.a5_all_other_itc.tax.igst == Decimal("9000.00")
    assert t4.b1_permanent_reversals.tax.igst == Decimal("9000.00")
    assert t4.b2_temporary_reversals.tax.total == ZERO
    assert t4.c_net_itc.tax.igst == ZERO
    assert t4.d1_reclaimed.tax.total == ZERO
    assert t4.d2_ineligible.tax.total == ZERO
    assert "R0002:B0002" in t4.b1_permanent_reversals.invoice_refs


def test_scenario_03_rule_37_180_day_reversal() -> None:
    """Scenario 3: Non-payment to supplier within 180 days from invoice date.

    Statutory Basis: Second proviso to Section 16(2) read with Rule 37 & Circular 170.
    Impact: Reported in 4(B)(2) (temporary reversal). Net 4(C) reduced accordingly.
    """
    b = Invoice(
        row_id="R0003",
        source="books",
        supplier_gstin="27AAPFU0939F1ZV",
        supplier_name="Unpaid Vendor",
        invoice_no="INV-UNPAID-1",
        invoice_date=date(2025, 9, 1),
        taxable_value=Decimal("40000.00"),
        igst=Decimal("7200.00"),
        extra={"reversal_rule": "37"},
    )
    g = Invoice(
        row_id="B0003",
        source="gstr2b",
        supplier_gstin="27AAPFU0939F1ZV",
        supplier_name="Unpaid Vendor",
        invoice_no="INV-UNPAID-1",
        invoice_date=date(2025, 9, 1),
        taxable_value=Decimal("40000.00"),
        igst=Decimal("7200.00"),
    )
    t4 = compile_table4([b], [g], [Result("R0003", "B0003", "matched")])

    assert t4.a5_all_other_itc.tax.igst == Decimal("7200.00")
    assert t4.b1_permanent_reversals.tax.total == ZERO
    assert t4.b2_temporary_reversals.tax.igst == Decimal("7200.00")
    assert t4.c_net_itc.tax.igst == ZERO
    assert t4.d1_reclaimed.tax.total == ZERO
    assert "R0003:B0003" in t4.b2_temporary_reversals.invoice_refs


def test_scenario_04_rule_37_reclaim() -> None:
    """Scenario 4: Reclaim of ITC previously reversed under Rule 37 after payment is made.

    Statutory Basis: Proviso to Section 16(2), Rule 37(1), Circular 170 (Para 4.3(E)).
    Impact: Re-availed in 4(A)(5), Net 4(C) = +tax, mandatory disclosure in 4(D)(1).
    """
    b = Invoice(
        row_id="R0004",
        source="books",
        supplier_gstin="27AAPFU0939F1ZV",
        supplier_name="Paid Vendor",
        invoice_no="INV-PAID-1",
        invoice_date=date(2025, 9, 1),
        taxable_value=Decimal("40000.00"),
        igst=Decimal("7200.00"),
        extra={"reclaim": "true", "reclaim_rule": "37"},
    )
    # Standalone reclaim from books (supplier uploaded months ago)
    t4 = compile_table4([b], [], [Result("R0004", None, "missing_in_2b")])

    assert t4.a5_all_other_itc.tax.igst == Decimal("7200.00")
    assert t4.b1_permanent_reversals.tax.total == ZERO
    assert t4.b2_temporary_reversals.tax.total == ZERO
    assert t4.c_net_itc.tax.igst == Decimal("7200.00")
    assert t4.d1_reclaimed.tax.igst == Decimal("7200.00")
    assert "R0004" in t4.d1_reclaimed.invoice_refs


def test_scenario_05_invoice_not_received_in_transit() -> None:
    """Scenario 5: Inward supply in GSTR-2B, but goods not received by month-end.

    Statutory Basis: Section 16(2)(b), Circular 170 (Para 4.3(C) & Annexure Note 3).
    Impact: Gross in 4(A)(5), temporary reversal in 4(B)(2), Net 4(C) = 0.
    """
    g = Invoice(
        row_id="B0005",
        source="gstr2b",
        supplier_gstin="27AAPFU0939F1ZV",
        supplier_name="Transit Supplier",
        invoice_no="INV-TRANSIT-1",
        invoice_date=date(2026, 4, 28),
        taxable_value=Decimal("25000.00"),
        igst=Decimal("4500.00"),
    )
    t4 = compile_table4([], [g], [Result(None, "B0005", "missing_in_books")])

    assert t4.a5_all_other_itc.tax.igst == Decimal("4500.00")
    assert t4.b2_temporary_reversals.tax.igst == Decimal("4500.00")
    assert t4.c_net_itc.tax.igst == ZERO
    assert "B0005" in t4.b2_temporary_reversals.invoice_refs


def test_scenario_06_invoice_missing_from_gstr2b() -> None:
    """Scenario 6: Inward invoice recorded in books, but missing from GSTR-2B.

    Statutory Basis: Section 16(2)(aa) read with Rule 36(4).
    Impact: Cannot be claimed in Form GSTR-3B for current period; excluded from Table 4.
    """
    b = Invoice(
        row_id="R0006",
        source="books",
        supplier_gstin="27AAPFU0939F1ZV",
        supplier_name="Unfiled Supplier",
        invoice_no="INV-NO2B-1",
        invoice_date=date(2026, 4, 15),
        taxable_value=Decimal("30000.00"),
        igst=Decimal("5400.00"),
    )
    t4 = compile_table4([b], [], [Result("R0006", None, "missing_in_2b")])

    assert t4.a5_all_other_itc.tax.total == ZERO
    assert t4.b1_permanent_reversals.tax.total == ZERO
    assert t4.b2_temporary_reversals.tax.total == ZERO
    assert t4.c_net_itc.tax.total == ZERO
    assert t4.d1_reclaimed.tax.total == ZERO
    assert t4.d2_ineligible.tax.total == ZERO


def test_scenario_07_section_16_4_time_barred() -> None:
    """Scenario 7: Supplier uploaded invoice beyond Section 16(4) deadline.

    Statutory Basis: Section 16(4), Circular 170 (Para 4.3(A) & (F)).
    Impact: Excluded from 4(A); reported ONLY as disclosure in Table 4(D)(2).
    """
    g = Invoice(
        row_id="B0007",
        source="gstr2b",
        supplier_gstin="27AAPFU0939F1ZV",
        supplier_name="Late Filer",
        invoice_no="INV-TIMEBARRED-1",
        invoice_date=date(2024, 10, 10),
        taxable_value=Decimal("60000.00"),
        igst=Decimal("10800.00"),
        itc_available=False,
    )
    t4 = compile_table4([], [g], [Result(None, "B0007", "itc_unavailable")])

    assert t4.a5_all_other_itc.tax.total == ZERO
    assert t4.c_net_itc.tax.total == ZERO
    assert t4.d2_ineligible.tax.igst == Decimal("10800.00")
    assert "B0007" in t4.d2_ineligible.invoice_refs


def test_scenario_08_place_of_supply_restriction() -> None:
    """Scenario 8: Intra-state supply incurred in an unregistered state (PoS restriction).

    Statutory Basis: Section 12(3)/12(7) IGST Act, Section 16(1) CGST Act, Circular 170.
    Impact: Excluded from 4(A); reported in Table 4(D)(2) across CGST and SGST.
    """
    g = Invoice(
        row_id="B0008",
        source="gstr2b",
        supplier_gstin="29AAPFU0939F1ZK",  # Karnataka
        supplier_name="Hotel Bengaluru",
        invoice_no="INV-HOTEL-88",
        invoice_date=date(2026, 4, 18),
        taxable_value=Decimal("20000.00"),
        cgst=Decimal("1800.00"),
        sgst=Decimal("1800.00"),
        itc_available=False,
    )
    t4 = compile_table4([], [g], [Result(None, "B0008", "itc_unavailable")])

    assert t4.a5_all_other_itc.tax.total == ZERO
    assert t4.c_net_itc.tax.total == ZERO
    assert t4.d2_ineligible.tax.cgst == Decimal("1800.00")
    assert t4.d2_ineligible.tax.sgst == Decimal("1800.00")
    assert t4.d2_ineligible.tax.total == Decimal("3600.00")
    assert "B0008" in t4.d2_ineligible.invoice_refs


def test_scenario_09a_tax_type_supplier_amendment_pending_review() -> None:
    """Scenario 9A: Tax head mismatch requiring supplier GSTR-1 amendment.

    Statutory Basis: Section 77 CGST Act, Section 37 CGST Act.
    Impact: Held in pending_review. Excluded from automatic return claim or reversal.
    """
    b = Invoice(
        row_id="R0009A",
        source="books",
        supplier_gstin="27AAPFU0939F1ZV",
        supplier_name="Vendor Confused",
        invoice_no="INV-HEAD-1",
        invoice_date=date(2026, 4, 20),
        taxable_value=Decimal("10000.00"),
        igst=Decimal("1800.00"),
    )
    g = Invoice(
        row_id="B0009A",
        source="gstr2b",
        supplier_gstin="27AAPFU0939F1ZV",
        supplier_name="Vendor Confused",
        invoice_no="INV-HEAD-1",
        invoice_date=date(2026, 4, 20),
        taxable_value=Decimal("10000.00"),
        cgst=Decimal("900.00"),
        sgst=Decimal("900.00"),
    )
    t4 = compile_table4([b], [g], [Result("R0009A", "B0009A", "tax_type")])

    assert t4.a5_all_other_itc.tax.total == ZERO  # No automatic claim
    assert t4.b2_temporary_reversals.tax.total == ZERO  # No automatic reversal
    assert t4.c_net_itc.tax.total == ZERO
    assert t4.pending_review.tax.total == Decimal("1800.00")
    assert "R0009A:B0009A" in t4.pending_review.invoice_refs


def test_scenario_09b_tax_type_pos_ineligible_reported_in_4d2() -> None:
    """Scenario 9B: Tax head mismatch due to Place of Supply restriction.

    Statutory Basis: Section 12(3) IGST Act, Section 16(1) CGST Act, Circular 170 Para 4.3(F).
    Impact: Reported in Table 4(D)(2) as ineligible ITC.
    """
    b = Invoice(
        row_id="R0009B",
        source="books",
        supplier_gstin="29AAPFU0939F1ZK",
        supplier_name="Vendor Bengaluru",
        invoice_no="INV-POS-2",
        invoice_date=date(2026, 4, 20),
        taxable_value=Decimal("10000.00"),
        igst=Decimal("1800.00"),
        extra={"tax_head_reason": "pos_restriction"},
    )
    g = Invoice(
        row_id="B0009B",
        source="gstr2b",
        supplier_gstin="29AAPFU0939F1ZK",
        supplier_name="Vendor Bengaluru",
        invoice_no="INV-POS-2",
        invoice_date=date(2026, 4, 20),
        taxable_value=Decimal("10000.00"),
        cgst=Decimal("900.00"),
        sgst=Decimal("900.00"),
    )
    t4 = compile_table4([b], [g], [Result("R0009B", "B0009B", "tax_type")])

    assert t4.a5_all_other_itc.tax.total == ZERO
    assert t4.c_net_itc.tax.total == ZERO
    assert t4.d2_ineligible.tax.cgst == Decimal("900.00")
    assert t4.d2_ineligible.tax.sgst == Decimal("900.00")
    assert "R0009B:B0009B" in t4.d2_ineligible.invoice_refs


def test_scenario_09c_tax_type_section_77_reversal_elected() -> None:
    """Scenario 9C: Tax head mismatch with taxpayer-elected Section 77 reversal.

    Statutory Basis: Section 77 CGST Act, Circular 170.
    Impact: Auto-populates 4(A)(5), reversed in 4(B)(2), flagged in pending_review.
    """
    b = Invoice(
        row_id="R0009C",
        source="books",
        supplier_gstin="27AAPFU0939F1ZV",
        supplier_name="Vendor S77",
        invoice_no="INV-S77-1",
        invoice_date=date(2026, 4, 20),
        taxable_value=Decimal("10000.00"),
        igst=Decimal("1800.00"),
        extra={"tax_head_action": "reverse_4b2"},
    )
    g = Invoice(
        row_id="B0009C",
        source="gstr2b",
        supplier_gstin="27AAPFU0939F1ZV",
        supplier_name="Vendor S77",
        invoice_no="INV-S77-1",
        invoice_date=date(2026, 4, 20),
        taxable_value=Decimal("10000.00"),
        cgst=Decimal("900.00"),
        sgst=Decimal("900.00"),
    )
    t4 = compile_table4([b], [g], [Result("R0009C", "B0009C", "tax_type")])

    assert t4.a5_all_other_itc.tax.cgst == Decimal("900.00")
    assert t4.a5_all_other_itc.tax.sgst == Decimal("900.00")
    assert t4.b2_temporary_reversals.tax.cgst == Decimal("900.00")
    assert t4.b2_temporary_reversals.tax.sgst == Decimal("900.00")
    assert t4.c_net_itc.tax.total == ZERO
    assert t4.pending_review.tax.total == Decimal("1800.00")
    assert "R0009C:B0009C" in t4.pending_review.invoice_refs


def test_scenario_10_credit_note_and_partial_payment() -> None:
    """Scenario 10: Credit note netting and proportionate Rule 37 partial payment.

    Statutory Basis: Section 34(1), Second proviso to s.16(2), Rule 37, Circular 170 Para 4.2.
    Impact:
    - Credit note directly nets against 4(A)(5) and 4(C).
    - Partial payment reverses only the unpaid proportionate fraction in 4(B)(2).
    """
    # 10A: Credit note
    b_inv = Invoice(
        row_id="R0010A",
        source="books",
        supplier_gstin="27AAPFU0939F1ZV",
        supplier_name="Vendor CN",
        invoice_no="INV-ORIG",
        invoice_date=date(2026, 4, 5),
        taxable_value=Decimal("100000.00"),
        igst=Decimal("18000.00"),
    )
    g_inv = Invoice(
        row_id="B0010A",
        source="gstr2b",
        supplier_gstin="27AAPFU0939F1ZV",
        supplier_name="Vendor CN",
        invoice_no="INV-ORIG",
        invoice_date=date(2026, 4, 5),
        taxable_value=Decimal("100000.00"),
        igst=Decimal("18000.00"),
    )
    b_cn = Invoice(
        row_id="R0010CN",
        source="books",
        supplier_gstin="27AAPFU0939F1ZV",
        supplier_name="Vendor CN",
        invoice_no="CN-DISCOUNT",
        invoice_date=date(2026, 4, 25),
        taxable_value=Decimal("-20000.00"),
        igst=Decimal("-3600.00"),
    )
    g_cn = Invoice(
        row_id="B0010CN",
        source="gstr2b",
        supplier_gstin="27AAPFU0939F1ZV",
        supplier_name="Vendor CN",
        invoice_no="CN-DISCOUNT",
        invoice_date=date(2026, 4, 25),
        taxable_value=Decimal("-20000.00"),
        igst=Decimal("-3600.00"),
    )
    res_cn = [
        Result("R0010A", "B0010A", "matched"),
        Result("R0010CN", "B0010CN", "matched"),
    ]
    t4_cn = compile_table4([b_inv, b_cn], [g_inv, g_cn], res_cn)

    assert t4_cn.a5_all_other_itc.tax.igst == Decimal("14400.00")  # 18000 - 3600
    assert t4_cn.c_net_itc.tax.igst == Decimal("14400.00")

    # 10B: Partial payment under Rule 37 (50% paid, 50% reversed)
    b_part = Invoice(
        row_id="R0010B",
        source="books",
        supplier_gstin="27AAPFU0939F1ZV",
        supplier_name="Vendor Partial",
        invoice_no="INV-PART-1",
        invoice_date=date(2025, 9, 1),
        taxable_value=Decimal("50000.00"),
        igst=Decimal("9000.00"),
        extra={"reversal_rule": "37", "reversal_amount": "4500.00"},
    )
    g_part = Invoice(
        row_id="B0010B",
        source="gstr2b",
        supplier_gstin="27AAPFU0939F1ZV",
        supplier_name="Vendor Partial",
        invoice_no="INV-PART-1",
        invoice_date=date(2025, 9, 1),
        taxable_value=Decimal("50000.00"),
        igst=Decimal("9000.00"),
    )
    t4_part = compile_table4([b_part], [g_part], [Result("R0010B", "B0010B", "matched")])

    assert t4_part.a5_all_other_itc.tax.igst == Decimal("9000.00")  # Gross auto-populated
    assert t4_part.b2_temporary_reversals.tax.igst == Decimal("4500.00")  # Unpaid fraction
    assert t4_part.c_net_itc.tax.igst == Decimal("4500.00")  # Net available = paid fraction


def test_scenario_11a_buyer_commercial_dispute_pending_review() -> None:
    """Scenario 11A: Commercial dispute on pricing/discounts by the buyer.

    Statutory Basis: Commercial dispute has no statutory 4(B)(2) reversal line.
    Impact: Routed to pending_review without premature automatic claim or reversal.
    """
    b = Invoice(
        row_id="R0011A",
        source="books",
        supplier_gstin="27AAPFU0939F1ZV",
        supplier_name="Disputed Vendor",
        invoice_no="INV-DISPUTE-99",
        invoice_date=date(2026, 4, 15),
        taxable_value=Decimal("80000.00"),
        igst=Decimal("14400.00"),
        extra={"dispute_reason": "commercial_dispute"},
    )
    g = Invoice(
        row_id="B0011A",
        source="gstr2b",
        supplier_gstin="27AAPFU0939F1ZV",
        supplier_name="Disputed Vendor",
        invoice_no="INV-DISPUTE-99",
        invoice_date=date(2026, 4, 15),
        taxable_value=Decimal("80000.00"),
        igst=Decimal("14400.00"),
    )
    t4 = compile_table4([b], [g], [Result("R0011A", "B0011A", "matched")])

    assert t4.a5_all_other_itc.tax.total == ZERO  # Not claimed automatically
    assert t4.b2_temporary_reversals.tax.total == ZERO  # Not artificially reversed
    assert t4.c_net_itc.tax.total == ZERO
    assert t4.pending_review.tax.igst == Decimal("14400.00")
    assert t4.pending_review.invoice_count == 1
    assert "R0011A:B0011A" in t4.pending_review.invoice_refs


def test_scenario_11b_dispute_goods_not_received_statutory_reversal() -> None:
    """Scenario 11B: Statutory condition failed - Goods or services not received.

    Statutory Basis: Section 16(2)(b) CGST Act, Circular 170 Para 4.3(C).
    Impact: Auto-populates 4(A)(5), temporary reversal in 4(B)(2), Net 4(C) = 0.
    """
    b = Invoice(
        row_id="R0011B",
        source="books",
        supplier_gstin="27AAPFU0939F1ZV",
        supplier_name="Transit Supplier",
        invoice_no="INV-GNR-1",
        invoice_date=date(2026, 4, 15),
        taxable_value=Decimal("80000.00"),
        igst=Decimal("14400.00"),
        extra={"dispute_reason": "goods_not_received"},
    )
    g = Invoice(
        row_id="B0011B",
        source="gstr2b",
        supplier_gstin="27AAPFU0939F1ZV",
        supplier_name="Transit Supplier",
        invoice_no="INV-GNR-1",
        invoice_date=date(2026, 4, 15),
        taxable_value=Decimal("80000.00"),
        igst=Decimal("14400.00"),
    )
    t4 = compile_table4([b], [g], [Result("R0011B", "B0011B", "matched")])

    assert t4.a5_all_other_itc.tax.igst == Decimal("14400.00")
    assert t4.b2_temporary_reversals.tax.igst == Decimal("14400.00")
    assert t4.c_net_itc.tax.igst == ZERO


def test_scenario_11c_supplier_filing_discrepancy_pending_review() -> None:
    """Scenario 11C: Supplier filing discrepancy (wrong invoice format or details).

    Impact: Routed to pending_review for GSTR-1 amendment or supplier credit note.
    """
    b = Invoice(
        row_id="R0011C",
        source="books",
        supplier_gstin="27AAPFU0939F1ZV",
        supplier_name="Vendor Typo",
        invoice_no="INV/2026/01",
        invoice_date=date(2026, 4, 15),
        taxable_value=Decimal("80000.00"),
        igst=Decimal("14400.00"),
        extra={"dispute_reason": "supplier_discrepancy"},
    )
    g = Invoice(
        row_id="B0011C",
        source="gstr2b",
        supplier_gstin="27AAPFU0939F1ZV",
        supplier_name="Vendor Typo",
        invoice_no="INV-2026-01",
        invoice_date=date(2026, 4, 15),
        taxable_value=Decimal("80000.00"),
        igst=Decimal("14400.00"),
    )
    t4 = compile_table4([b], [g], [Result("R0011C", "B0011C", "matched")])

    assert t4.a5_all_other_itc.tax.total == ZERO
    assert t4.b2_temporary_reversals.tax.total == ZERO
    assert t4.pending_review.tax.igst == Decimal("14400.00")


def test_scenario_11d_manual_verification_required() -> None:
    """Scenario 11D: High-value invoice flagged for manual tax audit verification.

    Impact: Routed to pending_review; Table 4 untouched until verification is completed.
    """
    b = Invoice(
        row_id="R0011D",
        source="books",
        supplier_gstin="27AAPFU0939F1ZV",
        supplier_name="Major Vendor",
        invoice_no="INV-AUDIT-99",
        invoice_date=date(2026, 4, 15),
        taxable_value=Decimal("500000.00"),
        igst=Decimal("90000.00"),
        extra={"dispute_reason": "manual_verification"},
    )
    g = Invoice(
        row_id="B0011D",
        source="gstr2b",
        supplier_gstin="27AAPFU0939F1ZV",
        supplier_name="Major Vendor",
        invoice_no="INV-AUDIT-99",
        invoice_date=date(2026, 4, 15),
        taxable_value=Decimal("500000.00"),
        igst=Decimal("90000.00"),
    )
    t4 = compile_table4([b], [g], [Result("R0011D", "B0011D", "matched")])

    assert t4.a5_all_other_itc.tax.total == ZERO
    assert t4.b2_temporary_reversals.tax.total == ZERO
    assert t4.c_net_itc.tax.total == ZERO
    assert t4.pending_review.tax.igst == Decimal("90000.00")
    assert "R0011D:B0011D" in t4.pending_review.invoice_refs


def test_scenario_11e_dispute_taxpayer_reversal_elected() -> None:
    """Scenario 11E: Disputed invoice with taxpayer-elected 4(B)(2) reversal.

    Impact: 4(A)(5) auto-populated, 4(B)(2) reversed, flagged in pending_review.
    """
    b = Invoice(
        row_id="R0011E",
        source="books",
        supplier_gstin="27AAPFU0939F1ZV",
        supplier_name="Vendor Dispute",
        invoice_no="INV-DISP-REV",
        invoice_date=date(2026, 4, 15),
        taxable_value=Decimal("80000.00"),
        igst=Decimal("14400.00"),
        extra={"disputed": "true", "statutory_treatment": "reverse_4b2"},
    )
    g = Invoice(
        row_id="B0011E",
        source="gstr2b",
        supplier_gstin="27AAPFU0939F1ZV",
        supplier_name="Vendor Dispute",
        invoice_no="INV-DISP-REV",
        invoice_date=date(2026, 4, 15),
        taxable_value=Decimal("80000.00"),
        igst=Decimal("14400.00"),
    )
    t4 = compile_table4([b], [g], [Result("R0011E", "B0011E", "matched")])

    assert t4.a5_all_other_itc.tax.igst == Decimal("14400.00")
    assert t4.b2_temporary_reversals.tax.igst == Decimal("14400.00")
    assert t4.c_net_itc.tax.igst == ZERO
    assert t4.pending_review.tax.igst == Decimal("14400.00")
    assert "R0011E:B0011E" in t4.pending_review.invoice_refs
