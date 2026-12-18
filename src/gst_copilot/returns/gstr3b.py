"""GSTR-3B in full: liability, ITC, set-off, cash payable, interest and late fee (ADR 0040).

- Table 3.1 and 3.2 come from the sales register (ADR 0033).
- Table 4 comes from the purchase register reconciled with GSTR-2B (ADR 0027), or from
  figures the firm types in. Tax paid under reverse charge (3.1(d)) is paid in cash and
  its credit is taken in 4(A)(3) of the same return.
- Set-off follows section 49(5), section 49A and rule 88A of the CGST Act and Rules: IGST
  credit first against IGST, and the rest of it against CGST and SGST before any CGST or
  SGST credit is used; CGST credit against CGST, then IGST, never SGST; SGST credit
  against SGST, then IGST once CGST credit is used up; cess against cess only.
- Interest (section 50) is 18% a year on tax paid in cash after the due date. The late
  fee (section 47) runs per day, capped by turnover, as notified in 2021.

The rates and caps are parameters, listed as assumptions with every result, because this
repository cannot check them against the current notifications.
"""

from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

ZERO = Decimal("0.00")
HEADS = ("igst", "cgst", "sgst", "cess")
INTEREST_RATE = Decimal("18")  # % a year, section 50(1)
LATE_FEE_PER_DAY = {"normal": Decimal("50"), "nil": Decimal("20")}  # CGST + SGST together
LATE_FEE_CAP = {  # by aggregate turnover in the previous year, CGST + SGST together
    "nil": Decimal("500"),
    "upto_1_5cr": Decimal("2000"),
    "1_5cr_to_5cr": Decimal("5000"),
    "above_5cr": Decimal("10000"),
}
ASSUMPTIONS = [
    "Set-off order of section 49(5), section 49A and rule 88A; the portal lets you choose "
    "other orders where the law allows, which can change the split but not the cash total.",
    "Interest at 18% a year on tax paid in cash, counted in days after the due date.",
    "Late fee of Rs 50 a day (Rs 20 for a nil return), capped at Rs 2,000, 5,000 or 10,000 "
    "by turnover (Rs 500 for nil), as notified in 2021.",
    "Tax on inward reverse-charge supplies is paid in cash and its credit taken in 4(A)(3) "
    "of the same return.",
    "JSON layout of the GSTN GSTR-3B schema as we know it; check the first upload.",
]


def _r(x: Decimal) -> Decimal:
    return x.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


@dataclass
class Tax:
    igst: Decimal = ZERO
    cgst: Decimal = ZERO
    sgst: Decimal = ZERO
    cess: Decimal = ZERO

    @classmethod
    def of(cls, d: dict[str, Any] | None) -> "Tax":
        d = d or {}
        return cls(*(Decimal(str(d.get(h) or 0)) for h in HEADS))

    def get(self, h: str) -> Decimal:
        return getattr(self, h)  # type: ignore[no-any-return]

    def __add__(self, o: "Tax") -> "Tax":
        return Tax(*(self.get(h) + o.get(h) for h in HEADS))

    def __sub__(self, o: "Tax") -> "Tax":
        return Tax(*(self.get(h) - o.get(h) for h in HEADS))

    @property
    def total(self) -> Decimal:
        return sum((self.get(h) for h in HEADS), ZERO)

    def as_dict(self) -> dict[str, str]:
        return {h: f"{_r(self.get(h)):.2f}" for h in HEADS}


@dataclass
class SetOff:
    """How each credit paid each liability, and what is left to pay in cash."""

    used: dict[str, dict[str, Decimal]]  # used[credit_head][liability_head]
    cash: Tax
    closing_credit: Tax

    def as_dict(self) -> dict[str, Any]:
        return {
            "used": {c: {lh: f"{v:.2f}" for lh, v in row.items()} for c, row in self.used.items()},
            "cash": self.cash.as_dict(),
            "closing_credit": self.closing_credit.as_dict(),
        }


