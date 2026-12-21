"""Quarterly TDS and TCS statements under the Income-tax Act, 2025 (ADR 0043, 0044):

- Form 140: TDS on payments to residents other than salary (formerly Form 26Q);
- Form 144: TDS on payments to non-residents (formerly Form 27Q);
- Form 143: TCS, tax collected at source by sellers (formerly Form 27EQ).

From the register of payments (or, for TCS, receipts) it checks each row and works out:
- whether the row is liable at all, from the single-payment and yearly thresholds;
- the tax that should have been deducted or collected at the rate for its nature, the
  holder-type rate where companies and firms differ, a treaty rate for a non-resident
  with a tax residency certificate, and the higher rate where the PAN is missing;
- interest for tax short deducted or collected, and for tax deposited late; a part month
  counts as a month, months are calendar months from the date of payment or deduction;
- the fee for a late statement, Rs 200 a day, at most the tax in the statement.

The rates, thresholds and interest rules are a built-in table taken from the provisions
carried over into the 2025 Act as commonly published. A firm can override a rate or a
threshold (ADR 0044). They are listed as assumptions with every statement: check them
against the Act and Rules in force.
"""

import csv
import io
from collections import defaultdict
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, ROUND_UP, Decimal, InvalidOperation
from typing import Any

from gst_copilot.tds.ids import clean, is_pan, pan_holder

ZERO = Decimal("0.00")
NO_PAN_RATE = Decimal("20")
FEE_PER_DAY = Decimal("200")
CESS = Decimal("4")  # health and education cess on tax for non-residents, %
L = Decimal  # brevity in the tables below


@dataclass(frozen=True)
class Nature:
    code: str
    old_section: str
    label: str
    rate: Decimal  # % with a valid PAN
    rate_company: Decimal | None = None  # where companies and firms pay a different rate
    single: Decimal | None = None  # liable when one payment is more than this
    aggregate: Decimal | None = None  # ... or when the year's total to the party is more
    above_only: bool = False  # tax only on the part of the year's total above `aggregate`


@dataclass(frozen=True)
class Schedule:
    form: str
    title: str
    tax: str  # TDS or TCS
    party: str  # deductee or collectee
    natures: dict[str, Nature]
    due: dict[int, tuple[int, int]]  # quarter's last month -> (month, day) due
    first_period: str  # first quarter this form is used for
    replaces: str
    no_pan: Callable[[Decimal], Decimal]
    short_rate: Decimal  # interest a month on tax not deducted or collected, %
    late_rate: Decimal  # interest a month on tax deposited late, %
    march_deposit_day: int  # deposit for March is due on this day of April
    cess: Decimal = ZERO  # added to statutory rates (non-residents)
    assumptions: tuple[str, ...] = ()

    def with_overrides(
        self, overrides: Mapping[str, Mapping[str, Any]] | None
    ) -> dict[str, Nature]:
        """The natures with a firm's overrides applied (unknown codes are ignored)."""
        out = dict(self.natures)
        for code, o in (overrides or {}).items():
            if code in out:
                n = out[code]

                def val(k: str, cur: Decimal | None, o: Mapping[str, Any] = o) -> Decimal | None:
                    return cur if k not in o else (None if o[k] in (None, "") else L(str(o[k])))

                out[code] = replace(
                    n,
                    rate=val("rate", n.rate) or n.rate,
                    rate_company=val("rate_company", n.rate_company),
                    single=val("single", n.single),
                    aggregate=val("aggregate", n.aggregate),
                )
        return out


def _natures(*items: Nature) -> dict[str, Nature]:
    return {n.code: n for n in items}


COMMON_ASSUMPTIONS = (
    "Interest runs from the date of payment (or collection) to the date of deduction or, "
    "if none, the filing date; for late deposit from the date of deduction to the deposit "
    "or filing date. A part of a calendar month counts as a month.",
    "Late statement: Rs 200 a day after the due date, at most the tax in the statement.",
    "Thresholds are checked within the register, plus any amount paid to the same party "
    "earlier in the year given in the paid_earlier_in_year column. When a yearly threshold "
    "is crossed, earlier payments of the year are not re-checked: review them.",
    "PAN-Aadhaar linking (inoperative PANs) and lower-deduction certificates are not "
    "checked: verify them on the portal.",
)

