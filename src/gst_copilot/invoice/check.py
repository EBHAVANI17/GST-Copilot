"""Check one invoice: required fields, GSTINs, total and tax type (ADR 0023).

Every rule gives a Check, passed or not, so the answer shows what was checked as well
as what failed. A rule that is not yet verified against the official law text says so
(verified=False); its result is a hint, not a finding.
"""

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from gst_copilot.recon.gstin import is_valid, state_code
from gst_copilot.recon.models import ZERO

_STATE = re.compile(r"^[0-9]{2}$")


@dataclass(frozen=True)
class InvoiceIn:
    supplier_gstin: str
    invoice_no: str
    invoice_date: date
    place_of_supply: str  # 2-digit state code, as in the GSTIN
    taxable_value: Decimal
    invoice_total: Decimal
    igst: Decimal = ZERO
    cgst: Decimal = ZERO
    sgst: Decimal = ZERO
    recipient_gstin: str | None = None  # absent for a sale to an unregistered buyer
    hsn: str | None = None  # HSN (goods) or SAC (services) code, for the firm's rate list


@dataclass(frozen=True)
class ExpectedRate:
    """The rate the firm's own list gives for the invoice's HSN/SAC on its date."""

    code: str  # the list entry that matched (may be a prefix of the invoice's code)
    rate: Decimal  # total GST %, IGST or CGST + SGST
    source: str | None = None


# Total GST rates (IGST, or CGST + SGST) in use. UNVERIFIED - owner to check against the
# rate notifications (ADR 0031): the standard slabs plus the special rates for precious
# stones, metals, construction and some services. 40% exists from 22 September 2025.
_BASE_RATES = (
    "0.1",
    "0.25",
    "1",
    "1.5",
    "3",
    "5",
    "6",
    "7.5",
    "12",
    "18",
    "28",
)
RATE_SLABS: list[tuple[date, tuple[Decimal, ...]]] = [
    (date(2017, 7, 1), tuple(Decimal(r) for r in _BASE_RATES)),
    (date(2025, 9, 22), tuple(Decimal(r) for r in (*_BASE_RATES, "40"))),
]


def slabs_on(day: date) -> tuple[Decimal, ...]:
    current = RATE_SLABS[0][1]
    for start, rates in RATE_SLABS:
        if day >= start:
            current = rates
    return current


@dataclass(frozen=True)
class Check:
    rule: str
    ok: bool
    message: str
    verified: bool = True  # False: the rule itself still needs the owner's check


def check(
    inv: InvoiceIn, tolerance: Decimal = Decimal("1.00"), expected: ExpectedRate | None = None
) -> list[Check]:
    checks = [_required(inv), _gstin("supplier_gstin", inv.supplier_gstin)]
    if inv.recipient_gstin:
        checks.append(_gstin("recipient_gstin", inv.recipient_gstin))
    pos_ok = bool(_STATE.match(inv.place_of_supply.strip()))
    checks.append(
        Check(
            "place_of_supply_format",
            pos_ok,
            "two-digit state code"
            if pos_ok
            else f"place of supply {inv.place_of_supply!r} is not a two-digit state code",
        )
    )
    checks.append(_total(inv, tolerance))
    # No tax on the invoice (e.g. exempt goods): nothing to say about its type.
    if pos_ok and is_valid(inv.supplier_gstin) and inv.igst + inv.cgst + inv.sgst > 0:
        checks.append(_tax_type(inv))
    tax = inv.igst + inv.cgst + inv.sgst
    if inv.taxable_value > 0 and tax > 0:
        checks.append(_rate_slab(inv, tax, tolerance))
    if expected is not None and inv.taxable_value > 0:
        checks.append(_rate_expected(inv, tax, tolerance, expected))
    if inv.cgst > 0 or inv.sgst > 0:
        checks.append(_cgst_equals_sgst(inv, tolerance))
    return checks


def _pct(value: Decimal) -> str:
    return f"{value.normalize():f}%"


