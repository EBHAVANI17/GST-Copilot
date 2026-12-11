"""Month-end close: one call from two CSV files to a reviewed GSTR-3B Table 4 draft (ADR 0031).

An accountant's month-end ITC work is a fixed sequence of steps. This module runs them
as a traced workflow, so every number on the result can be followed back to a step and
an invoice, and the UI can show each step as it finishes:

1. validate   inputs: row counts, return period, GSTIN check characters, duplicates
2. reconcile  purchase register vs GSTR-2B with the deterministic matcher (ADR 0020)
3. assess     ITC at risk, the suppliers behind it, statutory due dates
4. draft      GSTR-3B Table 4 from the reconciliation (ADR 0027)
5. plan       prioritised actions with citations, and a follow-up note per supplier
6. summarise  a short summary for the owner: written by the LLM if one is configured,
              but only kept if every number in it is one the code computed; else a
              template. The model narrates; it never decides an amount.

"Deterministic rules decide; a model only explains" (ADR 0019) holds for every step.
Nothing is filed or sent: supplier notes are drafts for the user to send.
"""

import json
import re
import time
from collections import Counter, defaultdict
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any, Literal

from gst_copilot.rag.llm import LLMClient, LLMError
from gst_copilot.recon.explain import EXPLANATIONS
from gst_copilot.recon.gstin import is_valid
from gst_copilot.recon.gstr3b import DraftTable4, Table4Row, compile_table4
from gst_copilot.recon.matcher import Result, reconcile
from gst_copilot.recon.models import LABELS, ZERO, Invoice, Label

# Labels whose fix is with the supplier: they must report or correct the invoice.
SUPPLIER_LABELS: tuple[Label, ...] = ("missing_in_2b", "amount_diff", "gstin_typo", "tax_type")
# Labels the books need to fix (our side).
BOOKS_LABELS: tuple[Label, ...] = ("missing_in_books", "duplicate_in_books", "invoice_no_format")
SUPPLIER_ASK: dict[str, str] = {
    "missing_in_2b": "not in our GSTR-2B: please report it in your GSTR-1",
    "amount_diff": "amount in GSTR-2B differs from your invoice: please amend it in GSTR-1",
    "gstin_typo": "reported against a different GSTIN: please amend the recipient GSTIN",
    "tax_type": "reported as the other tax type (IGST vs CGST+SGST): please check place of supply",
}
DUE_DATE_NOTE = (
    "Default due dates for monthly filers (CGST Rules r.59, r.60, r.61); "
    "an extension notified by CBIC overrides them."
)


def money(x: Decimal) -> str:
    return f"{x:.2f}"


def inr(x: Decimal | str) -> str:
    """Rupees with Indian digit grouping, for people: 1244428.76 -> Rs 12,44,428.76"""
    sign, text = ("-", money(-Decimal(x))) if Decimal(x) < 0 else ("", money(Decimal(x)))
    whole, paise = text.split(".")
    head, tail = whole[:-3], whole[-3:]
    groups: list[str] = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return f"{sign}Rs {','.join([*groups, tail])}.{paise}"


@dataclass(frozen=True)
class Step:
    """One finished step of the workflow, as the UI and the trace show it."""

    name: str
    title: str
    status: Literal["ok", "warning"]
    duration_ms: float
    summary: str
    data: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Action:
    priority: Literal["high", "medium", "low"]
    label: str
    title: str
    invoices: int
    tax: str  # rupees as text
    action: str
    gstr3b_row: str
    citation: str
    owner: Literal["supplier", "books", "review"]


@dataclass(frozen=True)
class SupplierFollowUp:
    supplier_gstin: str
    supplier_name: str
    invoices: list[dict[str, str]]  # invoice_no, date, tax, issue
    tax_at_stake: str
    draft_message: str  # for the user to review and send; never sent by the app


@dataclass(frozen=True)
class CloseReport:
    period: str
    books_rows: int
    gstr2b_rows: int
    summary: dict[str, int]
    tax_by_label: dict[str, str]
    books_itc: str  # tax on every invoice in the books
    net_itc: str  # Table 4(C)
    itc_at_risk: str  # books ITC that can't be claimed this month as things stand
    risk_pct: float  # itc_at_risk / books_itc * 100
    due_dates: dict[str, str]
    draft_3b: DraftTable4
    actions: list[Action]
    follow_ups: list[SupplierFollowUp]
    narrative: str
    narrative_source: Literal["llm", "template"]
    narrative_rejected: str | None  # why an LLM summary was not used, if it wasn't
    steps: list[Step]
    disclaimer: str = (
        "Preparation aid, not tax advice. Nothing was filed or sent: review the draft "
        "and the supplier notes before you use them."
    )


