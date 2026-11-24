"""Phase 1 statutory corrections: section 170 rounding and official state/UT codes.

Every assertion calls the production function. No test-local rounding helper and
no test-local copy of the state-code list: a divergent copy would let the
production policy drift while these tests stayed green.

Primary sources:
- s.170 CGST Act (CBIC text, in force 01.07.2017): nearest rupee, part of a rupee
  of fifty paise or more increased to one rupee, less than fifty paise ignored.
- GST e-Invoice master list, einvoice1.gst.gov.in/Others/MasterCodes: 40 codes.
"""

from datetime import date
from decimal import Decimal

import pytest

from gst_copilot.invoice.check import InvoiceIn, check
from gst_copilot.recon.gstin import STATE_CODES, check_char, is_state_code, is_valid
from gst_copilot.recon.rounding import to_paise, to_rupees

# Independently transcribed from the master list, not derived from STATE_CODES.
OFFICIAL_CODES = (
    ["01", "02", "03", "04", "05", "06", "07", "08", "09"]
    + [f"{n:02d}" for n in range(10, 28)]
    + [f"{n:02d}" for n in range(29, 39)]
    + ["96", "97", "99"]
)
REJECTED_CODES = ["00", "28"] + [f"{n:02d}" for n in range(39, 96)] + ["98"]


@pytest.mark.parametrize(
    "amount, expected",
    [
        ("100.49", "100"),
        ("100.50", "101"),
        ("100.99", "101"),
        ("100.00", "100"),
        ("0.49", "0"),
        ("0.50", "1"),
        ("0.01", "0"),
        ("1.50", "2"),
        ("2.50", "3"),
        ("-100.49", "-100"),
        ("-100.50", "-101"),
        ("-100.99", "-101"),
        ("-0.50", "-1"),
        ("12345.67", "12346"),
    ],
)
def test_section_170_nearest_rupee(amount: str, expected: str) -> None:
    assert to_rupees(Decimal(amount)) == Decimal(expected)


def test_section_170_result_has_no_paise() -> None:
    for paise in ("0", "01", "49", "50", "51", "99"):
        result = to_rupees(Decimal(f"77.{paise}"))
        assert result == result.to_integral_value()


@pytest.mark.parametrize(
    "amount, expected",
    [("100.004", "100.00"), ("100.005", "100.01"), ("100.015", "100.02"), ("-100.005", "-100.01")],
)
def test_invoice_level_stays_exact_to_paise(amount: str, expected: str) -> None:
    assert to_paise(Decimal(amount)) == Decimal(expected)


def test_paise_and_rupee_boundaries_are_distinct() -> None:
    # 100.50 is a valid invoice amount but must become 101 in a return.
    assert to_paise(Decimal("100.50")) == Decimal("100.50")
    assert to_rupees(Decimal("100.50")) == Decimal("101")


def test_state_code_set_matches_the_official_master_list() -> None:
    assert set(STATE_CODES) == set(OFFICIAL_CODES)
    assert len(STATE_CODES) == 40


@pytest.mark.parametrize("code", OFFICIAL_CODES)
def test_every_official_code_is_accepted(code: str) -> None:
    assert is_state_code(code)
    first14 = f"{code}AAPFU0939F1Z"
    assert is_valid(first14 + check_char(first14))


@pytest.mark.parametrize("code", REJECTED_CODES)
def test_invalid_and_reserved_codes_are_rejected(code: str) -> None:
    assert not is_state_code(code)
    first14 = f"{code}AAPFU0939F1Z"
    # Check character is consistent, so only the state-code rule can reject it.
    assert check_char(first14) != ""
    assert not is_valid(first14 + check_char(first14))


def test_non_numeric_and_wrong_length_codes_are_rejected() -> None:
    for bad in ("", "KA", "1", "001", "2A", "  "):
        assert not is_state_code(bad)


def _invoice(pos: str) -> InvoiceIn:
    supplier = "27AAPFU0939F1ZV"
    return InvoiceIn(
        supplier_gstin=supplier,
        invoice_no="INV/1",
        invoice_date=date(2026, 4, 10),
        place_of_supply=pos,
        taxable_value=Decimal("1000.00"),
        invoice_total=Decimal("1180.00"),
        igst=Decimal("180.00"),
    )


@pytest.mark.parametrize("code", ["00", "28", "39", "98", "KA"])
def test_place_of_supply_rejects_codes_off_the_master_list(code: str) -> None:
    checks = {c.rule: c for c in check(_invoice(code))}
    assert not checks["place_of_supply_format"].ok
    assert "tax_type" not in checks


@pytest.mark.parametrize("code", ["27", "29", "97"])
def test_place_of_supply_accepts_official_codes(code: str) -> None:
    checks = {c.rule: c for c in check(_invoice(code))}
    assert checks["place_of_supply_format"].ok