def set_off(liability: Tax, credit: Tax) -> SetOff:
    """Pay `liability` from `credit` in the order the law sets, keeping cash lowest."""
    if any(liability.get(h) < 0 or credit.get(h) < 0 for h in HEADS):
        raise ValueError("Liability and credit must not be negative.")
    left = {h: liability.get(h) for h in HEADS}
    cr = {h: credit.get(h) for h in HEADS}
    used = {c: {lh: ZERO for lh in HEADS} for c in HEADS}

    def pay(c: str, lh: str, amount: Decimal) -> None:
        amount = min(amount, cr[c], left[lh])
        if amount > 0:
            used[c][lh] += amount
            cr[c] -= amount
            left[lh] -= amount

    # 1. IGST credit against IGST.
    pay("igst", "igst", left["igst"])
    # 2. The rest of the IGST credit against CGST and SGST, before their own credits
    #    (section 49A, rule 88A). Cover the head its own credit cannot cover first.
    short_c = max(ZERO, left["cgst"] - cr["cgst"])
    short_s = max(ZERO, left["sgst"] - cr["sgst"])
    pay("igst", "cgst", short_c)
    pay("igst", "sgst", short_s)
    pay("igst", "cgst", left["cgst"])
    pay("igst", "sgst", left["sgst"])
    # 3. CGST and SGST credit against their own head.
    pay("cgst", "cgst", left["cgst"])
    pay("sgst", "sgst", left["sgst"])
    # 4. IGST still due: CGST credit first, then SGST credit (section 49(5)(b) and (d)).
    pay("cgst", "igst", left["igst"])
    pay("sgst", "igst", left["igst"])
    # 5. Cess against cess only.
    pay("cess", "cess", left["cess"])
    return SetOff(
        used=used, cash=Tax(*(left[h] for h in HEADS)), closing_credit=Tax(*(cr[h] for h in HEADS))
    )


def interest(cash_tax: Decimal, due: date, paid_on: date) -> tuple[int, Decimal]:
    """Days late and interest under section 50(1) on tax paid in cash."""
    days = max(0, (paid_on - due).days)
    return days, _r(cash_tax * INTEREST_RATE / 100 * days / 365)


def late_fee(due: date, filed_on: date, turnover_band: str, nil_return: bool) -> tuple[int, Tax]:
    """Days late and the late fee, split equally between CGST and SGST."""
    days = max(0, (filed_on - due).days)
    kind = "nil" if nil_return else "normal"
    cap = LATE_FEE_CAP["nil" if nil_return else turnover_band]
    fee = min(LATE_FEE_PER_DAY[kind] * days, cap)
    half = _r(fee / 2)
    return days, Tax(cgst=half, sgst=half)


@dataclass
class Gstr3b:
    period: str
    due: date
    filed_on: date
    outward: Tax  # 3.1(a) + 3.1(b): paid from credit or cash
    rcm: Tax  # 3.1(d): paid in cash only
    itc: dict[str, Tax]  # 4(A)(3), 4(A)(5), 4(B)(1), 4(B)(2), 4(C), 4(D)(1), 4(D)(2)
    opening_credit: Tax
    setoff: SetOff
    cash_total: Tax  # setoff.cash + rcm
    days_late: int
    interest: Tax
    late_fee: Tax
    payable: Tax  # cash tax + interest + late fee
    warnings: list[str] = field(default_factory=list)

    def summary(self) -> dict[str, Any]:
        return {
            "period": self.period,
            "due_date": self.due.isoformat(),
            "filed_on": self.filed_on.isoformat(),
            "days_late": self.days_late,
            "outward_liability": self.outward.as_dict(),
            "reverse_charge_liability": self.rcm.as_dict(),
            "itc": {k: v.as_dict() for k, v in self.itc.items()},
            "opening_credit": self.opening_credit.as_dict(),
            "credit_available": (self.itc["4(C)"] + self.opening_credit).as_dict(),
            "setoff": self.setoff.as_dict(),
            "cash_tax": self.cash_total.as_dict(),
            "interest": self.interest.as_dict(),
            "late_fee": self.late_fee.as_dict(),
            "payable": self.payable.as_dict(),
            "total_payable": f"{_r(self.payable.total):.2f}",
            "total_tax": f"{_r(self.outward.total + self.rcm.total):.2f}",
        }


