"""Pull the facts out of a GST notice's text: form, reference, dates, period, sections,
amounts and the reply deadline. Pure regular expressions, no model, so it works offline
and the same notice always gives the same answer. Anything not found is left empty for
the user to fill in.
"""

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from gst_copilot.notices.forms import FORMS, form_info

MONTHS = {
    m: i
    for i, m in enumerate(
        ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1
    )
}

_FORM_RE = re.compile(
    r"\bFORM\s*(?:GST\s*)?[-\s]*("
    + "|".join(
        re.escape(f).replace(r"\-", r"\s*-?\s*") for f in sorted(FORMS, key=len, reverse=True)
    )
    + r")\b",
    re.I,
)
_BARE_FORM_RE = re.compile(
    r"\b("
    + "|".join(
        re.escape(f).replace(r"\-", r"\s*-\s*") for f in sorted(FORMS, key=len, reverse=True)
    )
    + r")\b",
    re.I,
)
_DIN_RE = re.compile(r"\bDIN\s*(?:No\.?|Number)?\s*[:\-]?\s*([A-Z0-9]{10,25})\b", re.I)
_REF_RE = re.compile(
    r"\b(?:Reference|Ref\.?|Notice|SCN|Order)\s*(?:No\.?|Number)\s*[:\-.]?\s*([A-Z0-9][A-Z0-9/\-_.]{3,40})",
    re.I,
)
_GSTIN_RE = re.compile(r"\b([0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z])\b")
_SECTION_RE = re.compile(
    r"\b(?:sections?|u/s\.?|under\s+s\.)\s*((?:\d{1,3}[A-Z]?(?:\s*\(\s*\w+\s*\))*(?:\s*(?:,|and|&|/)\s*)?)+)",
    re.I,
)
_RULE_RE = re.compile(
    r"\brules?\s+((?:\d{1,3}[A-Z]?(?:\s*\(\s*\w+\s*\))*(?:\s*(?:,|and|&)\s*)?)+)", re.I
)
_NUM_SECTION_RE = re.compile(r"(\d{1,3}[A-Z]?)((?:\s*\(\s*\w+\s*\))*)")
_AMOUNT_RE = re.compile(r"(?:Rs\.?|INR|₹)\s*([\d,]+(?:\.\d{1,2})?)(?:\s*/-)?", re.I)
_DATE_PATTERNS = [
    re.compile(r"\b(\d{1,2})[./-](\d{1,2})[./-](\d{4})\b"),  # 15/11/2026, 15.11.2026
    re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b"),  # 2026-11-15
    re.compile(
        r"\b(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]{3,9})[,.]?\s+(\d{4})\b"
    ),  # 15 November 2026
]
_ISSUED_RE = re.compile(r"\b(?:Date(?:d)?|Date\s+of\s+(?:issue|notice))\s*[:\-]?\s*", re.I)
_DUE_EXPLICIT_RE = re.compile(
    r"(?:on\s+or\s+before|not\s+later\s+than|by|latest\s+by|before|due\s+date\s*[:\-]?)\s+", re.I
)
_WITHIN_RE = re.compile(
    r"within\s+(?:a\s+period\s+of\s+)?(\d{1,3}|seven|fifteen|thirty|ten|three)\s*(?:\(\w+\)\s*)?(working\s+)?days",
    re.I,
)
_WORDS = {"three": 3, "seven": 7, "ten": 10, "fifteen": 15, "thirty": 30}
_FY_RE = re.compile(
    r"\b(?:F\.?\s?Y\.?|financial\s+year)\s*[:\-]?\s*(\d{4})\s*[-–]\s*(\d{2,4})\b", re.I
)
_PERIOD_RE = re.compile(
    r"\b(?:tax\s+period|period)\s*(?:from|:|-)?\s*([A-Za-z]{3,9}[\s,'-]*\d{2,4})\s*(?:to|-|–)\s*([A-Za-z]{3,9}[\s,'-]*\d{2,4})",
    re.I,
)


@dataclass
class NoticeFacts:
    form: str | None = None
    title: str | None = None
    din: str | None = None
    reference_no: str | None = None
    gstin: str | None = None
    issued_on: date | None = None
    reply_due: date | None = None
    reply_due_source: str = "none"  # "notice_date" | "notice_days" | "typical" | "none"
    period: str | None = None
    sections: list[str] = field(default_factory=list)
    rules: list[str] = field(default_factory=list)
    amounts: list[Decimal] = field(default_factory=list)
    amount_demanded: Decimal | None = None
    warnings: list[str] = field(default_factory=list)


def _date_at(text: str, start: int = 0) -> tuple[date, int] | None:
    """The first date in text[start:start+60], and where it ends."""
    window = text[start : start + 60]
    best: tuple[int, date, int] | None = None
    for i, pat in enumerate(_DATE_PATTERNS):
        m = pat.search(window)
        if not m:
            continue
        try:
            if i == 0:
                d = date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
            elif i == 1:
                d = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            else:
                month = MONTHS.get(m.group(2)[:3].lower())
                if month is None:
                    continue
                d = date(int(m.group(3)), month, int(m.group(1)))
        except ValueError:
            continue
        if best is None or m.start() < best[0]:
            best = (m.start(), d, start + m.end())
    return (best[1], best[2]) if best else None


