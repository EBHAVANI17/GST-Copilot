"""Quarterly TDS statement on payments to residents other than salary: Form 140 under the
Income-tax Act, 2025 (it replaces Form 26Q from tax year 2026-27). ADR 0043.

From the deductee register it checks each payment and works out:
- the TDS that should have been deducted at the rate for its nature of payment, and the
  higher rate (20%) where the deductee's PAN is missing or not valid;
- interest at 1% a month for TDS not deducted or short deducted, and 1.5% a month for TDS
  deducted but deposited late; a part month counts as a month, months are calendar
  months from the date of payment or deduction;
- the fee for a late statement, Rs 200 a day, at most the TDS in the statement.

The rates, the codes and the interest rules are a built-in table taken from the
provisions carried over into section 393 as commonly published. They are listed as
assumptions with every statement: check them against the Act and Rules in force.
"""

import csv
import io
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, ROUND_UP, Decimal, InvalidOperation
from typing import Any

from gst_copilot.tds.ids import clean, is_pan, pan_holder

ZERO = Decimal("0.00")
NO_PAN_RATE = Decimal("20")
FEE_PER_DAY = Decimal("200")


@dataclass(frozen=True)
class Nature:
    code: str
    old_section: str
    label: str
    rate: Decimal  # % with a valid PAN
    rate_company: Decimal | None = None  # where companies and firms pay a different rate


NATURES: dict[str, Nature] = {
    n.code: n
    for n in [
        Nature("CONTRACT", "194C", "Payments to contractors", Decimal("1"), Decimal("2")),
        Nature("PROF_FEES", "194J(b)", "Fees for professional services", Decimal("10")),
        Nature("TECH_FEES", "194J(a)", "Fees for technical services", Decimal("2")),
        Nature("RENT_BUILDING", "194-I(b)", "Rent of land, building or furniture", Decimal("10")),
        Nature("RENT_PLANT", "194-I(a)", "Rent of plant and machinery", Decimal("2")),
        Nature("COMMISSION", "194H", "Commission or brokerage", Decimal("2")),
        Nature("INTEREST", "194A", "Interest other than on securities", Decimal("10")),
        Nature("PURCHASE_GOODS", "194Q", "Purchase of goods", Decimal("0.1")),
    ]
}
QUARTER_DUE = {6: (7, 31), 9: (10, 31), 12: (1, 31), 3: (5, 31)}  # quarter end -> due
ASSUMPTIONS = [
    "Form 140 replaces Form 26Q from tax year 2026-27 (Q1 April-June 2026); quarters "
    "before that use Form 26Q. TDS provisions sit in section 393 of the Income-tax Act, 2025.",
    "Rates: contractors 1% (individual or HUF) or 2%; professional fees 10%; technical fees "
    "2%; rent of buildings 10%, of plant 2%; commission 2%; interest 10%; purchase of goods "
    "0.1%. Thresholds are not checked: every row is treated as liable.",
    "No PAN or an invalid PAN: 20%, or the normal rate if higher.",
    "Interest: 1% a month on TDS not deducted or short deducted, from the payment date; "
    "1.5% a month on TDS deducted but deposited after the 7th of the next month (30 April "
    "for March), from the date of deduction. A part of a calendar month counts as a month.",
    "Late statement: Rs 200 a day after the due date, at most the TDS in the statement.",
    "PAN-Aadhaar linking (inoperative PANs) is not checked: verify PANs on the portal.",
]
DISCLAIMER = (
    "GST Copilot checks the deductee register and prepares the statement summary. Check it "
    "against your books and challans before approving: the statement is the deductor's."
)


def _r(x: Decimal) -> Decimal:
    return x.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _date(v: str, where: str) -> date:
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(v.strip(), fmt).date()
        except ValueError:
            continue
    raise ValueError(f"{where}: date {v!r} must be YYYY-MM-DD or DD-MM-YYYY.")


def _money(v: str, where: str, col: str) -> Decimal:
    try:
        return Decimal((v or "0").replace(",", "").strip() or "0")
    except InvalidOperation:
        raise ValueError(f"{where}: {col} {v!r} is not a number.") from None


@dataclass
class Row:
    line: int
    pan: str
    name: str
    nature: str
    paid_on: date
    amount: Decimal
    deducted: Decimal
    deducted_on: date | None
    deposited_on: date | None
    challan: str


