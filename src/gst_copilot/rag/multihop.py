"""Query decomposition, multi-hop planning, and evidence coverage analysis for GST questions.

Single-shot RAG fails on compound inquiries that span multiple statutory domains
(e.g., composition levy + blocked credits, or depreciation + time limits).
The query planner:
1. Classifies the query intent (direct vs compound vs cross-domain)
2. Decomposes compound questions into targeted, validated sub-queries
3. Retrieves evidence across multiple sections and fuses them via Reciprocal Rank Fusion
4. Performs evidence coverage analysis to detect missing legal evidence.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass, field

from gst_copilot.rag.retriever import RetrievedChunk

# Connectors and contrastive patterns indicating compound queries
_SPLIT_PATTERNS = re.compile(
    r"\b(?:and\s+also|as\s+well\s+as|additionally|furthermore|along\s+with|;\s*|\?\s+)\b",
    re.IGNORECASE,
)

# Dual-concept trigger pairs (e.g. asking about two distinct legal mechanisms together)
_COMPOUND_TRIGGERS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b(depreciation|income[- ]tax)\b", re.I), "depreciation under income tax act"),
    (
        re.compile(r"\b(composition|composition\s+scheme)\b", re.I),
        "composition levy eligibility section 10",
    ),
    (re.compile(r"\b(reverse\s+charge|rcm)\b", re.I), "reverse charge liability section 9"),
    (
        re.compile(r"\b(blocked\s+credit|section\s+17\s*\(5\)|ineligible)\b", re.I),
        "blocked input tax credit section 17(5)",
    ),
    (
        re.compile(r"\b(180\s*days|payment\s+to\s+supplier|add[- ]back)\b", re.I),
        "payment within 180 days and output tax liability reversal",
    ),
    (
        re.compile(r"\b(rule\s*36|documents|invoice\s+possession)\b", re.I),
        "documentary requirements under rule 36",
    ),
    (
        re.compile(r"\b(time\s*limit|cut[- ]off|november|september)\b", re.I),
        "time limit for claiming input tax credit",
    ),
]


@dataclass(frozen=True)
class QueryPlan:
    """Structured execution plan for complex statutory questions."""

    intent: str  # "direct", "compound_multihop", or "cross_domain"
    sub_queries: list[str] = field(default_factory=list)
    coverage: dict[str, bool] = field(default_factory=dict)
    missing_evidence: list[str] = field(default_factory=list)


def classify_query(question: str) -> str:
    """Classify the user's statutory query intent."""
    clean = question.strip()
    if not clean:
        return "direct"
    if len(_SPLIT_PATTERNS.findall(clean)) >= 1 or "?" in clean[:-1]:
        return "compound_multihop"
    matched = [t for p, t in _COMPOUND_TRIGGERS if p.search(clean)]
    if len(matched) >= 2:
        return "cross_domain"
    return "direct"


def validate_subqueries(sub_queries: list[str]) -> list[str]:
    """Validate, clean, and deduplicate planned sub-queries."""
    valid: list[str] = []
    seen: set[str] = set()
    for sq in sub_queries:
        cleaned = sq.strip()
        normalized = cleaned.lower()
        if len(cleaned) >= 5 and normalized not in seen:
            seen.add(normalized)
            valid.append(cleaned)
    return valid or sub_queries


def decompose_query(question: str) -> list[str]:
    """Decompose compound or multi-topic questions into atomic statutory sub-queries.

    Returns a list of 1 to 3 targeted sub-queries.
    """
    clean_q = question.strip()
    if not clean_q:
        return []

    # 1. Explicit multi-clause questions (e.g. "Can I claim ITC? And also what is the deadline?")
    clauses = [c.strip() for c in _SPLIT_PATTERNS.split(clean_q) if len(c.strip()) > 8]
    if len(clauses) >= 2:
        return validate_subqueries(clauses[:3])

    # 2. Check for compound legal topics in a single sentence
    matched_topics: list[str] = []
    for pattern, topic_desc in _COMPOUND_TRIGGERS:
        if pattern.search(clean_q):
            matched_topics.append(topic_desc)

    if len(matched_topics) >= 2:
        sub_queries = [clean_q]
        for topic in matched_topics[:2]:
            sub_queries.append(f"{clean_q} focusing on {topic}")
        return validate_subqueries(sub_queries)

    # Single-hop query
    return [clean_q]


def analyze_evidence_coverage(
    sub_queries: list[str],
    retrieved_chunks: list[RetrievedChunk],
) -> dict[str, bool]:
    """Verify whether each planned sub-query has matching legal passages in context."""
    if not sub_queries:
        return {}
    if not retrieved_chunks:
        return {sq: False for sq in sub_queries}

    all_text = " ".join(f"{c.title} {c.section or ''} {c.text}".lower() for c in retrieved_chunks)
    coverage: dict[str, bool] = {}

    for sq in sub_queries:
        # Extract keywords of length > 3
        keywords = [w.lower() for w in re.findall(r"\b[a-zA-Z0-9_\-\(\)]{4,}\b", sq)]
        if not keywords:
            coverage[sq] = True
            continue
        # Sub-query is covered if at least 40% of its key terms appear in retrieved context
        matches = sum(1 for kw in keywords if kw in all_text)
        coverage[sq] = (matches / len(keywords)) >= 0.40

    return coverage


def missing_evidence_summary(coverage: dict[str, bool]) -> list[str]:
    """Return sub-queries that lacked sufficient statutory grounding."""
    return [sq for sq, is_covered in coverage.items() if not is_covered]


def create_query_plan(question: str, retrieved_chunks: list[RetrievedChunk]) -> QueryPlan:
    """Build a complete QueryPlan with classification, subqueries, and coverage analysis."""
    intent = classify_query(question)
    sub_queries = decompose_query(question)
    coverage = analyze_evidence_coverage(sub_queries, retrieved_chunks)
    missing = missing_evidence_summary(coverage)
    return QueryPlan(
        intent=intent,
        sub_queries=sub_queries,
        coverage=coverage,
        missing_evidence=missing,
    )


def fuse_multihop_candidates(
    candidate_lists: Sequence[list[RetrievedChunk]],
    k: int,
    rrf_k: int = 60,
) -> list[RetrievedChunk]:
    """Merge retrieved chunks from multiple sub-queries using Reciprocal Rank Fusion."""
    if not candidate_lists:
        return []
    if len(candidate_lists) == 1:
        return candidate_lists[0][:k]

    scores: dict[str, float] = {}
    chunk_map: dict[str, RetrievedChunk] = {}

    for candidates in candidate_lists:
        for rank, chunk in enumerate(candidates, start=1):
            ref = chunk.ref
            scores[ref] = scores.get(ref, 0.0) + 1.0 / (rrf_k + rank)
            if ref not in chunk_map:
                chunk_map[ref] = chunk

    # Sort descending by fused RRF score
    ordered_refs = sorted(scores.keys(), key=lambda r: scores[r], reverse=True)
    return [chunk_map[ref] for ref in ordered_refs[:k]]
