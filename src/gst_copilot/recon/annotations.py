"""Validated statutory annotations for the purchase-register / GSTR-2B CSV contract.

WHY THIS MODULE EXISTS
----------------------
recon.gstr3b.compile_table4 has always contained branches for s.17(5) blocked
credit, rule 37 reversal and reclaim, disputes, goods in transit, place-of-supply
restrictions and s.77 elections. They read Invoice.extra. The production parser
never populated extra, so none of those branches could be reached from an
uploaded file and the affected amounts fell through to Table 4(A)(5) as if fully
eligible. Only unit tests that built Invoice(extra={...}) in Python exercised
them. This module closes that gap: the annotations are now real CSV columns,
validated here, and written into Invoice.extra by recon.csvio.

FAIL-CLOSED DESIGN
------------------
An annotation that is malformed, unknown or contradictory raises ValueError
naming the file, line and column. It is never coerced, defaulted or dropped,
because a dropped statutory annotation becomes an over-claimed ITC amount.

Unknown columns are split in two:
- statutory-looking unknown columns -> hard error (they must not fall through);
- other unknown columns -> accepted for backward compatibility but reported to
  the caller via unknown_columns() so the API can disclose them. Nothing is
  silently discarded.

STATUTORY BASIS OF EACH ANNOTATION
----------------------------------
blocked / blocked_section : s.17(5) CGST Act; Circular 170/02/2022-GST para 4.3
                            -> gross 4(A)(5), permanent reversal 4(B)(1).
reversal_rule / reversal_amount : rule 37 (180-day non-payment)
                            -> gross 4(A)(5), temporary reversal 4(B)(2).
reclaim / reclaim_rule    : rule 37 re-availment on payment
                            -> 4(A)(5) and 4(D)(1).
disputed / dispute_status / dispute_reason : commercial dispute is NOT a
                            statutory reversal ground. Only goods_not_received
                            maps to s.16(2)(b). Everything else is held for
                            review, never auto-claimed or auto-reversed.
statutory_treatment       : explicit taxpayer election to reverse in 4(B)(2).
tax_head_reason           : place-of-supply restriction -> ineligible 4(D)(2).
tax_head_action           : s.77 CGST / s.19 IGST election -> 4(A)(5) + 4(B)(2).
pos_restricted            : GSTR-2B side place-of-supply restriction.
itc_restricted            : s.16(2)(ba) - details communicated under s.38 have
                            been restricted -> ineligible, reported in 4(D)(2).
annual_return_status / annual_return_filed_on : s.16(4) time limit inputs.

The bool columns use Y/N, matching the existing itc_available column.
"""

from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Literal

from gst_copilot.recon.rounding import to_paise

Kind = Literal["bool", "enum", "money", "date"]

BLOCKED_SECTIONS = frozenset({"17(5)"})
REVERSAL_RULES = frozenset({"37"})
DISPUTE_REASONS = frozenset(
    {
        "goods_not_received",
        "commercial_dispute",
        "supplier_discrepancy",
        "quality_dispute",
        "price_dispute",
        "pending_verification",
    }
)
DISPUTE_STATUSES = frozenset({"open", "under_review"})
TAX_HEAD_REASONS = frozenset({"pos_restriction", "pos_ineligible"})
TAX_HEAD_ACTIONS = frozenset({"reverse_4b2"})
STATUTORY_TREATMENTS = frozenset({"reverse_4b2"})
ANNUAL_RETURN_STATUSES = frozenset({"not_filed", "filed"})

# column -> (kind, allowed values). Empty allowed set means free text of that kind.
SPEC: dict[str, tuple[Kind, frozenset[str]]] = {
    "blocked": ("bool", frozenset()),
    "blocked_section": ("enum", BLOCKED_SECTIONS),
    "reversal_rule": ("enum", REVERSAL_RULES),
    "reversal_amount": ("money", frozenset()),
    "reclaim": ("bool", frozenset()),
    "reclaim_rule": ("enum", REVERSAL_RULES),
    "disputed": ("bool", frozenset()),
    "dispute_status": ("enum", DISPUTE_STATUSES),
    "dispute_reason": ("enum", DISPUTE_REASONS),
    "statutory_treatment": ("enum", STATUTORY_TREATMENTS),
    "tax_head_reason": ("enum", TAX_HEAD_REASONS),
    "tax_head_action": ("enum", TAX_HEAD_ACTIONS),
    "pos_restricted": ("bool", frozenset()),
    "itc_restricted": ("bool", frozenset()),
    "annual_return_status": ("enum", ANNUAL_RETURN_STATUSES),
    "annual_return_filed_on": ("date", frozenset()),
}