FORM140 = Schedule(
    form="TDS140",
    title="Form 140: TDS on payments to residents other than salary",
    tax="TDS",
    party="deductee",
    natures=_natures(
        Nature(
            "CONTRACT", "194C", "Payments to contractors", L("1"), L("2"), L("30000"), L("100000")
        ),
        Nature(
            "PROF_FEES", "194J(b)", "Fees for professional services", L("10"), aggregate=L("50000")
        ),
        Nature("TECH_FEES", "194J(a)", "Fees for technical services", L("2"), aggregate=L("50000")),
        Nature(
            "RENT_BUILDING",
            "194-I(b)",
            "Rent of land, building or furniture",
            L("10"),
            single=L("50000"),
        ),
        Nature("RENT_PLANT", "194-I(a)", "Rent of plant and machinery", L("2"), single=L("50000")),
        Nature("COMMISSION", "194H", "Commission or brokerage", L("2"), aggregate=L("20000")),
        Nature(
            "INTEREST", "194A", "Interest other than on securities", L("10"), aggregate=L("10000")
        ),
        Nature(
            "PURCHASE_GOODS",
            "194Q",
            "Purchase of goods",
            L("0.1"),
            aggregate=L("5000000"),
            above_only=True,
        ),
    ),  # fmt: skip
    due={6: (7, 31), 9: (10, 31), 12: (1, 31), 3: (5, 31)},
    first_period="2026-06",
    replaces="26Q",
    no_pan=lambda r: max(r, NO_PAN_RATE),
    short_rate=L("1"),
    late_rate=L("1.5"),
    march_deposit_day=30,
    assumptions=(
        "Form 140 replaces Form 26Q from tax year 2026-27 (Q1 April-June 2026); quarters "
        "before that use Form 26Q. TDS provisions sit in section 393 of the Income-tax Act, 2025.",
        "Rates: contractors 1% (individual or HUF) or 2%; professional fees 10%; technical "
        "fees 2%; rent of buildings 10%, of plant 2%; commission 2%; interest 10%; purchase "
        "of goods 0.1%.",
        "Thresholds: contractors Rs 30,000 a payment or Rs 1,00,000 in the year; professional "
        "and technical fees Rs 50,000 in the year; rent Rs 50,000 a month (each row is taken "
        "as one month's rent); commission Rs 20,000; interest Rs 10,000 (Rs 50,000 for banks "
        "is not modelled); goods: on the part above Rs 50 lakh in the year.",
        "No PAN or an invalid PAN: 20%, or the normal rate if higher.",
        "Interest: 1% a month on TDS not deducted or short deducted; 1.5% a month on TDS "
        "deposited after the 7th of the next month (30 April for March).",
        *COMMON_ASSUMPTIONS,
    ),
)

FORM144 = Schedule(
    form="TDS144",
    title="Form 144: TDS on payments to non-residents",
    tax="TDS",
    party="deductee",
    natures=_natures(
        Nature("NR_INTEREST", "195", "Interest", L("20")),
        Nature("NR_ROYALTY", "195", "Royalty", L("20")),
        Nature("NR_FTS", "195", "Fees for technical services", L("20")),
        Nature("NR_DIVIDEND", "195", "Dividend", L("20")),
        Nature("NR_LTCG", "195", "Long-term capital gains", L("12.5")),
        Nature("NR_STCG_EQUITY", "195", "Short-term gains on listed equity", L("20")),
        Nature("NR_OTHER", "195", "Other sums (business income, services)", L("30"), L("35")),
    ),
    due={6: (7, 31), 9: (10, 31), 12: (1, 31), 3: (5, 31)},
    first_period="2026-06",
    replaces="27Q",
    no_pan=lambda r: max(r, NO_PAN_RATE),
    short_rate=L("1"),
    late_rate=L("1.5"),
    march_deposit_day=30,
    cess=CESS,
    assumptions=(
        "Form 144 replaces Form 27Q from tax year 2026-27 (Q1 April-June 2026).",
        "Rates in force for non-residents: interest, royalty, technical fees and dividend "
        "20%; long-term capital gains 12.5%; short-term gains on listed equity 20%; other "
        "sums 30% (35% for companies); plus 4% health and education cess. Surcharge is not "
        "added: add it where the payment crosses the surcharge thresholds.",
        "A treaty (DTAA) rate is used, without cess, where the row gives dtaa_rate and the "
        "payee has a tax residency certificate (trc = Y) and Form 10F. Keep both on file.",
        "No PAN: 20%, or the normal rate if higher, unless the payee has a tax residency "
        "certificate and gives its foreign tax number.",
        "Interest: 1% a month on TDS not deducted or short deducted; 1.5% a month on TDS "
        "deposited after the 7th of the next month (30 April for March).",
        *COMMON_ASSUMPTIONS,
    ),
)