def parse_register(text: str, name: str = "deductee register") -> list[Row]:
    """Columns: deductee_pan, deductee_name, nature (a code from NATURES), payment_date,
    amount, tds_deducted, deduction_date, deposit_date, challan_no."""
    reader = csv.DictReader(io.StringIO(text))
    cols = {c.strip().lower() for c in reader.fieldnames or []}
    need = {"deductee_name", "nature", "payment_date", "amount", "tds_deducted"}
    if missing := need - cols:
        raise ValueError(f"{name}: missing column(s) {', '.join(sorted(missing))}.")
    rows = []
    for i, raw in enumerate(reader, start=2):
        r = {(k or "").strip().lower(): (v or "").strip() for k, v in raw.items()}
        if not any(r.values()):
            continue
        where = f"{name} line {i}"
        nature = r["nature"].upper().replace(" ", "_")
        if nature not in NATURES:
            raise ValueError(f"{where}: nature must be one of {', '.join(NATURES)}.")
        rows.append(
            Row(
                line=i,
                pan=clean(r.get("deductee_pan")),
                name=r["deductee_name"],
                nature=nature,
                paid_on=_date(r["payment_date"], where),
                amount=_money(r["amount"], where, "amount"),
                deducted=_money(r["tds_deducted"], where, "tds_deducted"),
                deducted_on=_date(r["deduction_date"], where) if r.get("deduction_date") else None,
                deposited_on=_date(r["deposit_date"], where) if r.get("deposit_date") else None,
                challan=r.get("challan_no", ""),
            )
        )
    return rows


def calendar_months(start: date, end: date) -> int:
    """Calendar months touched from start to end, both counted: 25 Apr to 8 May is 2."""
    if end <= start:
        return 0
    return (end.year - start.year) * 12 + (end.month - start.month) + 1


def deposit_due(deducted_on: date) -> date:
    """7th of the next month; deductions made in March by 30 April."""
    if deducted_on.month == 3:
        return date(deducted_on.year, 4, 30)
    y, m = (
        (deducted_on.year + 1, 1)
        if deducted_on.month == 12
        else (deducted_on.year, deducted_on.month + 1)
    )
    return date(y, m, 7)


def quarter_of(period: str) -> tuple[date, date, date]:
    """'2026-12' (last month of the quarter) -> (first day, last day, statement due date)."""
    y, m = int(period[:4]), int(period[5:])
    if m not in QUARTER_DUE:
        raise ValueError("Give the last month of a quarter: Jun, Sep, Dec or Mar.")
    start = date(y, m - 2, 1)
    end = (date(y + 1, 1, 1) if m == 12 else date(y, m + 1, 1)) - timedelta(days=1)
    dm, dd = QUARTER_DUE[m]
    return start, end, date(y + 1 if m == 12 else y, dm, dd)


def financial_year(period: str) -> str:
    y, m = int(period[:4]), int(period[5:])
    fy = y if m >= 4 else y - 1
    return f"{fy}-{(fy + 1) % 100:02d}"


@dataclass
class Issue:
    line: int
    deductee: str
    issue: str
    amount: Decimal  # shortfall or late amount
    interest: Decimal


@dataclass
class Statement:
    period: str
    due: date
    filed_on: date
    by_nature: dict[str, dict[str, Decimal | int]]
    deductees: int
    exceptions: list[Issue]
    short_deduction: Decimal
    interest_short: Decimal
    interest_late: Decimal
    undeposited: Decimal
    late_fee: Decimal
    warnings: list[str] = field(default_factory=list)

    @property
    def total_tds(self) -> Decimal:
        return sum((Decimal(v["tds"]) for v in self.by_nature.values()), ZERO)

    def summary(self) -> dict[str, Any]:
        payable = self.short_deduction + self.interest_short + self.interest_late + self.late_fee
        return {
            "period": self.period,
            "financial_year": financial_year(self.period),
            "quarter": f"Q{((int(self.period[5:]) - 4) % 12) // 3 + 1}",
            "due_date": self.due.isoformat(),
            "filed_on": self.filed_on.isoformat(),
            "days_late": max(0, (self.filed_on - self.due).days),
            "deductees": self.deductees,
            "rows": sum(int(v["rows"]) for v in self.by_nature.values()),
            "by_nature": {
                k: {
                    "label": NATURES[k].label,
                    "old_section": NATURES[k].old_section,
                    "rows": int(v["rows"]),
                    "amount": f"{_r(Decimal(v['amount'])):.2f}",
                    "tds": f"{_r(Decimal(v['tds'])):.2f}",
                    "expected": f"{_r(Decimal(v['expected'])):.2f}",
                }
                for k, v in sorted(self.by_nature.items())
            },
            "exceptions": [
                {
                    "line": e.line,
                    "deductee": e.deductee,
                    "issue": e.issue,
                    "amount": f"{_r(e.amount):.2f}",
                    "interest": f"{_r(e.interest):.2f}",
                }
                for e in self.exceptions
            ],  # fmt: skip
            "total_tds": f"{_r(self.total_tds):.2f}",
            "total_tax": f"{_r(self.total_tds):.2f}",
            "short_deduction": f"{_r(self.short_deduction):.2f}",
            "interest_short_deduction": f"{_r(self.interest_short):.2f}",
            "interest_late_deposit": f"{_r(self.interest_late):.2f}",
            "not_deposited": f"{_r(self.undeposited):.2f}",
            "late_fee": f"{_r(self.late_fee):.2f}",
            "total_payable": f"{_r(payable + self.undeposited):.2f}",
        }