def _rate_slab(inv: InvoiceIn, tax: Decimal, tolerance: Decimal) -> Check:
    """Is the tax some GST rate x taxable value? Catches typos and wrong-rate invoices.

    An invoice with lines at different rates has a blended rate, so a miss is a hint.
    """
    effective = tax / inv.taxable_value * 100
    nearest = min(slabs_on(inv.invoice_date), key=lambda r: abs(r - effective))
    expected_tax = (inv.taxable_value * nearest / 100).quantize(Decimal("0.01"))
    if abs(tax - expected_tax) <= tolerance:
        return Check(
            "rate_slab", True, f"tax is {_pct(nearest)} of the taxable value", verified=False
        )
    return Check(
        "rate_slab",
        False,
        f"tax is {effective:.2f}% of the taxable value, not a GST rate in use on "
        f"{inv.invoice_date:%d-%m-%Y} (nearest {_pct(nearest)}: tax would be "
        f"{expected_tax:.2f}). Check the rate, or lines at different rates.",
        verified=False,
    )


def _rate_expected(
    inv: InvoiceIn, tax: Decimal, tolerance: Decimal, expected: ExpectedRate
) -> Check:
    want = (inv.taxable_value * expected.rate / 100).quantize(Decimal("0.01"))
    src = f" ({expected.source})" if expected.source else ""
    if abs(tax - want) <= tolerance:
        return Check(
            "rate_hsn", True, f"tax matches {_pct(expected.rate)} for HSN/SAC {expected.code}{src}"
        )
    return Check(
        "rate_hsn",
        False,
        f"your rate list has {_pct(expected.rate)} for HSN/SAC {expected.code}{src}: tax "
        f"should be {want:.2f}, invoice has {tax:.2f} (difference {tax - want:+.2f})",
    )


def _cgst_equals_sgst(inv: InvoiceIn, tolerance: Decimal) -> Check:
    # CGST and SGST/UTGST are each half of the rate, so they are equal on an invoice.
    if abs(inv.cgst - inv.sgst) <= tolerance:
        return Check("cgst_equals_sgst", True, "CGST and SGST are equal")
    return Check(
        "cgst_equals_sgst",
        False,
        f"CGST {inv.cgst:.2f} and SGST {inv.sgst:.2f} differ; each should be half the tax",
    )


def _required(inv: InvoiceIn) -> Check:
    blank = [
        name
        for name in ("supplier_gstin", "invoice_no", "place_of_supply")
        if not getattr(inv, name).strip()
    ]
    if blank:
        return Check("required_fields", False, f"missing: {', '.join(blank)}")
    return Check("required_fields", True, "all present")


def _gstin(rule: str, gstin: str) -> Check:
    if is_valid(gstin):
        return Check(rule, True, "valid format and check character")
    return Check(rule, False, f"{gstin!r}: wrong format or check character")


def _total(inv: InvoiceIn, tolerance: Decimal) -> Check:
    expected = inv.taxable_value + inv.igst + inv.cgst + inv.sgst
    diff = inv.invoice_total - expected
    if abs(diff) <= tolerance:
        return Check("total", True, f"total {inv.invoice_total:.2f} = taxable value + tax")
    return Check(
        "total",
        False,
        f"total {inv.invoice_total:.2f}, taxable value + tax {expected:.2f} "
        f"(difference {diff:+.2f})",
    )


def _tax_type(inv: InvoiceIn) -> Check:
    # UNVERIFIED - owner to check against the IGST Act (ADR 0023): supplier state other
    # than the place of supply -> IGST only; the same state -> CGST + SGST only. There
    # may be exceptions (for example supplies to SEZ units); none is implemented here.
    inter = state_code(inv.supplier_gstin.strip().upper()) != inv.place_of_supply.strip()
    has_igst = inv.igst > 0
    has_split = inv.cgst > 0 or inv.sgst > 0
    if inter:
        ok = has_igst and not has_split
        want = "IGST only (supplier state differs from place of supply)"
    else:
        ok = has_split and not has_igst
        want = "CGST + SGST only (supplier state is the place of supply)"
    found = " + ".join(
        n for n, v in (("IGST", inv.igst), ("CGST", inv.cgst), ("SGST", inv.sgst)) if v > 0
    )
    message = want if ok else f"expected {want}; invoice has {found or 'no tax'}"
    return Check("tax_type", ok, message, verified=False)