FORM143 = Schedule(
    form="TCS143",
    title="Form 143: TCS, tax collected at source",
    tax="TCS",
    party="collectee",
    natures=_natures(
        Nature("SCRAP", "206C(1)", "Scrap", L("1")),
        Nature("TIMBER", "206C(1)", "Timber and other forest produce", L("2.5")),
        Nature("TENDU", "206C(1)", "Tendu leaves", L("5")),
        Nature("MINERALS", "206C(1)", "Coal, lignite or iron ore", L("1")),
        Nature("LIQUOR", "206C(1)", "Alcoholic liquor for human consumption", L("1")),
        Nature("LEASE_TOLL", "206C(1C)", "Parking lot, toll plaza, mine or quarry licence", L("2")),
        Nature(
            "MOTOR_VEHICLE",
            "206C(1F)",
            "Motor vehicle above Rs 10 lakh",
            L("1"),
            single=L("1000000"),
        ),
        Nature(
            "LUXURY_GOODS",
            "206C(1F)",
            "Notified luxury goods above Rs 10 lakh",
            L("1"),
            single=L("1000000"),
        ),
    ),  # fmt: skip
    due={6: (7, 15), 9: (10, 15), 12: (1, 15), 3: (5, 15)},
    first_period="2026-06",
    replaces="27EQ",
    no_pan=lambda r: max(r * 2, L("5")),
    short_rate=L("1"),
    late_rate=L("1"),
    march_deposit_day=7,
    assumptions=(
        "Form 143 replaces Form 27EQ from tax year 2026-27 (Q1 April-June 2026).",
        "Rates: scrap 1%; timber and forest produce 2.5%; tendu leaves 5%; coal, lignite and "
        "iron ore 1%; liquor 1%; parking lots, toll plazas, mines and quarries 2%; motor "
        "vehicles and notified luxury goods above Rs 10 lakh 1%. TCS on overseas tour "
        "packages and remittances under LRS is not covered.",
        "No PAN: twice the rate or 5%, whichever is higher.",
        "Interest: 1% a month on TCS not collected or short collected, and on TCS paid after "
        "the 7th of the next month (7 April for March).",
        *COMMON_ASSUMPTIONS,
    ),
)

SCHEDULES = {s.form: s for s in (FORM140, FORM144, FORM143)}

# Form 140 names, kept for callers of the first version.
NATURES = FORM140.natures
QUARTER_DUE = FORM140.due
ASSUMPTIONS = list(FORM140.assumptions)
DISCLAIMER = (
    "GST Copilot checks the register and prepares the statement summary. Check it against "
    "your books and challans before approving: the statement is the deductor's or collector's."
)


def pct(x: Decimal) -> str:
    """A rate for people: 20, 2.5, 20.8 (not 2E+1 or 20.00)."""
    return format(x.quantize(Decimal("0.01")).normalize(), "f")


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
    earlier: Decimal = ZERO  # paid to the same party for the same nature earlier in the year
    country: str = ""
    dtaa_rate: Decimal | None = None
    trc: bool = False
    foreign_tin: str = ""


# Column aliases: the first name is the one the sample files use.
_ALIASES = {
    "pan": ("deductee_pan", "collectee_pan", "pan"),
    "name": ("deductee_name", "collectee_name", "name"),
    "paid_on": ("payment_date", "receipt_date", "date"),
    "tax": ("tds_deducted", "tcs_collected", "tax"),
    "tax_on": ("deduction_date", "collection_date"),
}


def _pick(r: dict[str, str], key: str) -> str:
    return next((r[c] for c in _ALIASES[key] if r.get(c)), "")


