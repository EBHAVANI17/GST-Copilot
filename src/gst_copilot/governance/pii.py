"""Mask personal data in free text before it reaches a model, a log or the audit trail.

What is masked (ADR 0030): e-mail addresses, PAN, Aadhaar (Verhoeff check digit), Indian
mobile numbers, payment card numbers (Luhn check digit) and bank account numbers written
next to "account" / "A/c". GSTINs are kept on purpose: a GSTIN identifies a business,
contains a PAN in positions 3-12, and many GST questions are about one ("is 27AAPFU0939F1ZV
valid?"). The PAN pattern needs a word boundary, so the PAN inside a GSTIN is not matched.

Check digits keep false positives down: an amount like 234567890123 is not masked as an
Aadhaar number unless its last digit is the Verhoeff check digit of the first eleven.
"""

import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field

# Verhoeff tables (dihedral group D5), used by UIDAI for the Aadhaar check digit.
_D = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9],
    [1, 2, 3, 4, 0, 6, 7, 8, 9, 5],
    [2, 3, 4, 0, 1, 7, 8, 9, 5, 6],
    [3, 4, 0, 1, 2, 8, 9, 5, 6, 7],
    [4, 0, 1, 2, 3, 9, 5, 6, 7, 8],
    [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
    [6, 5, 9, 8, 7, 1, 0, 4, 3, 2],
    [7, 6, 5, 9, 8, 2, 1, 0, 4, 3],
    [8, 7, 6, 5, 9, 3, 2, 1, 0, 4],
    [9, 8, 7, 6, 5, 4, 3, 2, 1, 0],
]
_P = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9],
    [1, 5, 7, 6, 2, 8, 3, 0, 9, 4],
    [5, 8, 0, 3, 7, 9, 6, 1, 4, 2],
    [8, 9, 1, 6, 0, 4, 3, 5, 2, 7],
    [9, 4, 5, 3, 1, 2, 6, 8, 7, 0],
    [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
    [2, 7, 9, 3, 8, 0, 6, 4, 1, 5],
    [7, 0, 4, 6, 9, 1, 3, 2, 5, 8],
]


def verhoeff_ok(digits: str) -> bool:
    """True if the last digit is the Verhoeff check digit of the others."""
    c = 0
    for i, ch in enumerate(reversed(digits)):
        c = _D[c][_P[i % 8][int(ch)]]
    return c == 0


def luhn_ok(digits: str) -> bool:
    """True if the number passes the Luhn check used by payment cards."""
    total = 0
    for i, ch in enumerate(reversed(digits)):
        n = int(ch)
        if i % 2 == 1:
            n = n * 2 - 9 if n > 4 else n * 2
        total += n
    return total % 10 == 0


def _digits(s: str) -> str:
    return re.sub(r"\D", "", s)


@dataclass(frozen=True)
class _Rule:
    kind: str
    pattern: re.Pattern[str]
    valid: Callable[[str], bool] = lambda _: True
    group: int = 0  # which group to replace (0 = the whole match)


# Order matters: longer and checked numbers first, so a card is not half-masked as a phone.
RULES: tuple[_Rule, ...] = (
    _Rule("EMAIL", re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")),
    _Rule(
        "CARD",
        re.compile(r"(?<![\d-])(?:\d[ -]?){12,18}\d(?![\d-])"),
        lambda m: 13 <= len(_digits(m)) <= 19 and luhn_ok(_digits(m)),
    ),
    _Rule(
        "AADHAAR",
        re.compile(r"(?<!\d)[2-9]\d{3}[ -]?\d{4}[ -]?\d{4}(?!\d)"),
        lambda m: verhoeff_ok(_digits(m)),
    ),
    _Rule(
        "BANK_ACCOUNT",
        re.compile(
            r"(?i)\b(?:a/c|acct|account)(?:\s*(?:no\.?|number|#))?\s*[:.-]?\s*(\d{9,18})(?!\d)"
        ),
        group=1,
    ),
    _Rule("PHONE", re.compile(r"(?<![\w+])(?:\+91[ -]?|0)?[6-9]\d{4}[ -]?\d{5}(?!\d)")),
    _Rule("PAN", re.compile(r"\b[A-Z]{3}[ABCFGHJLPT][A-Z]\d{4}[A-Z]\b")),
)


@dataclass(frozen=True)
class MaskResult:
    text: str
    found: dict[str, int] = field(default_factory=dict)  # kind -> how many were masked

    @property
    def masked(self) -> bool:
        return bool(self.found)


def mask(text: str) -> MaskResult:
    """Replace personal data with [KIND] placeholders. Pure: no I/O, no model."""
    counts: Counter[str] = Counter()
    for rule in RULES:

        def repl(m: re.Match[str], rule: _Rule = rule) -> str:
            value = m.group(rule.group)
            if not rule.valid(value):
                return m.group(0)
            counts[rule.kind] += 1
            if rule.group == 0:
                return f"[{rule.kind}]"
            start, end = m.start(rule.group) - m.start(0), m.end(rule.group) - m.start(0)
            whole = m.group(0)
            return whole[:start] + f"[{rule.kind}]" + whole[end:]

        text = rule.pattern.sub(repl, text)
    return MaskResult(text, dict(counts))