BOOKS_ANNOTATIONS = tuple(SPEC)
GSTR2B_ANNOTATIONS = ("disputed", "pos_restricted", "itc_restricted")

# A column outside the contract that looks statutory must not be ignored.
_STATUTORY_HINTS = (
    "itc", "blocked", "block", "reversal", "reverse", "reclaim", "dispute",
    "cess", "pos", "place_of_supply", "section", "rule", "tax_head", "17(5)",
    "eligib", "restrict", "annual_return", "statutory", "s16", "s17",
)  # fmt: skip


def annotations_for(source: str) -> tuple[str, ...]:
    return BOOKS_ANNOTATIONS if source == "books" else GSTR2B_ANNOTATIONS


def is_statutory_column(column: str) -> bool:
    """True if an unrecognized column name looks like a statutory annotation."""
    c = column.strip().lower()
    return any(h in c for h in _STATUTORY_HINTS)


def _fail(name: str, line: int, col: str, why: str) -> None:
    raise ValueError(f"{name} line {line}: {col} {why}")


def parse_annotations(
    row: dict[str, str],
    source: str,
    name: str,
    line: int,
    total_tax: Decimal,
) -> dict[str, str]:
    """Validate this row's annotation columns and return the Invoice.extra mapping.

    Only non-empty values are returned, so an absent annotation stays absent
    rather than becoming a truthy string the engine would misread.
    """
    out: dict[str, str] = {}
    for col in annotations_for(source):
        raw = (row.get(col) or "").strip()
        if not raw:
            continue
        kind, allowed = SPEC[col]
        if kind == "bool":
            flag = raw.upper()
            if flag not in {"Y", "N"}:
                _fail(name, line, col, f"must be Y or N: {raw!r}")
            if flag == "Y":
                out[col] = "true"
        elif kind == "enum":
            if raw not in allowed:
                _fail(name, line, col, f"must be one of {sorted(allowed)}: {raw!r}")
            out[col] = raw
        elif kind == "money":
            try:
                value = to_paise(Decimal(raw.replace(",", "")))
            except InvalidOperation:
                _fail(name, line, col, f"is not a number: {raw!r}")
            if value < 0:
                _fail(name, line, col, f"must not be negative: {raw!r}")
            if value > total_tax:
                _fail(
                    name,
                    line,
                    col,
                    f"{value} exceeds the row's total tax {total_tax}",
                )
            out[col] = f"{value:.2f}"
        else:  # date
            try:
                date.fromisoformat(raw)
            except ValueError:
                _fail(name, line, col, f"must be YYYY-MM-DD: {raw!r}")
            out[col] = raw
    _check_combinations(out, name, line)
    return out


def _check_combinations(a: dict[str, str], name: str, line: int) -> None:
    """Reject contradictory annotation sets instead of picking a silent winner."""
    blocked = "blocked" in a or "blocked_section" in a
    reclaim = "reclaim" in a or "reclaim_rule" in a
    reversing = "reversal_rule" in a

    if blocked and reclaim:
        _fail(
            name,
            line,
            "blocked/reclaim",
            "are contradictory: section 17(5) credit is permanently ineligible "
            "and cannot be reclaimed",
        )
    if blocked and reversing:
        _fail(
            name,
            line,
            "blocked/reversal_rule",
            "are contradictory: section 17(5) is a permanent 4(B)(1) reversal, "
            "not a temporary rule 37 4(B)(2) reversal",
        )
    if reclaim and reversing:
        _fail(
            name,
            line,
            "reclaim/reversal_rule",
            "are contradictory: the same row cannot reverse and reclaim credit in one return",
        )
    if "reversal_amount" in a and not reversing:
        _fail(name, line, "reversal_amount", "requires reversal_rule=37")
    if ("dispute_reason" in a or "dispute_status" in a) and "disputed" not in a:
        _fail(name, line, "dispute_reason/dispute_status", "require disputed=Y")
    if "statutory_treatment" in a and "disputed" not in a:
        _fail(name, line, "statutory_treatment", "requires disputed=Y")
    if "tax_head_reason" in a and "tax_head_action" in a:
        _fail(
            name,
            line,
            "tax_head_reason/tax_head_action",
            "are contradictory: a place-of-supply restriction is ineligible "
            "4(D)(2), while an election reverses through 4(B)(2)",
        )
    if "annual_return_filed_on" in a and a.get("annual_return_status") != "filed":
        _fail(name, line, "annual_return_filed_on", "requires annual_return_status=filed")
    if a.get("annual_return_status") == "filed" and "annual_return_filed_on" not in a:
        _fail(
            name,
            line,
            "annual_return_status",
            "=filed requires annual_return_filed_on as YYYY-MM-DD",
        )