def parse_register(
    text: str, name: str = "deductee register", schedule: Schedule = FORM140
) -> list[Row]:
    """Columns (TCS names in brackets): deductee_pan (collectee_pan), deductee_name
    (collectee_name), nature, payment_date (receipt_date), amount, tds_deducted
    (tcs_collected), deduction_date (collection_date), deposit_date, challan_no; optional
    paid_earlier_in_year, and for Form 144 country, dtaa_rate, trc (Y/N), foreign_tin."""
    reader = csv.DictReader(io.StringIO(text))
    cols = {c.strip().lower() for c in reader.fieldnames or []}
    for key in ("name", "paid_on", "tax"):
        if not cols & set(_ALIASES[key]):
            raise ValueError(
                f"{name}: missing column {_ALIASES[key][0 if schedule.tax == 'TDS' else 1]}."
            )
    if missing := {"nature", "amount"} - cols:
        raise ValueError(f"{name}: missing column(s) {', '.join(sorted(missing))}.")
    rows = []
    for i, raw in enumerate(reader, start=2):
        r = {(k or "").strip().lower(): (v or "").strip() for k, v in raw.items()}
        if not any(r.values()):
            continue
        where = f"{name} line {i}"
        nature = r["nature"].upper().replace(" ", "_")
        if nature not in schedule.natures:
            raise ValueError(f"{where}: nature must be one of {', '.join(schedule.natures)}.")
        tax_on = _pick(r, "tax_on")
        dtaa = r.get("dtaa_rate", "")
        rows.append(
            Row(
                line=i,
                pan=clean(_pick(r, "pan")),
                name=_pick(r, "name"),
                nature=nature,
                paid_on=_date(_pick(r, "paid_on"), where),
                amount=_money(r["amount"], where, "amount"),
                deducted=_money(_pick(r, "tax"), where, _ALIASES["tax"][0]),
                deducted_on=_date(tax_on, where) if tax_on else None,
                deposited_on=_date(r["deposit_date"], where) if r.get("deposit_date") else None,
                challan=r.get("challan_no", ""),
                earlier=_money(r.get("paid_earlier_in_year", ""), where, "paid_earlier_in_year"),
                country=r.get("country", "").upper(),
                dtaa_rate=_money(dtaa, where, "dtaa_rate") if dtaa else None,
                trc=r.get("trc", "").upper() in ("Y", "YES", "TRUE", "1"),
                foreign_tin=r.get("foreign_tin", ""),
            )
        )
    return rows


def calendar_months(start: date, end: date) -> int:
    """Calendar months touched from start to end, both counted: 25 Apr to 8 May is 2."""
    if end <= start:
        return 0
    return (end.year - start.year) * 12 + (end.month - start.month) + 1


def deposit_due(deducted_on: date, march_day: int = 30) -> date:
    """7th of the next month; for March, the given day of April (30 for TDS, 7 for TCS)."""
    if deducted_on.month == 3:
        return date(deducted_on.year, 4, march_day)
    y, m = (
        (deducted_on.year + 1, 1)
        if deducted_on.month == 12
        else (deducted_on.year, deducted_on.month + 1)
    )
    return date(y, m, 7)


