"""Independent verification of monetary calculations and Decimal arithmetic policies.

Focus:
- Python Decimal fixed-point arithmetic (zero binary float representation drift)
- The production paise policy (recon.rounding.to_paise), not a test-local copy
- Separate tax head arithmetic (IGST, CGST, SGST, cess)
- Credit notes and negative value handling
- Boundary rounding tests (+/- 0.005, +/- 0.01, +/- 1.00)
- Independent comparison against known golden financial test vectors.
"""

from decimal import Decimal

from gst_copilot.recon.gstr3b import TaxBreakdown
from gst_copilot.recon.rounding import to_paise


def test_float_drift_vs_decimal_exactness() -> None:
    """Demonstrate why IEEE-754 floats fail in financial totals while Decimal succeeds."""
    # IEEE-754 binary floating point inaccuracy:
    float_sum = 0.1 + 0.1 + 0.1
    assert float_sum != 0.3  # 0.30000000000000004

    # Decimal exactness:
    decimal_sum = Decimal("0.1") + Decimal("0.1") + Decimal("0.1")
    assert decimal_sum == Decimal("0.3")


def test_quantization_round_half_up_boundary() -> None:
    """Test standard Indian commercial rounding: half goes up."""
    assert to_paise(Decimal("100.004")) == Decimal("100.00")
    assert to_paise(Decimal("100.005")) == Decimal("100.01")
    assert to_paise(Decimal("100.006")) == Decimal("100.01")
    assert to_paise(Decimal("100.015")) == Decimal("100.02")


def test_tax_breakdown_independent_heads() -> None:
    """Verify that IGST, CGST, SGST, and cess remain strictly segregated without head leakage."""
    t = TaxBreakdown(
        igst=Decimal("1800.00"),
        cgst=Decimal("900.00"),
        sgst=Decimal("900.00"),
        cess=Decimal("120.00"),
    )
    assert t.igst == Decimal("1800.00")
    assert t.cgst == Decimal("900.00")
    assert t.sgst == Decimal("900.00")
    assert t.cess == Decimal("120.00")
    assert t.total == Decimal("3720.00")


def test_credit_note_negative_values() -> None:
    """Verify that credit notes properly reduce gross tax heads."""
    invoice_tax = TaxBreakdown(igst=Decimal("5000.00"), cgst=Decimal("0.00"), sgst=Decimal("0.00"))
    credit_note_tax = TaxBreakdown(
        igst=Decimal("1200.00"), cgst=Decimal("0.00"), sgst=Decimal("0.00")
    )

    net_tax = invoice_tax - credit_note_tax
    assert net_tax.igst == Decimal("3800.00")
    assert net_tax.total == Decimal("3800.00")


def test_golden_financial_vector_comparison() -> None:
    """Compare a complex batch of 5 invoices against independently computed expected totals."""
    invoices = [
        TaxBreakdown(igst=Decimal("1800.00")),
        TaxBreakdown(cgst=Decimal("450.00"), sgst=Decimal("450.00")),
        TaxBreakdown(cgst=Decimal("90.00"), sgst=Decimal("90.00"), cess=Decimal("15.00")),
        TaxBreakdown(igst=Decimal("10500.50")),
        TaxBreakdown(cgst=Decimal("180.25"), sgst=Decimal("180.25")),
    ]

    total_accum = TaxBreakdown()
    for inv in invoices:
        total_accum += inv

    # Expected independent calculations:
    # IGST = 1800.00 + 10500.50 = 12300.50
    # CGST = 450.00 + 90.00 + 180.25 = 720.25
    # SGST = 450.00 + 90.00 + 180.25 = 720.25
    # Cess = 15.00
    # Total = 13756.00
    assert total_accum.igst == Decimal("12300.50")
    assert total_accum.cgst == Decimal("720.25")
    assert total_accum.sgst == Decimal("720.25")
    assert total_accum.cess == Decimal("15.00")
    assert total_accum.total == Decimal("13756.00")


def test_proportionate_rule_37_formula_precision() -> None:
    """Independent verification of Rule 37(1) proportionate reversal arithmetic:
    Reversal = Total Tax * (Unpaid Amount / Total Invoice Value).
    """
    total_invoice_value = Decimal("118000.00")  # Taxable 100k + 18k IGST
    total_tax_igst = Decimal("18000.00")
    paid_amount = Decimal("70800.00")  # 60% paid
    unpaid_amount = total_invoice_value - paid_amount  # 47200.00 (40% unpaid)

    # Exact fractional calculation: 18000 * 47200 / 118000 = 7200.00
    reversal_calculated = to_paise(total_tax_igst * unpaid_amount / total_invoice_value)
    expected_reversal = Decimal("7200.00")
    assert reversal_calculated == expected_reversal


def test_sub_paise_cumulative_exactness() -> None:
    """Verify that summing 1,000 sub-paise lines under Decimal does not suffer float drift."""
    # 1,000 items of Rs 10.005 each: under ROUND_HALF_UP each line = Rs 10.01 -> Rs 10010.00
    line_quantized = to_paise(Decimal("10.005"))
    assert line_quantized == Decimal("10.01")
    total = sum([line_quantized for _ in range(1000)], Decimal("0.00"))
    assert total == Decimal("10010.00")


def test_complex_credit_debit_note_batch() -> None:
    """Verify independent netting across invoices, debit notes (+), and credit notes (-)."""
    batch = [
        TaxBreakdown(igst=Decimal("50000.00")),  # Standard invoice
        TaxBreakdown(igst=Decimal("5000.00")),  # Debit note (upward revision)
        TaxBreakdown(igst=Decimal("-12000.00")),  # Credit note (discount)
        TaxBreakdown(cgst=Decimal("9000.00"), sgst=Decimal("9000.00")),  # Intra invoice
        TaxBreakdown(cgst=Decimal("-1500.00"), sgst=Decimal("-1500.00")),  # Intra credit note
    ]
    net_result = TaxBreakdown()
    for item in batch:
        net_result += item

    assert net_result.igst == Decimal("43000.00")  # 50000 + 5000 - 12000
    assert net_result.cgst == Decimal("7500.00")  # 9000 - 1500
    assert net_result.sgst == Decimal("7500.00")  # 9000 - 1500
    assert net_result.total == Decimal("58000.00")
