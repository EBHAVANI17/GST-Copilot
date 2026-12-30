"""Text clean-up around speech (ADR 0060). Pure functions, so they are easy to test.

fix_transcript: speech models hear "GSTR 3B" as "G S T R three B", "ITC" as "I T C",
"e-way bill" as "e way bill". The law search matches exact terms, so these are put
back into the form the statutes use before the question reaches the search.

speech_text: answers carry citation tags like [CGST-ACT-2017#16] and Markdown. Read
aloud, those are noise, so they are removed and abbreviations are spoken in full.
"""

import re

# Whisper's `prompt` biases it towards these spellings (it reads them as earlier
# context). Kept short: Whisper uses only the last ~224 tokens of the prompt.
GLOSSARY_PROMPT = (
    "GST question about ITC, GSTIN, CGST, SGST, IGST, UTGST, GSTR-1, GSTR-3B, GSTR-2B, "
    "GSTR-9, HSN, SAC, e-way bill, e-invoice, reverse charge, place of supply, "
    "composition scheme, section 16, rule 36, rule 42, ASMT-10, DRC-01, TDS, TCS, PAN, TAN."
)

_NUMBER_WORDS = {
    "one": "1",
    "two": "2",
    "three": "3",
    "four": "4",
    "five": "5",
    "six": "6",
    "seven": "7",
    "eight": "8",
    "nine": "9",
    "ten": "10",
}
_NUM = r"(\d{1,2}|" + "|".join(_NUMBER_WORDS) + r")"
_ACRONYMS = (
    "GSTIN",
    "GSTR",
    "UTGST",
    "CGST",
    "SGST",
    "IGST",
    "GST",
    "ITC",
    "HSN",
    "SAC",
    "TDS",
    "TCS",
    "PAN",
    "TAN",
    "RCM",
    "ARN",
    "DIN",
)


def _spaced(word: str) -> str:
    """'ITC' -> a pattern for 'I T C', 'I.T.C.', 'i-t-c' (letters said one by one)."""
    return r"\b" + r"[\s.\-]*".join(re.escape(ch) for ch in word) + r"\b\.?"


def _num(token: str) -> str:
    return _NUMBER_WORDS.get(token.lower(), token)


def fix_transcript(text: str) -> str:
    """Put GST terms a speech model mangled back into their written form."""
    out = " ".join(text.split())
    # Return forms first: "G S T R three B", "GSTR 3b", "gst r-1" -> GSTR-3B, GSTR-1
    out = re.sub(
        _spaced("GSTR")[:-3] + r"[\s.\-]*" + _NUM + r"(?:[\s.\-]*([ABC])\b)?",
        lambda m: f"GSTR-{_num(m.group(1))}{(m.group(2) or '').upper()}",
        out,
        flags=re.IGNORECASE,
    )
    out = re.sub(
        r"\bGST[\s.\-]*R[\s.\-]*" + _NUM + r"(?:[\s.\-]*([ABC])\b)?",
        lambda m: f"GSTR-{_num(m.group(1))}{(m.group(2) or '').upper()}",
        out,
        flags=re.IGNORECASE,
    )
    for word in _ACRONYMS:
        out = re.sub(_spaced(word), word, out, flags=re.IGNORECASE)
    out = re.sub(
        r"\be[\s\-]?way[\s\-]?bills?\b",
        lambda m: "e-way bill" + ("s" if m.group(0).lower().endswith("s") else ""),
        out,
        flags=re.IGNORECASE,
    )
    out = re.sub(
        r"\be[\s\-]?invoic(e|es|ing)\b",
        lambda m: "e-invoic" + m.group(1).lower(),
        out,
        flags=re.IGNORECASE,
    )
    # Notice forms: "ASMT 10", "D R C 01" -> ASMT-10, DRC-01
    out = re.sub(
        r"\b(ASMT|DRC|REG|RFD|PMT)[\s.\-]*(\d{1,2})\b",
        lambda m: f"{m.group(1).upper()}-{m.group(2).zfill(2)}",
        out,
        flags=re.IGNORECASE,
    )
    out = re.sub(
        r"\bD[\s.]*R[\s.]*C[\s.\-]*(\d{1,2})\b",
        lambda m: f"DRC-{m.group(1).zfill(2)}",
        out,
        flags=re.IGNORECASE,
    )
    # "section sixteen" style numbers stay as said; Whisper writes digits for these.
    return out.strip()


_CITATION = re.compile(r"\s*\[[A-Z0-9][A-Z0-9\-]*#\d+(?:\s*,\s*[A-Z0-9][A-Z0-9\-]*#\d+)*\]")


def speech_text(answer: str, limit: int = 4000) -> str:
    """The answer as it should be read aloud: no tags, no Markdown, abbreviations spoken."""
    t = _CITATION.sub("", answer or "")
    t = re.sub(r"`{1,3}", "", t)
    t = re.sub(r"\*\*|__|\*|#{1,6}\s*", "", t)
    t = re.sub(r"^\s*[-*\u2022]\s+", "", t, flags=re.MULTILINE)  # bullets
    t = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", t)  # links: keep the words
    t = re.sub(r"\bRs\.?\s*(?=\d)", "rupees ", t)
    t = re.sub(r"\u20b9\s*(?=\d)", "rupees ", t)
    t = re.sub(r"\bu/s\.?\s*", "under section ", t, flags=re.IGNORECASE)
    t = re.sub(r"\bs\.\s*(?=\d)", "section ", t)
    t = re.sub(r"\bss\.\s*(?=\d)", "sections ", t)
    t = re.sub(r"\br\.\s*(?=\d)", "rule ", t)
    t = re.sub(r"\bw\.e\.f\.?", "with effect from", t, flags=re.IGNORECASE)
    t = re.sub(r"\bi\.e\.", "that is", t, flags=re.IGNORECASE)
    t = re.sub(r"\be\.g\.", "for example", t, flags=re.IGNORECASE)
    t = re.sub(r"\bviz\.", "namely", t, flags=re.IGNORECASE)
    t = " ".join(t.split())
    if len(t) > limit:
        cut = t[:limit]
        end = max(cut.rfind(". "), cut.rfind("? "))
        t = cut[: end + 1] if end > limit // 2 else cut
    return t.strip()
