"""Claim-level grounding: is each sentence of an answer supported by the passage it cites?

The citation check (rag/prompt.py) only knows a tag was *shown* to the model. ADR 0025
left a gap pinned by a test: a question can quote a real tag next to a false claim, and
if the model repeats both, the tag check passes. This module checks the claim itself,
in code, with no second model call (ADR 0032):

1. Split the answer into claims (lines and sentences); citation tags that follow a
   sentence belong to it.
2. Every number in a claim (days, rates, amounts, rule numbers) must appear in the
   passages it cites (their text, title or section). Ingestion writes numbers as digits
   (ADR 0005), so "thirty days" in the law is "30 days" in the passage.
3. The share of the claim's content words found in those passages must reach
   GROUNDING_MIN_OVERLAP (0.5) to be "supported"; half of that is "weak".

It is a lexical check, so it can't prove a paraphrase right; it is built to catch the
cheap and dangerous failures: an invented rate, day count or amount next to a real tag.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Literal

from gst_copilot.rag.prompt import _CITATION, NOT_COVERED, REFUSAL
from gst_copilot.rag.retriever import RetrievedChunk

Status = Literal["supported", "weak", "unsupported", "uncited"]

_STOP = frozenset(
    """a about above after again against all also am an and any are as at be because been
    before being below between both but by can could did do does doing down during each
    either few for from further had has have having here how if in into is it its itself
    just may might more most must no nor not now of off on once only or other our out over
    own same shall should so some such than that the their them then there these they this
    those through to too under until up upon very was we were what when where whether which
    while who whom why will with within without would you your per any such said""".split()
)
_WORD = re.compile(r"[a-z][a-z0-9]+")
_NUMBER = re.compile(r"(?<![\w.])\d+(?:,\d{2,3})*(?:\.\d+)?")
_SENTENCE_END = re.compile(r"(?<=[.!?;])\s+(?=[A-Z(\[])")
_BULLET = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+")


@dataclass(frozen=True)
class Claim:
    text: str
    refs: list[str]
    status: Status
    overlap: float  # share of content words found in the cited passages (0..1)
    missing_numbers: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class GroundingReport:
    score: float  # supported claims / checked claims; 1.0 when nothing to check
    supported: int
    weak: int
    unsupported: int
    uncited: int
    claims: list[Claim]


def _stem(word: str) -> str:
    for suffix in ("ies", "es", "s"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            return word[: -len(suffix)] + ("y" if suffix == "ies" else "")
    return word


def content_words(text: str) -> set[str]:
    return {_stem(w) for w in _WORD.findall(text.lower()) if len(w) > 2 and w not in _STOP}


def numbers(text: str) -> set[str]:
    """Numbers as written, without thousands separators: "1,00,000" -> "100000"."""
    return {n.replace(",", "") for n in _NUMBER.findall(text)}


def split_claims(answer: str) -> list[tuple[str, list[str]]]:
    """(claim text without tags, its citation tags), in answer order."""
    out: list[tuple[str, list[str]]] = []
    for line in answer.splitlines():
        line = _BULLET.sub("", line).strip()
        if not line:
            continue
        for piece in _SENTENCE_END.split(line):
            refs = _CITATION.findall(piece)
            body = _CITATION.sub("", piece).strip(" .;:,-")
            if not body:
                # Tags alone after a full stop: they cite the sentence before.
                if out and refs:
                    out[-1][1].extend(r for r in refs if r not in out[-1][1])
                continue
            out.append((body, list(dict.fromkeys(refs))))
    return out


def _is_meta(text: str) -> bool:
    """The refusal / not-covered sentences and headings are not claims about the law."""
    low = text.lower()
    for sentence in (REFUSAL, NOT_COVERED):
        if sentence.lower().rstrip(".") in low:
            return True
    # A short line with a number ("GST is 0%") is a claim; one without is a heading.
    return not numbers(text) and len(content_words(text)) < 3


def check_grounding(
    answer: str, passages: Iterable[RetrievedChunk], min_overlap: float = 0.5
) -> GroundingReport:
    by_ref = {p.ref: p for p in passages}
    claims: list[Claim] = []
    for text, refs in split_claims(answer):
        if _is_meta(text):
            continue
        if not refs:
            claims.append(Claim(text, refs, "uncited", 0.0))
            continue
        cited = [by_ref[r] for r in refs if r in by_ref]
        evidence = " ".join(f"{p.title} {p.section or ''} {p.text}" for p in cited)
        words = content_words(text)
        overlap = len(words & content_words(evidence)) / len(words) if words else 0.0
        missing = sorted(numbers(text) - numbers(evidence), key=lambda n: (len(n), n))
        if not cited or missing or overlap < min_overlap / 2:
            status: Status = "unsupported"
        elif overlap < min_overlap:
            status = "weak"
        else:
            status = "supported"
        claims.append(Claim(text, refs, status, round(overlap, 3), missing))

    count = {s: sum(c.status == s for c in claims) for s in ("supported", "weak", "unsupported")}
    uncited = sum(c.status == "uncited" for c in claims)
    checked = len(claims)
    return GroundingReport(
        score=round(count["supported"] / checked, 3) if checked else 1.0,
        supported=count["supported"],
        weak=count["weak"],
        unsupported=count["unsupported"],
        uncited=uncited,
        claims=claims,
    )