def due_dates(period: str) -> dict[str, str]:
    year, month = (int(p) for p in period.split("-"))
    ny, nm = (year + 1, 1) if month == 12 else (year, month + 1)
    fy_end = year + 1 if month >= 4 else year  # Indian FY: April to March
    return {
        "gstr1_suppliers": date(ny, nm, 11).isoformat(),
        "gstr2b_generated": date(ny, nm, 14).isoformat(),
        "gstr3b_due": date(ny, nm, 20).isoformat(),
        # s.16(4) as amended by the Finance Act 2022: 30 November after the FY ends.
        "itc_time_limit_s16_4": date(fy_end, 11, 30).isoformat(),
    }


def _period(books: list[Invoice], requested: str | None) -> str:
    if requested:
        if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", requested):
            raise ValueError("period must be YYYY-MM")
        return requested
    counts = Counter(b.period for b in books if b.period)
    if not counts:
        raise ValueError("no period in the purchase register; pass period=YYYY-MM")
    return counts.most_common(1)[0][0]


def _validate(books: list[Invoice], twob: list[Invoice], period: str) -> tuple[str, dict[str, Any]]:
    bad_books = sorted({b.supplier_gstin for b in books if not is_valid(b.supplier_gstin)})
    bad_twob = sorted({g.supplier_gstin for g in twob if not is_valid(g.supplier_gstin)})
    other = sum(1 for b in books if b.period and b.period != period)
    data = {
        "period": period,
        "books_rows": len(books),
        "gstr2b_rows": len(twob),
        "invalid_gstins_books": bad_books[:20],
        "invalid_gstins_gstr2b": bad_twob[:20],
        "books_rows_other_period": other,
        "suppliers": len({b.supplier_gstin for b in books}),
    }
    text = f"{len(books)} books rows and {len(twob)} GSTR-2B rows for {period}."
    if bad_books or bad_twob:
        text += (
            f" {len(bad_books)} supplier GSTIN(s) in the books and {len(bad_twob)} in GSTR-2B "
            "fail the check character: likely typing mistakes."
        )
    return text, data


def _tax_of(r: Result, by_books: dict[str, Invoice], by_twob: dict[str, Invoice]) -> Invoice:
    return by_books[r.books_id] if r.books_id else by_twob[r.gstr2b_id or ""]


def _table4_rows(t4: DraftTable4) -> list[Table4Row]:
    return [
        t4.a5_all_other_itc,
        t4.b1_permanent_reversals,
        t4.b2_temporary_reversals,
        t4.c_net_itc,
        t4.d1_reclaimed,
        t4.d2_ineligible,
    ]


def _row(row: Table4Row) -> dict[str, Any]:
    return {"row": row.row_key, "total": money(row.tax.total), "invoices": row.invoice_count}


def _actions(summary: Counter[str], tax: dict[str, Decimal], at_risk: Decimal) -> list[Action]:
    out: list[Action] = []
    for label in LABELS:
        if label == "matched" or not summary[label] or label not in EXPLANATIONS:
            continue
        e = EXPLANATIONS[label]
        amount = tax.get(label, ZERO)
        if label == "itc_unavailable" or (at_risk > 0 and amount >= at_risk / 4):
            priority: Literal["high", "medium", "low"] = "high"
        elif label in SUPPLIER_LABELS:
            priority = "medium"
        else:
            priority = "low"
        owner: Literal["supplier", "books", "review"] = (
            "supplier"
            if label in SUPPLIER_LABELS
            else "books"
            if label in BOOKS_LABELS
            else "review"
        )
        out.append(
            Action(
                priority,
                label,
                e.title,
                summary[label],
                money(amount),
                e.action,
                e.gstr3b_row,
                e.citation,
                owner,
            )
        )
    rank = {"high": 0, "medium": 1, "low": 2}
    return sorted(out, key=lambda a: (rank[a.priority], -Decimal(a.tax)))


