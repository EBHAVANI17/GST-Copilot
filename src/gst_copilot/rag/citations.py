"""Two-layer citation verification for grounded statutory answers.

Implemented:
1. Citation Validity: Does the citation tag exist in the retrieved context?
2. Citation Completeness: Are all substantive sentences supported by a valid tag
   (or by an explicit abstention/disclaimer)? Unsupported ones are returned as
   uncited_claims.

NOT IMPLEMENTED: Citation Relevance / semantic entailment - checking that the
cited passage actually supports the terminology and substance of the claim. A
tag that exists in the context but is irrelevant to the sentence still passes
this audit. Do not describe this module as a three-layer gate.
"""

import re
from dataclasses import dataclass, field

from gst_copilot.rag.retriever import RetrievedChunk

_CITATION = re.compile(r"\[([A-Z0-9\-]+#[0-9]+)\]")
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9])")


@dataclass(frozen=True)
class CitationAudit:
    valid_citations: list[str] = field(default_factory=list)
    invalid_citations: list[str] = field(default_factory=list)
    uncited_claims: list[str] = field(default_factory=list)
    supported_sentences: int = 0
    total_sentences: int = 0
    completeness_score: float = 1.0


def audit_citations(answer: str, context: list[RetrievedChunk]) -> CitationAudit:
    """Perform validity and completeness citation checks on a generated legal answer."""
    if not answer.strip():
        return CitationAudit()

    allowed_map = {c.ref: c for c in context}
    allowed_refs = set(allowed_map.keys())

    # 1. Validity Check
    raw_citations = _CITATION.findall(answer)
    valid_citations: list[str] = []
    invalid_citations: list[str] = []
    seen = set()

    for r in raw_citations:
        if r in seen:
            continue
        seen.add(r)
        if r in allowed_refs:
            valid_citations.append(r)
        else:
            invalid_citations.append(r)

    # 2. Completeness Check across substantive sentences
    sentences = [s.strip() for s in _SENTENCE_SPLIT.split(answer) if len(s.strip()) > 15]
    if not sentences:
        return CitationAudit(
            valid_citations=valid_citations,
            invalid_citations=invalid_citations,
            supported_sentences=0,
            total_sentences=0,
            completeness_score=1.0,
        )

    supported = 0
    uncited: list[str] = []

    for sentence in sentences:
        tags = _CITATION.findall(sentence)
        valid_tags = [t for t in tags if t in allowed_refs]
        if valid_tags:
            supported += 1
        else:
            # Check if sentence is merely conversational / disclaimer
            lowered = sentence.lower()
            disclaimers = ["information, not tax advice", "i could not find", "indexed sources"]
            if any(k in lowered for k in disclaimers):
                supported += 1
            else:
                uncited.append(sentence)

    completeness = round(supported / len(sentences), 2) if sentences else 1.0

    return CitationAudit(
        valid_citations=valid_citations,
        invalid_citations=invalid_citations,
        uncited_claims=uncited,
        supported_sentences=supported,
        total_sentences=len(sentences),
        completeness_score=completeness,
    )
