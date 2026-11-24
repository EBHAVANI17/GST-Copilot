"""Monetary rounding policy for GST amounts (single production implementation).

Two distinct boundaries, deliberately not interchangeable:

1. Invoice/line level: exact to the paisa. `to_paise` quantizes to 2 decimal
   places with ROUND_HALF_UP so a half-paisa ties away from zero.
2. Return level: section 170 CGST Act rounds the amount payable/due to the
   nearest rupee. `to_rupees` implements that.

PRIMARY SOURCE (verified against CBIC CGST Act text, s.170, in force 01.07.2017):
"The amount of tax, interest, penalty, fine or any other sum payable, and the
amount of refund or any other sum due, under the provisions of this Act shall be
rounded off to the nearest rupee and, for this purpose, where such amount
contains a part of a rupee consisting of paise, then, if such part is fifty paise
or more, it shall be increased to one rupee and if such part is less than fifty
paise it shall be ignored."

SCOPE BOUNDARY: s.170 applies to sums payable/due under the Act, i.e. the
aggregate values declared in a return. It is NOT a licence to round individual
invoice amounts, which must stay exact so reconciliation and traceability are
not corrupted. Rounding is therefore applied only at the Table 4 row aggregate.

Each tax head (IGST, CGST, SGST, cess) is a separate declared amount and is
rounded separately; rounding the grand total instead would not match the form.
"""

from decimal import ROUND_HALF_UP, Decimal

PAISA = Decimal("0.01")
RUPEE = Decimal("1")
HALF_RUPEE = Decimal("0.50")


def to_paise(amount: Decimal) -> Decimal:
    """Quantize to 2 decimal places, half away from zero. Keeps invoice math exact."""
    return amount.quantize(PAISA, rounding=ROUND_HALF_UP)


def to_rupees(amount: Decimal) -> Decimal:
    """Section 170: nearest rupee, 50 paise or more increased to one rupee.

    ROUND_HALF_UP ties away from zero, so a reversal of -100.50 becomes -101,
    mirroring +100.50 -> +101. The statute speaks of the "part of a rupee
    consisting of paise" without signing it, so the magnitude rule is applied
    symmetrically to negative (reversal/refund) amounts.
    """
    return amount.quantize(RUPEE, rounding=ROUND_HALF_UP)
