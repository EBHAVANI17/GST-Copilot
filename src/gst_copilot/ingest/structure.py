"""Structure-aware chunking (M2): one section or rule per chunk.

Why: the M1 baseline cut documents into fixed 1,200-character windows. A window
often mixed the end of one section with the start of the next, and a short
sub-section (for example s.16(3)) was diluted inside a chunk that was mostly about
something else, so its embedding did not match questions about it.

Three steps:
1. strip_noise: drop running page headers ("CHAPTER V INPUT TAX CREDIT" on every
   page), amendment footnotes ("111 Substituted w.e.f. ...") and footnote markers
   ("[furnished]67" -> "[furnished]").
2. split_sections: find headings such as "16. Eligibility and conditions for taking
   input tax credit.—(1)" (Act) or "36. Documentary requirements ... .-(1)" (Rules).
3. chunk_sections: one chunk per section. A long section is split at its
   sub-sections "(1)", "(2)", ... and every piece starts with a context header,
   e.g. "Section 16. Eligibility and conditions for taking input tax credit",
   so even a small piece says what it is about.

Words broken by PDF extraction ("o f", "Income -\ntax") are repaired first, see
repair.py. Numbers written in words get their digits added ("one hundred and eighty (180)
days"), see numbers.py.

Documents without detectable headings (circulars, notifications) fall back to the
fixed-size chunks from M1.
"""

import re
from collections import Counter
from dataclasses import dataclass

from gst_copilot.ingest.chunking import chunk_text
from gst_copilot.ingest.numbers import annotate_numbers
from gst_copilot.ingest.repair import repair_text

# Bumped whenever the output of this module changes, so the pipeline re-chunks
# documents that were indexed with an older version.
STRUCTURE_VERSION = "v4"  # v4: label FRONT, Schedules, and Removal of Difficulties Orders


@dataclass(frozen=True)
class Section:
    number: str | None  # "16", "43A"; None for text before the first heading
    heading: str | None
    body: str


@dataclass(frozen=True)
class Piece:
    text: str
    section: str | None


# --- 1. Noise -----------------------------------------------------------------

# "111 Substituted w.e.f. 01.07.2017 for ..." (amendment notes printed at the page foot)
_FOOTNOTE_START = re.compile(
    r"^\d{1,3}\s+(Substituted|Inserted|Omitted|Added|Renumbered|Re-numbered|"
    r"Brought into force|Vide|The words|Words)\b",
)
# "]67" -> "]": the footnote number printed right after an amended passage
_FOOTNOTE_MARKER = re.compile(r"\]\s?\d{1,3}\b")


def strip_noise(text: str, min_repeats: int = 4) -> str:
    lines = text.split("\n")

    # Running headers: short lines that repeat on many pages.
    counts = Counter(ln.strip() for ln in lines if ln.strip())
    repeated = {
        ln
        for ln, n in counts.items()
        if n >= min_repeats and len(ln) <= 80 and not ln.startswith("(")
    }

    kept: list[str] = []
    wrapped = 0  # how many more wrapped footnote lines may follow
    seen_schedules: set[str] = set()
    has_174 = bool(re.search(r"^174\.\s+", text, re.MULTILINE))
    past_174 = not has_174
    for line in lines:
        s = line.strip()
        if has_174 and re.match(r"^174\.\s+", s):
            past_174 = True
        if _FOOTNOTE_START.match(s):
            wrapped = 2
            continue
        if wrapped and s and _looks_like_continuation(s):
            wrapped -= 1
            continue
        wrapped = 0
        if s in repeated:
            # Keep the first occurrence of a Schedule heading (e.g. SCHEDULE II)
            # after s.174 even if it repeats across pages as a running header;
            # drop TOC/earlier occurrences and subsequent running-header repeats.
            if past_174 and re.match(r"^SCHEDULE\s+[IVX]+$", s) and s not in seen_schedules:
                seen_schedules.add(s)
            else:
                continue
        kept.append(line)

    out = "\n".join(kept)
    out = _FOOTNOTE_MARKER.sub("]", out)
    return re.sub(r"\n{3,}", "\n\n", out).strip()


def _looks_like_continuation(line: str) -> bool:
    """A wrapped footnote line, e.g. 'Act, 2020 (No. 12 of 2020)-Brought into force ...'."""
    return bool(re.search(r"\b(Act|Rules?|Notification|w\.e\.f|No\.)\b", line)) and not re.match(
        r"^\(?\d+[A-Z]?[.)]", line
    )


# --- 2. Sections ----------------------------------------------------------------

# Line start, optional "[" (inserted by amendment), number, ". ", a heading that starts
# with a capital letter and may wrap over two lines, then ".—" / ". —" / ".-" / ".–".
# PDFs print the dash in several ways: hyphen, en dash, em dash, horizontal bar.
_DASH = "-\u2013\u2014\u2015"
_HEADING = re.compile(
    r"^\[?(?P<num>\d{1,3}[A-Z]{0,3})\.\s+"
    rf"(?P<head>[A-Z](?:[^\n{_DASH[1:]}]|\n(?!\n)){{2,250}}?)"
    rf"\s*\.\s*[{_DASH}]+\s*",
    re.MULTILINE,
)

