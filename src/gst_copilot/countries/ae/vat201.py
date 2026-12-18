"""UAE VAT return, form VAT 201 (ADR 0041).

Outputs (boxes 1 to 8) come from the sales register, inputs (boxes 9 to 11) from the
purchase register. Box 14 is the VAT payable, or the excess credit when negative.

Penalties for a late return or late payment are shown as estimates with the rules they
assume (Cabinet Decision 129 of 2025, in force from 14 April 2026, as commonly reported):
AED 1,000 for the first late return and AED 2,000 for a repeat within 24 months; and on
unpaid tax 14% a year, charged monthly from the day after the due date. Check them on
EmaraTax: this repository cannot verify the decision text.
"""

import csv
import io
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

ZERO = Decimal("0.00")
RATE = Decimal("0.05")
EMIRATES = {
    "AD": "Abu Dhabi",
    "DU": "Dubai",
    "SH": "Sharjah",
    "AJ": "Ajman",
    "UQ": "Umm Al Quwain",
    "RK": "Ras Al Khaimah",
    "FU": "Fujairah",
}
BOX1 = {"AD": "1a", "DU": "1b", "SH": "1c", "AJ": "1d", "UQ": "1e", "RK": "1f", "FU": "1g"}
SALES_TYPES = ("standard", "zero_rated", "exempt", "out_of_scope")
PURCHASE_TYPES = ("standard", "reverse_charge", "import")
LATE_RETURN_PENALTY = {"first": Decimal("1000"), "repeat": Decimal("2000")}
LATE_PAYMENT_RATE_PA = Decimal("14")
ASSUMPTIONS = [
    "VAT at 5%. Standard-rated sales are reported by the emirate of the supplier's "
    "establishment that made the supply (boxes 1a to 1g).",
    "Reverse charge (box 3) covers imported services and goods bought under the reverse "
    "charge; imports cleared through UAE customs go in box 6. Both are recovered in box 10 "
    "where the purchase is marked recoverable.",
    "Tourist refunds (box 2), adjustments to imports (box 7) and profit-margin sales are "
    "not covered and are reported as zero.",
    "Late return: AED 1,000, or AED 2,000 for a repeat within 24 months. Late payment: 14% a "
    "year on the unpaid tax, charged for each month or part month (Cabinet Decision 129 of "
    "2025 as reported). Check on EmaraTax.",
    "Quarterly tax periods are taken to end in Mar, Jun, Sep and Dec.",
]
DISCLAIMER = (
    "GST Copilot prepares the VAT 201 from your registers. Check the figures against your "
    "books before approving: the return is the registrant's declaration to the FTA."
)


def _r(x: Decimal) -> Decimal:
    return x.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _money(v: str, where: str, col: str) -> Decimal:
    try:
        return Decimal((v or "0").replace(",", "").strip() or "0")
    except InvalidOperation:
        raise ValueError(f"{where}: {col} {v!r} is not a number.") from None


def _date(v: str, where: str) -> date:
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(v.strip(), fmt).date()
        except ValueError:
            continue
    raise ValueError(f"{where}: date {v!r} must be YYYY-MM-DD or DD-MM-YYYY.")


@dataclass
class Line:
    doc_no: str
    doc_date: date
    party_trn: str
    party_name: str
    kind: str  # a sales or purchase type
    emirate: str  # sales only
    amount: Decimal
    vat: Decimal
    recoverable: bool = True  # purchases only


def _rows(text: str, name: str, required: set[str]) -> list[tuple[str, dict[str, str]]]:
    reader = csv.DictReader(io.StringIO(text))
    cols = {c.strip().lower() for c in reader.fieldnames or []}
    missing = required - cols
    if missing:
        raise ValueError(f"{name}: missing column(s) {', '.join(sorted(missing))}.")
    out = []
    for i, raw in enumerate(reader, start=2):
        row = {(k or "").strip().lower(): (v or "").strip() for k, v in raw.items()}
        if any(row.values()):
            out.append((f"{name} line {i}", row))
    return out