def _follow_ups(
    results: list[Result],
    by_books: dict[str, Invoice],
    by_twob: dict[str, Invoice],
    period: str,
    deadline: str,
) -> list[SupplierFollowUp]:
    grouped: dict[str, list[tuple[Invoice, str]]] = defaultdict(list)
    for r in results:
        if r.label in SUPPLIER_LABELS:
            inv = _tax_of(r, by_books, by_twob)
            grouped[inv.supplier_gstin].append((inv, r.label))
    out: list[SupplierFollowUp] = []
    for gstin, items in grouped.items():
        total = sum((inv.total_tax for inv, _ in items), ZERO)
        name = items[0][0].supplier_name or gstin
        lines = [
            f"- {inv.invoice_no} dated {inv.invoice_date.isoformat()} "
            f"(tax {inr(inv.total_tax)}): {SUPPLIER_ASK[label]}"
            for inv, label in items
        ]
        message = (
            f"Hello {name},\n\n"
            f"While reconciling our GSTR-2B for {period}, we found these invoices from "
            f"GSTIN {gstin} that need a correction on your side:\n"
            + "\n".join(lines)
            + f"\n\nCould you please update your GSTR-1 by {deadline}, so the credit "
            "appears in our next GSTR-2B? Thank you."
        )
        out.append(
            SupplierFollowUp(
                supplier_gstin=gstin,
                supplier_name=name,
                invoices=[
                    {
                        "invoice_no": inv.invoice_no,
                        "date": inv.invoice_date.isoformat(),
                        "tax": money(inv.total_tax),
                        "issue": label,
                    }
                    for inv, label in items
                ],
                tax_at_stake=money(total),
                draft_message=message,
            )
        )
    return sorted(out, key=lambda f: -Decimal(f.tax_at_stake))


def template_summary(r: dict[str, Any]) -> str:
    """The summary without a model: same facts, fixed wording."""
    lines = [
        f"Net ITC you can claim for {r['period']}: {inr(r['net_itc'])} of "
        f"{inr(r['books_itc'])} in your books.",
        f"ITC at risk: {inr(r['itc_at_risk'])} ({r['risk_pct']}%), across "
        f"{r['mismatched']} invoice(s) that did not match GSTR-2B.",
    ]
    if r["top_supplier"]:
        lines.append(
            f"Largest supplier follow-up: {r['top_supplier']}, {inr(r['top_supplier_tax'])}."
        )
    lines.append(f"GSTR-3B is due on {r['gstr3b_due']}.")
    return "\n".join(f"- {line}" for line in lines)


_NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")


def _numbers(text: str) -> set[str]:
    out: set[str] = set()
    for n in _NUM.findall(text):
        n = n.replace(",", "").rstrip(".")
        out.add(n)
        if "." in n:
            out.add(n.rstrip("0").rstrip("."))  # 1500.00 -> 1500
    return out


def verify_numbers(narrative: str, facts: dict[str, Any]) -> list[str]:
    """Numbers in the narrative that are not in the computed facts (dates included)."""
    allowed: set[str] = set()
    for v in facts.values():
        allowed |= _numbers(str(v))
        if isinstance(v, str) and re.fullmatch(r"\d{4}-\d{2}(-\d{2})?", v):
            allowed |= set(v.split("-")) | {p.lstrip("0") for p in v.split("-")}
    return sorted(_numbers(narrative) - allowed)


NARRATE_SYSTEM = (
    "You write a short month-end GST summary for a small-business owner. Use ONLY the "
    "facts in the JSON. Copy every amount, percentage and date exactly as given; do not "
    "compute, round or add numbers. At most 5 bullet points, plain English, no advice "
    "beyond the facts. Amounts are in rupees."
)


Source = Literal["llm", "template"]


async def narrate(facts: dict[str, Any], llm: LLMClient | None) -> tuple[str, Source, str | None]:
    """(summary, "llm" | "template", reason the LLM text was rejected or None)."""
    fallback = template_summary(facts)
    if llm is None:
        return fallback, "template", None
    messages = [
        {"role": "system", "content": NARRATE_SYSTEM},
        {"role": "user", "content": json.dumps(facts, ensure_ascii=False)},
    ]
    try:
        text = (await llm.complete(messages)).text.strip()
    except LLMError:
        return fallback, "template", "the language model is unavailable"
    if not text:
        return fallback, "template", "the language model returned nothing"
    invented = verify_numbers(text, facts)
    if invented:
        return fallback, "template", f"numbers not in the computed facts: {', '.join(invented)}"
    return text, "llm", None


class _Clock:
    def __init__(self) -> None:
        self.t = time.perf_counter()

    def lap(self) -> float:
        now = time.perf_counter()
        ms, self.t = round((now - self.t) * 1000, 1), now
        return ms