def compute(
    *,
    period: str,
    due: date,
    filed_on: date,
    table_3_1: dict[str, dict[str, str]],
    table4: dict[str, Tax],
    rcm: Tax,
    opening_credit: Tax,
    turnover_band: str = "upto_1_5cr",
) -> Gstr3b:
    a = Tax.of(table_3_1["a_outward_taxable"])
    b = Tax.of(table_3_1["b_zero_rated"])
    outward = a + b
    itc = {k: table4.get(k, Tax()) for k in ("4(A)(5)", "4(B)(1)", "4(B)(2)", "4(D)(1)", "4(D)(2)")}
    itc["4(A)(3)"] = rcm
    itc["4(C)"] = itc["4(A)(3)"] + itc["4(A)(5)"] - itc["4(B)(1)"] - itc["4(B)(2)"]
    warnings = []
    if any(itc["4(C)"].get(h) < 0 for h in HEADS):
        warnings.append("Net ITC in 4(C) is negative in a head: reversals exceed the credit.")
    credit = itc["4(C)"] + opening_credit
    credit = Tax(*(max(ZERO, credit.get(h)) for h in HEADS))
    so = set_off(outward, credit)
    cash = so.cash + rcm
    nil = outward.total == 0 and rcm.total == 0 and itc["4(A)(5)"].total == 0
    days, _ = interest(ZERO, due, filed_on)
    intr = Tax(*(interest(cash.get(h), due, filed_on)[1] for h in HEADS))
    _, fee = late_fee(due, filed_on, turnover_band, nil)
    if days:
        warnings.append(
            f"Filed {days} day(s) after the due date {due:%d %b %Y}: interest and late fee added."
        )
    return Gstr3b(
        period=period,
        due=due,
        filed_on=filed_on,
        outward=outward,
        rcm=rcm,
        itc=itc,
        opening_credit=opening_credit,
        setoff=so,
        cash_total=cash,
        days_late=days,
        interest=intr,
        late_fee=fee,
        payable=cash + intr + fee,
        warnings=warnings,
    )


def _amt(x: Decimal) -> float:
    return float(_r(x))


def _heads(t: Tax, *, txval: Decimal | None = None) -> dict[str, float]:
    d: dict[str, float] = {}
    if txval is not None:
        d["txval"] = _amt(txval)
    d.update(
        {"iamt": _amt(t.igst), "camt": _amt(t.cgst), "samt": _amt(t.sgst), "csamt": _amt(t.cess)}
    )
    return d


def build_json(
    r: Gstr3b,
    gstin: str,
    table_3_1: dict[str, dict[str, str]],
    table_3_2: list[dict[str, str]],
) -> dict[str, Any]:
    """The GSTR-3B in the GSTN JSON layout."""
    from gst_copilot.returns.portal_json import return_period

    def row(key: str) -> dict[str, float]:
        d = table_3_1[key]
        return _heads(Tax.of(d), txval=Decimal(str(d.get("taxable_value") or 0)))

    nil = Decimal(str(table_3_1["c_nil_exempt"]["taxable_value"]))
    non_gst = Decimal(str(table_3_1["e_non_gst"]["taxable_value"]))
    rcm_val = {"txval": 0.0, **_heads(r.rcm)}
    itc = r.itc
    return {
        "gstin": gstin,
        "ret_period": return_period(r.period),
        "sup_details": {
            "osup_det": row("a_outward_taxable"),
            "osup_zero": row("b_zero_rated"),
            "osup_nil_exmp": {"txval": _amt(nil)},
            "isup_rev": rcm_val,
            "osup_nongst": {"txval": _amt(non_gst)},
        },
        "inter_sup": {
            "unreg_details": [
                {
                    "pos": x["place_of_supply"],
                    "txval": _amt(Decimal(x["taxable_value"])),
                    "iamt": _amt(Decimal(x["igst"])),
                }
                for x in table_3_2
            ],  # fmt: skip
            "comp_details": [],
            "uin_details": [],
        },
        "itc_elg": {
            "itc_avl": [
                {"ty": "IMPG", **_heads(Tax())},
                {"ty": "IMPS", **_heads(Tax())},
                {"ty": "ISRC", **_heads(itc["4(A)(3)"])},
                {"ty": "ISD", **_heads(Tax())},
                {"ty": "OTH", **_heads(itc["4(A)(5)"])},
            ],
            "itc_rev": [
                {"ty": "RUL", **_heads(itc["4(B)(1)"])},
                {"ty": "OTH", **_heads(itc["4(B)(2)"])},
            ],
            "itc_net": _heads(itc["4(C)"]),
            "itc_inelg": [
                {"ty": "RUL", **_heads(itc["4(D)(1)"])},
                {"ty": "OTH", **_heads(itc["4(D)(2)"])},
            ],
        },
        "inward_sup": {
            "isup_details": [
                {"ty": "GST", "inter": 0.0, "intra": 0.0},
                {"ty": "NONGST", "inter": 0.0, "intra": 0.0},
            ]
        },
        "intr_ltfee": {"intr_details": _heads(r.interest)},
    }