def _round_rupee(x: Decimal) -> Decimal:
    return x.quantize(Decimal("1"), rounding=ROUND_UP) if x > 0 else ZERO


def compute(period: str, rows: list[Row], filed_on: date) -> Statement:
    start, end, due = quarter_of(period)
    by: dict[str, dict[str, Decimal | int]] = defaultdict(
        lambda: {"rows": 0, "amount": ZERO, "tds": ZERO, "expected": ZERO}
    )
    exc: list[Issue] = []
    warnings: list[str] = []
    short_total = int_short = int_late = undeposited = ZERO
    outside = 0
    for r in rows:
        n = NATURES[r.nature]
        who = f"{r.name} ({r.pan or 'no PAN'})"
        if not (start <= r.paid_on <= end):
            outside += 1
        rate = n.rate
        if n.rate_company is not None and r.pan and pan_holder(r.pan) not in ("individual", "HUF"):
            rate = n.rate_company
        if not is_pan(r.pan):
            rate = max(rate, NO_PAN_RATE)
            exc.append(
                Issue(r.line, who, f"PAN missing or invalid: {NO_PAN_RATE}% applies", ZERO, ZERO)
            )
        expected = _r(r.amount * rate / 100)
        b = by[r.nature]
        b["rows"] = int(b["rows"]) + 1
        b["amount"] = Decimal(b["amount"]) + r.amount
        b["tds"] = Decimal(b["tds"]) + r.deducted
        b["expected"] = Decimal(b["expected"]) + expected
        short = expected - r.deducted
        if short > 1:
            until = (
                r.deducted_on
                if (r.deducted and r.deducted_on and r.deducted_on > r.paid_on)
                else filed_on
            )
            months = calendar_months(r.paid_on, until)
            interest = _round_rupee(short * Decimal("0.01") * months)
            short_total += short
            int_short += interest
            exc.append(
                Issue(
                    r.line,
                    who,
                    f"Short deducted at {rate}% ({months} month(s) interest at 1%)",
                    short,
                    interest,
                )
            )
        if r.deducted > 0:
            ded_on = r.deducted_on or r.paid_on
            if r.deposited_on is None:
                undeposited += r.deducted
                months = calendar_months(ded_on, filed_on)
                interest = _round_rupee(r.deducted * Decimal("0.015") * months)
                int_late += interest
                exc.append(Issue(r.line, who, "Deducted but not deposited", r.deducted, interest))
            elif r.deposited_on > deposit_due(ded_on):
                months = calendar_months(ded_on, r.deposited_on)
                interest = _round_rupee(r.deducted * Decimal("0.015") * months)
                int_late += interest
                exc.append(
                    Issue(
                        r.line,
                        who,
                        f"Deposited {r.deposited_on:%d %b %Y}, due "
                        f"{deposit_due(ded_on):%d %b %Y} ({months} month(s) at 1.5%)",
                        r.deducted,
                        interest,
                    )
                )
    days = max(0, (filed_on - due).days)
    total_tds = sum((Decimal(v["tds"]) for v in by.values()), ZERO)
    fee = min(FEE_PER_DAY * days, total_tds) if days else ZERO
    if days:
        warnings.append(f"Statement due {due:%d %b %Y}: {days} day(s) late, fee Rs {fee:,.2f}.")
    if outside:
        warnings.append(f"{outside} payment(s) dated outside the quarter {start:%b}-{end:%b %Y}.")
    if exc:
        warnings.append(f"{len(exc)} exception(s) in the register: see the list before approving.")
    pans = {r.pan for r in rows if r.pan}
    return Statement(period, due, filed_on, dict(by), len(pans) + sum(1 for r in rows if not r.pan),
                     exc, short_total, int_short, int_late, undeposited, fee, warnings)  # fmt: skip


def build_json(st: Statement, tan: str, deductor: str, rows: list[Row]) -> dict[str, Any]:
    """The statement as a record: deductor, period, challans and deductee rows, ready to
    be keyed into the return preparation utility."""
    challans: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for r in rows:
        if r.deposited_on:
            challans[r.challan or "(no challan no.)"] += r.deducted
    s = st.summary()
    return {
        "form": "TDS140",
        "tan": tan,
        "deductor": deductor,
        "tax_period": st.period,
        "financial_year": s["financial_year"],
        "quarter": s["quarter"],
        "challans": [{"challan_no": k, "tds": float(_r(v))} for k, v in sorted(challans.items())],
        "deductees": [
            {
                "pan": r.pan or "PANNOTAVBL",
                "name": r.name,
                "nature": r.nature,
                "old_section": NATURES[r.nature].old_section,
                "paid_on": r.paid_on.isoformat(),
                "amount": float(_r(r.amount)),
                "tds": float(_r(r.deducted)),
                "deposited_on": r.deposited_on.isoformat() if r.deposited_on else None,
                "challan_no": r.challan,
            }
            for r in rows
        ],  # fmt: skip
        "totals": {"tds": float(_r(st.total_tds)), "late_fee": float(st.late_fee)},
    }