async def run_close(
    books: list[Invoice],
    twob: list[Invoice],
    tolerance: Decimal,
    period: str | None = None,
    llm: LLMClient | None = None,
) -> AsyncIterator[Step | CloseReport]:
    """Yield each Step as it finishes, then the CloseReport. ValueError on bad input."""
    steps: list[Step] = []
    clock = _Clock()
    p = _period(books, period)

    text, data = _validate(books, twob, p)
    bad = data["invalid_gstins_books"] or data["invalid_gstins_gstr2b"]
    steps.append(
        Step("validate", "Check the inputs", "warning" if bad else "ok", clock.lap(), text, data)
    )
    yield steps[-1]

    results = reconcile(books, twob, tolerance)
    by_books = {b.row_id: b for b in books}
    by_twob = {g.row_id: g for g in twob}
    summary: Counter[str] = Counter(r.label for r in results)
    tax: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for r in results:
        tax[r.label] += _tax_of(r, by_books, by_twob).total_tax
    active = {label: summary[label] for label in LABELS if summary[label]}
    mismatched = sum(n for label, n in active.items() if label != "matched")
    steps.append(
        Step(
            "reconcile",
            "Match the purchase register to GSTR-2B",
            "ok",
            clock.lap(),
            f"{len(results)} invoices: {active.get('matched', 0)} matched, "
            f"{mismatched} need attention.",
            {"summary": active, "tax_by_label": {k: money(tax[k]) for k in active}},
        )
    )
    yield steps[-1]

    t4 = compile_table4(books, twob, results)
    books_itc = sum((b.total_tax for b in books), ZERO)
    net = t4.c_net_itc.tax.total
    at_risk = max(ZERO, books_itc - net)
    risk_pct = round(float(at_risk / books_itc * 100), 1) if books_itc else 0.0
    dates = due_dates(p)
    steps.append(
        Step(
            "assess",
            "Measure the ITC at risk",
            "warning" if risk_pct >= 10 else "ok",
            clock.lap(),
            f"{inr(at_risk)} of {inr(books_itc)} ({risk_pct}%) can't be "
            f"claimed this month as things stand.",
            {
                "books_itc": money(books_itc),
                "itc_at_risk": money(at_risk),
                "risk_pct": risk_pct,
                "due_dates": dates,
            },
        )
    )
    yield steps[-1]

    steps.append(
        Step(
            "draft",
            "Draft GSTR-3B Table 4",
            "ok",
            clock.lap(),
            f"Net ITC 4(C): {inr(net)}, every row traced to invoice ids.",
            {"rows": [_row(x) for x in _table4_rows(t4)]},
        )
    )
    yield steps[-1]

    actions = _actions(summary, tax, at_risk)
    follow_ups = _follow_ups(results, by_books, by_twob, p, dates["gstr1_suppliers"])
    steps.append(
        Step(
            "plan",
            "Plan the fixes",
            "ok",
            clock.lap(),
            f"{len(actions)} action(s); {len(follow_ups)} supplier note(s) drafted.",
            {"high": sum(a.priority == "high" for a in actions), "suppliers": len(follow_ups)},
        )
    )
    yield steps[-1]

    facts: dict[str, Any] = {
        "period": p,
        "books_itc": money(books_itc),
        "net_itc": money(net),
        "itc_at_risk": money(at_risk),
        "risk_pct": risk_pct,
        "mismatched": mismatched,
        "invoices": len(results),
        "top_supplier": follow_ups[0].supplier_name if follow_ups else "",
        "top_supplier_tax": follow_ups[0].tax_at_stake if follow_ups else "",
        "gstr3b_due": dates["gstr3b_due"],
        "itc_time_limit": dates["itc_time_limit_s16_4"],
        "high_priority_actions": sum(a.priority == "high" for a in actions),
    }
    narrative, source, rejected = await narrate(facts, llm)
    steps.append(
        Step(
            "summarise",
            "Summarise for the owner",
            "warning" if rejected else "ok",
            clock.lap(),
            "Written by the model, numbers verified."
            if source == "llm"
            else f"Template summary{f' ({rejected})' if rejected else ''}.",
            {"source": source},
        )
    )
    yield steps[-1]

    yield CloseReport(
        period=p,
        books_rows=len(books),
        gstr2b_rows=len(twob),
        summary=active,
        tax_by_label={k: money(tax[k]) for k in active},
        books_itc=money(books_itc),
        net_itc=money(net),
        itc_at_risk=money(at_risk),
        risk_pct=risk_pct,
        due_dates=dates,
        draft_3b=t4,
        actions=actions,
        follow_ups=follow_ups,
        narrative=narrative,
        narrative_source=source,
        narrative_rejected=rejected,
        steps=steps,
    )