def parse_sales(text: str, name: str = "sales register") -> list[Line]:
    """Columns: doc_no, doc_date, customer_trn, customer_name, emirate, supply_type,
    amount (excluding VAT, negative for a credit note), vat."""
    need = {"doc_no", "doc_date", "emirate", "supply_type", "amount", "vat"}
    lines = []
    for where, row in _rows(text, name, need):
        kind = row["supply_type"].lower().replace("-", "_").replace(" ", "_")
        if kind not in SALES_TYPES:
            raise ValueError(f"{where}: supply_type must be one of {', '.join(SALES_TYPES)}.")
        emirate = row["emirate"].upper()
        if emirate not in EMIRATES:
            raise ValueError(f"{where}: emirate must be one of {', '.join(EMIRATES)}.")
        lines.append(
            Line(row["doc_no"], _date(row["doc_date"], where), row.get("customer_trn", ""),
                 row.get("customer_name", ""), kind, emirate,
                 _money(row["amount"], where, "amount"), _money(row["vat"], where, "vat"))
        )  # fmt: skip
    return lines


def parse_purchases(text: str, name: str = "purchase register") -> list[Line]:
    """Columns: doc_no, doc_date, supplier_trn, supplier_name, purchase_type, amount, vat,
    recoverable (Y or N; N for blocked input tax such as entertainment)."""
    need = {"doc_no", "doc_date", "purchase_type", "amount", "vat"}
    lines = []
    for where, row in _rows(text, name, need):
        kind = row["purchase_type"].lower().replace("-", "_").replace(" ", "_")
        if kind not in PURCHASE_TYPES:
            raise ValueError(f"{where}: purchase_type must be one of {', '.join(PURCHASE_TYPES)}.")
        rec = row.get("recoverable", "Y").upper() not in ("N", "NO", "0", "FALSE")
        lines.append(
            Line(row["doc_no"], _date(row["doc_date"], where), row.get("supplier_trn", ""),
                 row.get("supplier_name", ""), kind, "", _money(row["amount"], where, "amount"),
                 _money(row["vat"], where, "vat"), rec)
        )  # fmt: skip
    return lines


@dataclass
class Box:
    amount: Decimal = ZERO
    vat: Decimal = ZERO

    def add(self, amount: Decimal, vat: Decimal) -> None:
        self.amount += amount
        self.vat += vat

    def as_dict(self) -> dict[str, str]:
        return {"amount": f"{_r(self.amount):.2f}", "vat": f"{_r(self.vat):.2f}"}


@dataclass
class Vat201:
    period: str
    due: date
    filed_on: date
    boxes: dict[str, Box]
    payable: Decimal  # box 14; negative is excess recoverable tax
    days_late: int
    late_return_penalty: Decimal
    late_payment_penalty: Decimal
    warnings: list[str] = field(default_factory=list)

    def summary(self) -> dict[str, Any]:
        return {
            "period": self.period,
            "due_date": self.due.isoformat(),
            "filed_on": self.filed_on.isoformat(),
            "days_late": self.days_late,
            "boxes": {k: v.as_dict() for k, v in self.boxes.items()},
            "box14_payable": f"{_r(self.payable):.2f}",
            "late_return_penalty": f"{self.late_return_penalty:.2f}",
            "late_payment_penalty": f"{_r(self.late_payment_penalty):.2f}",
            "total_payable": f"{_r(max(self.payable, ZERO) + self.late_return_penalty + self.late_payment_penalty):.2f}",  # noqa: E501
            "total_tax": f"{_r(self.boxes['12'].vat):.2f}",
            "currency": "AED",
        }


def months_late(due: date, paid_on: date) -> int:
    """Months, or part months, from the day after the due date."""
    if paid_on <= due:
        return 0
    months = (paid_on.year - due.year) * 12 + (paid_on.month - due.month)
    if paid_on.day > due.day:
        months += 1
    return max(months, 1)