# Tail headings in the CGST Act (only scanned after section 174):
_TAIL_HEADING = re.compile(
    r"^(?:"
    r"SCHEDULE\s+(?P<sched>[IVX]+)\b"
    r"|Order\s+No\.\s*(?P<ord_num>\d{1,2})\s*/\s*(?P<ord_yr>\d{4})\s*-\s*(?P<ord_tax>Central\s+Tax|GST)\b"
    r")",
    re.MULTILINE,
)


def _split_tail(tail_text: str) -> list[Section]:
    """Split appended Schedules and Removal of Difficulties Orders after s.174."""
    matches = list(_TAIL_HEADING.finditer(tail_text))
    if not matches:
        return []
    out: list[Section] = []
    for m, nxt in zip(matches, [*matches[1:], None], strict=True):
        end = nxt.start() if nxt else len(tail_text)
        body = tail_text[m.end() : end].strip()
        if m.group("sched"):
            roman = m.group("sched")
            out.append(Section(f"SCHEDULE-{roman}", f"Schedule {roman}", body))
        else:
            num = m.group("ord_num")
            yr = m.group("ord_yr")
            tax = " ".join(m.group("ord_tax").split())
            tax_code = "GST" if tax.upper() == "GST" else "CT"
            sec_id = f"ORDER-{int(num):02d}-{yr}-{tax_code}"
            heading = f"Removal of Difficulties Order No. {num}/{yr}-{tax}"
            out.append(Section(sec_id, heading, body))
    return out


def split_sections(text: str) -> list[Section]:
    matches = list(_HEADING.finditer(text))
    if not matches:
        return [Section(None, None, text.strip())] if text.strip() else []

    sections: list[Section] = []
    preamble = text[: matches[0].start()].strip()
    if preamble:
        sections.append(Section(None, None, preamble))

    # Act-specific: anchor tail detection strictly after section 174 (last CGST Act section).
    tail_idx = next((i for i, m in enumerate(matches) if m.group("num") == "174"), None)
    main_matches = matches[: tail_idx + 1] if tail_idx is not None else matches

    for i, m in enumerate(main_matches):
        nxt = main_matches[i + 1] if i + 1 < len(main_matches) else None
        end = nxt.start() if nxt else len(text)
        heading = " ".join(m.group("head").split())
        raw_slice = text[m.end() : end]

        if tail_idx is not None and i == tail_idx:
            tail_matches = list(_TAIL_HEADING.finditer(raw_slice))
            if tail_matches:
                body = raw_slice[: tail_matches[0].start()].strip()
                sections.append(Section(m.group("num"), heading, body))
                sections.extend(_split_tail(raw_slice))
                break

        sections.append(Section(m.group("num"), heading, raw_slice.strip()))
    return sections


# --- 3. Chunks ------------------------------------------------------------------

_SUBSECTION = re.compile(r"\n(?=\[?\(\d{1,2}[A-Z]?\))")  # a line starting with "(2)" or "[(4)"

_LABEL = {"act": "Section", "rule": "Rule"}


def chunk_sections(
    sections: list[Section], size: int, overlap: int, doc_type: str = "act"
) -> list[Piece]:
    label = _LABEL.get(doc_type, "Para")
    has_headings = any(s.number is not None for s in sections)
    pieces: list[Piece] = []
    for sec in sections:
        if sec.number is None:
            front_label = "FRONT" if (has_headings and doc_type in ("act", "rule")) else None
            pieces.extend(Piece(t, front_label) for t in chunk_text(sec.body, size, overlap))
            continue
        if sec.number.startswith(("SCHEDULE-", "ORDER-")):
            header = sec.heading or sec.number
        else:
            header = f"{label} {sec.number}. {sec.heading}"
        budget = max(size - len(header) - 1, size // 2)
        for part in _pack(sec.body, budget, overlap):
            pieces.append(Piece(f"{header}\n{part}", sec.number))
    return pieces


def _pack(body: str, budget: int, overlap: int) -> list[str]:
    """Group whole sub-sections into pieces of at most `budget` characters."""
    if len(body) <= budget:
        return [body] if body else [""]
    out: list[str] = []
    current = ""
    for unit in _SUBSECTION.split(body):
        unit = unit.strip()
        if not unit:
            continue
        if len(unit) > budget:  # one huge sub-section: fall back to windows
            if current:
                out.append(current)
                current = ""
            out.extend(chunk_text(unit, budget, min(overlap, budget // 4)))
        elif current and len(current) + 1 + len(unit) > budget:
            out.append(current)
            current = unit
        else:
            current = f"{current}\n{unit}" if current else unit
    if current:
        out.append(current)
    return out


def structured_chunks(text: str, size: int, overlap: int, doc_type: str) -> list[Piece]:
    """Repair, clean, write numbers in digits, split into sections, chunk (pipeline entry)."""
    clean = annotate_numbers(strip_noise(repair_text(text)))
    return chunk_sections(split_sections(clean), size, overlap, doc_type)