def quarter_of(period: str, schedule: Schedule = FORM140) -> tuple[date, date, date]:
    """'2026-12' (last month of the quarter) -> (first day, last day, statement due date)."""
    y, m = int(period[:4]), int(period[5:])
    if m not in schedule.due:
        raise ValueError("Give the last month of a quarter: Jun, Sep, Dec or Mar.")
    start = date(y, m - 2, 1)
    end = (date(y + 1, 1, 1) if m == 12 else date(y, m + 1, 1)) - timedelta(days=1)
    dm, dd = schedule.due[m]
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
    schedule: Schedule = FORM140
    natures: dict[str, Nature] = field(default_factory=dict)
    below_threshold: int = 0
    overridden: list[str] = field(default_factory=list)

    @property
    def total_tds(self) -> Decimal:
        return sum((Decimal(v["tds"]) for v in self.by_nature.values()), ZERO)

    def summary(self) -> dict[str, Any]:
        s = self.schedule
        nat = self.natures or s.natures
        payable = self.short_deduction + self.interest_short + self.interest_late + self.late_fee
        return {
            "form": s.form,
            "tax": s.tax,
            "party": s.party,
            "period": self.period,
            "financial_year": financial_year(self.period),
            "quarter": f"Q{((int(self.period[5:]) - 4) % 12) // 3 + 1}",
            "due_date": self.due.isoformat(),
            "filed_on": self.filed_on.isoformat(),
            "days_late": max(0, (self.filed_on - self.due).days),
            "deductees": self.deductees,
            "rows": sum(int(v["rows"]) for v in self.by_nature.values()),
            "below_threshold": self.below_threshold,
            "rates_overridden": self.overridden,
            "short_rate": f"{s.short_rate}",
            "late_rate": f"{s.late_rate}",
            "by_nature": {
                k: {
                    "label": nat[k].label,
                    "old_section": nat[k].old_section,
                    "rate": f"{nat[k].rate}",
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


def _rate(s: Schedule, n: Nature, r: Row) -> tuple[Decimal, str | None]:
    """The rate for a row, and an exception to note (no PAN), if any."""
    holder_rate = n.rate
    if n.rate_company is not None and r.pan and pan_holder(r.pan) not in ("individual", "HUF"):
        holder_rate = n.rate_company
    if s.form == "TDS144" and r.trc and r.dtaa_rate is not None:
        return min(r.dtaa_rate, holder_rate + holder_rate * s.cess / 100), None
    rate = holder_rate
    note = None
    if not is_pan(r.pan) and not (s.form == "TDS144" and r.trc and r.foreign_tin):
        rate = s.no_pan(rate)
        note = f"PAN missing or invalid: {pct(rate)}% applies"
    return rate + rate * s.cess / 100, note


def _liable(n: Nature, r: Row, before: Decimal) -> Decimal:
    """The part of the row's amount that tax is due on, given the year's total to the
    party before this row (`before` includes paid_earlier_in_year)."""
    after = before + r.amount
    if n.single is None and n.aggregate is None:
        return r.amount
    if n.single is not None and r.amount > n.single:
        return r.amount
    if n.aggregate is not None and after > n.aggregate:
        return after - max(before, n.aggregate) if n.above_only else r.amount
    return ZERO


def compute(
    period: str,
    rows: list[Row],
    filed_on: date,
    schedule: Schedule = FORM140,
    overrides: Mapping[str, Mapping[str, Any]] | None = None,
) -> Statement:
    s = schedule
    natures = s.with_overrides(overrides)
    overridden = sorted(c for c in natures if natures[c] != s.natures[c])
    start, end, due = quarter_of(period, s)
    by: dict[str, dict[str, Decimal | int]] = defaultdict(
        lambda: {"rows": 0, "amount": ZERO, "tds": ZERO, "expected": ZERO}
    )
    exc: list[Issue] = []
    warnings: list[str] = []
    short_total = int_short = int_late = undeposited = ZERO
    outside = below = 0
    running: dict[tuple[str, str], Decimal] = {}
    verb = "deducted" if s.tax == "TDS" else "collected"
    for r in sorted(rows, key=lambda x: (x.paid_on, x.line)):
        n = natures[r.nature]
        who = f"{r.name} ({r.pan or 'no PAN'})"
        if not (start <= r.paid_on <= end):
            outside += 1
        key = (r.pan or r.name.lower(), r.nature)
        before = running.get(key, r.earlier)
        running[key] = max(before, r.earlier) + r.amount
        liable = _liable(n, r, max(before, r.earlier))
        b = by[r.nature]
        b["rows"] = int(b["rows"]) + 1
        b["amount"] = Decimal(b["amount"]) + r.amount
        b["tds"] = Decimal(b["tds"]) + r.deducted
        if liable == 0:
            below += 1
            expected = rate = ZERO
        else:
            rate, note = _rate(s, n, r)
            if note:
                exc.append(Issue(r.line, who, note, ZERO, ZERO))
            expected = _r(liable * rate / 100)
        b["expected"] = Decimal(b["expected"]) + expected
        short = expected - r.deducted
        if short > 1:
            until = (
                r.deducted_on
                if (r.deducted and r.deducted_on and r.deducted_on > r.paid_on)
                else filed_on
            )
            months = calendar_months(r.paid_on, until)
            interest = _round_rupee(short * s.short_rate / 100 * months)
            short_total += short
            int_short += interest
            exc.append(
                Issue(
                    r.line,
                    who,
                    f"Short {verb}: Rs {expected:,.2f} due at {pct(rate)}% on Rs {liable:,.2f} "
                    f"({months} month(s) interest at {s.short_rate}%)",
                    short,
                    interest,
                )
            )
        if r.deducted > 0:
            ded_on = r.deducted_on or r.paid_on
            dep_due = deposit_due(ded_on, s.march_deposit_day)
            if r.deposited_on is None:
                undeposited += r.deducted
                months = calendar_months(ded_on, filed_on)
                interest = _round_rupee(r.deducted * s.late_rate / 100 * months)
                int_late += interest
                exc.append(Issue(r.line, who, f"{verb.capitalize()} but not deposited",
                                 r.deducted, interest))  # fmt: skip
            elif r.deposited_on > dep_due:
                months = calendar_months(ded_on, r.deposited_on)
                interest = _round_rupee(r.deducted * s.late_rate / 100 * months)
                int_late += interest
                exc.append(
                    Issue(
                        r.line,
                        who,
                        f"Deposited {r.deposited_on:%d %b %Y}, due "
                        f"{dep_due:%d %b %Y} ({months} month(s) at {s.late_rate}%)",
                        r.deducted,
                        interest,
                    )
                )
    exc.sort(key=lambda e: e.line)
    days = max(0, (filed_on - due).days)
    total_tds = sum((Decimal(v["tds"]) for v in by.values()), ZERO)
    fee = min(FEE_PER_DAY * days, total_tds) if days else ZERO
    if days:
        warnings.append(f"Statement due {due:%d %b %Y}: {days} day(s) late, fee Rs {fee:,.2f}.")
    if outside:
        warnings.append(f"{outside} row(s) dated outside the quarter {start:%b}-{end:%b %Y}.")
    if below:
        warnings.append(f"{below} row(s) below the threshold: no {s.tax} was due on them.")
    if overridden:
        warnings.append(
            f"The firm's own rates or thresholds were used for: {', '.join(overridden)}."
        )
    if exc:
        warnings.append(f"{len(exc)} exception(s) in the register: see the list before approving.")
    pans = {r.pan for r in rows if r.pan}
    return Statement(period, due, filed_on, dict(by), len(pans) + sum(1 for r in rows if not r.pan),
                     exc, short_total, int_short, int_late, undeposited, fee, warnings,
                     s, natures, below, overridden)  # fmt: skip


def build_json(st: Statement, tan: str, deductor: str, rows: list[Row]) -> dict[str, Any]:
    """The statement as a record: deductor, period, challans and party rows, ready to be
    keyed into the return preparation utility."""
    challans: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for r in rows:
        if r.deposited_on:
            challans[r.challan or "(no challan no.)"] += r.deducted
    s = st.summary()
    nat = st.natures or st.schedule.natures
    tax_key = st.schedule.tax.lower()
    parties = []
    for r in rows:
        p: dict[str, Any] = {
            "pan": r.pan or "PANNOTAVBL",
            "name": r.name,
            "nature": r.nature,
            "old_section": nat[r.nature].old_section,
            "paid_on": r.paid_on.isoformat(),
            "amount": float(_r(r.amount)),
            tax_key: float(_r(r.deducted)),
            "deposited_on": r.deposited_on.isoformat() if r.deposited_on else None,
            "challan_no": r.challan,
        }
        if st.schedule.form == "TDS144":
            dtaa = float(r.dtaa_rate) if r.dtaa_rate is not None else None
            p.update(country=r.country, dtaa_rate=dtaa, trc=r.trc, foreign_tin=r.foreign_tin)
        parties.append(p)
    return {
        "form": st.schedule.form,
        "tan": tan,
        "deductor": deductor,
        "tax_period": st.period,
        "financial_year": s["financial_year"],
        "quarter": s["quarter"],
        "challans": [{"challan_no": k, tax_key: float(_r(v))} for k, v in sorted(challans.items())],
        "collectees" if st.schedule.tax == "TCS" else "deductees": parties,
        "totals": {tax_key: float(_r(st.total_tds)), "late_fee": float(st.late_fee)},
    }