def compute(
    *,
    period: str,
    due: date,
    filed_on: date,
    sales: list[Line],
    purchases: list[Line],
    repeat_late: bool = False,
) -> Vat201:
    keys = [*BOX1.values(), "2", "3", "4", "5", "6", "7", "8", "9", "10", "11", "12", "13"]
    b = {k: Box() for k in keys}
    warnings: list[str] = []
    for ln in sales:
        where = f"Sale {ln.doc_no}"
        if ln.kind == "standard":
            b[BOX1[ln.emirate]].add(ln.amount, ln.vat)
            expected = _r(ln.amount * RATE)
            if abs(expected - ln.vat) > 1:
                warnings.append(f"{where}: VAT {ln.vat} is not 5% of {ln.amount} ({expected}).")
        elif ln.vat:
            warnings.append(f"{where}: {ln.kind.replace('_', ' ')} supply carries VAT {ln.vat}.")
        if ln.kind == "zero_rated":
            b["4"].add(ln.amount, ZERO)
        elif ln.kind == "exempt":
            b["5"].add(ln.amount, ZERO)
        if ln.kind == "standard" and ln.party_trn and ln.party_trn[:3] != "100":
            warnings.append(f"{where}: customer TRN {ln.party_trn} does not look like a UAE TRN.")
    for ln in purchases:
        if ln.kind == "reverse_charge":
            b["3"].add(ln.amount, ln.vat)  # output tax due on the reverse charge
            if ln.recoverable:
                b["10"].add(ln.amount, ln.vat)
        elif ln.kind == "import":
            b["6"].add(ln.amount, ln.vat)
            if ln.recoverable:
                b["10"].add(ln.amount, ln.vat)
        elif ln.recoverable:  # blocked input tax (e.g. entertainment) is left out
            b["9"].add(ln.amount, ln.vat)
        if ln.kind != "standard" and abs(_r(ln.amount * RATE) - ln.vat) > 1:
            warnings.append(f"Purchase {ln.doc_no}: VAT {ln.vat} is not 5% of {ln.amount}.")
    out_rows = [*BOX1.values(), "2", "3", "4", "5", "6", "7"]
    for k in out_rows:
        b["8"].add(b[k].amount, b[k].vat)
    for k in ("9", "10"):
        b["11"].add(b[k].amount, b[k].vat)
    b["12"].vat = b["8"].vat
    b["13"].vat = b["11"].vat
    payable = b["12"].vat - b["13"].vat
    outside = sorted({ln.doc_date.strftime("%Y-%m") for ln in sales + purchases})
    days = max(0, (filed_on - due).days)
    late_return = ZERO
    late_pay = ZERO
    if days:
        late_return = LATE_RETURN_PENALTY["repeat" if repeat_late else "first"]
        if payable > 0:
            late_pay = payable * LATE_PAYMENT_RATE_PA / 100 / 12 * months_late(due, filed_on)
        warnings.append(
            f"Filed {days} day(s) after the due date {due:%d %b %Y}: penalties are estimated."
        )
    if payable < 0:
        warnings.append(
            f"Recoverable tax exceeds tax due by AED {-payable:,.2f}: it is carried forward, "
            "or a refund can be asked for (form VAT 311)."
        )
    if len(outside) > 3:
        warnings.append(f"Documents span {len(outside)} months: check the tax period.")
    return Vat201(period, due, filed_on, b, payable, days, late_return, late_pay, warnings)


def build_json(r: Vat201, trn: str) -> dict[str, Any]:
    """The return box by box, as a record and for upload where an adapter exists."""

    def box(k: str) -> dict[str, float]:
        return {"amount": float(_r(r.boxes[k].amount)), "vat": float(_r(r.boxes[k].vat))}

    return {
        "form": "VAT201",
        "trn": trn,
        "tax_period": r.period,
        "vat_on_sales_and_all_other_outputs": {
            **{f"box_{k}_{EMIRATES[e].lower().replace(' ', '_')}": box(k) for e, k in BOX1.items()},
            "box_2_tourist_refunds": box("2"),
            "box_3_reverse_charge": box("3"),
            "box_4_zero_rated": box("4"),
            "box_5_exempt": box("5"),
            "box_6_goods_imported": box("6"),
            "box_7_import_adjustments": box("7"),
            "box_8_totals": box("8"),
        },
        "vat_on_expenses_and_all_other_inputs": {
            "box_9_standard_rated_expenses": box("9"),
            "box_10_reverse_charge_recoverable": box("10"),
            "box_11_totals": box("11"),
        },
        "net_vat_due": {
            "box_12_total_due": float(_r(r.boxes["12"].vat)),
            "box_13_recoverable": float(_r(r.boxes["13"].vat)),
            "box_14_payable": float(_r(r.payable)),
        },
    }