def _all_dates(text: str) -> list[date]:
    out: list[date] = []
    pos = 0
    while pos < len(text):
        found = _date_at(text, pos)
        if found is None:
            pos += 50
            continue
        out.append(found[0])
        pos = found[1]
    return out


def add_working_days(start: date, days: int) -> date:
    """Days counted Monday to Friday. Public holidays are not known here."""
    d = start
    while days > 0:
        d += timedelta(days=1)
        if d.weekday() < 5:
            days -= 1
    return d


def _provisions(regex: re.Pattern[str], text: str) -> list[str]:
    found: list[str] = []
    for m in regex.finditer(text):
        for num, sub in _NUM_SECTION_RE.findall(m.group(1)):
            item = num + re.sub(r"\s+", "", sub)
            if item not in found:
                found.append(item)
    return found


def parse_notice(text: str) -> NoticeFacts:
    facts = NoticeFacts()
    flat = re.sub(r"[ \t\r\f\v]+", " ", text)

    m = _FORM_RE.search(flat) or _BARE_FORM_RE.search(flat)
    if m:
        code = re.sub(r"\s+", "", m.group(1).upper())
        code = code if "-" in code else re.sub(r"^([A-Z]+)(\d)", r"\1-\2", code)
        if code in FORMS:
            facts.form = code
            facts.title = FORMS[code].title
    if m := _DIN_RE.search(flat):
        facts.din = m.group(1).upper()
    for m in _REF_RE.finditer(flat):
        ref = m.group(1).rstrip(".,")
        if any(ch.isdigit() for ch in ref) and ref.upper() != facts.din:
            facts.reference_no = ref
            break
    if m := _GSTIN_RE.search(flat.upper()):
        facts.gstin = m.group(1)

    if m := _ISSUED_RE.search(flat):
        found = _date_at(flat, m.end())
        if found:
            facts.issued_on = found[0]
    if facts.issued_on is None:
        dates = _all_dates(flat[:600])
        if dates:
            facts.issued_on = dates[0]

    # Reply deadline: an explicit date in the notice, else "within N days" of issue.
    for m in _DUE_EXPLICIT_RE.finditer(flat):
        found = _date_at(flat, m.end())
        if found and (facts.issued_on is None or found[0] >= facts.issued_on):
            context = flat[max(0, m.start() - 160) : m.start()].lower()
            if any(
                w in context
                for w in (
                    "reply",
                    "respond",
                    "furnish",
                    "explain",
                    "direct",
                    "submit",
                    "appear",
                    "file",
                    "show cause",
                    "pay",
                )
            ):
                facts.reply_due = found[0]
                facts.reply_due_source = "notice_date"
                break
    if facts.reply_due is None and (m := _WITHIN_RE.search(flat)):
        n = int(m.group(1)) if m.group(1).isdigit() else _WORDS[m.group(1).lower()]
        if facts.issued_on:
            facts.reply_due = (
                add_working_days(facts.issued_on, n)
                if m.group(2)
                else facts.issued_on + timedelta(days=n)
            )
            facts.reply_due_source = "notice_days"
        else:
            facts.warnings.append(
                f"The notice gives {n} days to reply but no issue date was found."
            )
    info = form_info(facts.form)
    if facts.reply_due is None and info and info.typical_days and facts.issued_on:
        facts.reply_due = (
            add_working_days(facts.issued_on, info.typical_days)
            if info.working_days
            else facts.issued_on + timedelta(days=info.typical_days)
        )
        facts.reply_due_source = "typical"
        facts.warnings.append(
            f"No reply date found in the notice: assumed the usual {info.typical_days}"
            f"{' working' if info.working_days else ''} days for {info.form}. Check it."
        )

    if m := _FY_RE.search(flat):
        end = m.group(2)
        facts.period = f"FY {m.group(1)}-{end[-2:]}"
    elif m := _PERIOD_RE.search(flat):
        facts.period = f"{m.group(1).strip()} to {m.group(2).strip()}"

    facts.sections = _provisions(_SECTION_RE, flat)
    facts.rules = _provisions(_RULE_RE, flat)

    for m in _AMOUNT_RE.finditer(flat):
        try:
            value = Decimal(m.group(1).replace(",", ""))
        except InvalidOperation:
            continue
        if value > 0 and value not in facts.amounts:
            facts.amounts.append(value)
    if facts.amounts:
        facts.amount_demanded = max(facts.amounts)

    if facts.form is None:
        facts.warnings.append("Form not recognised: choose it by hand.")
    if facts.issued_on is None:
        facts.warnings.append("Issue date not found.")
    return facts
