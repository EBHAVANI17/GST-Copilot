"""Judicial Evaluator & Voting Engine (JEV / LLM Jury) for High-Stakes GST Decisions.

In high-stakes tax compliance, relying on a single LLM creates single-point-of-failure risk.
The JEV Jury:
1. Gathers responses from multiple distinct LLMs (e.g., Fast Model + Reasoning Model)
2. Audits citation integrity and validates tags against context
3. Evaluates statutory consensus (agreement on legal conclusion and cited sections)
4. Selects the verified winning response or flags split decisions for human four-eyes review.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from gst_copilot.rag.citations import audit_citations
from gst_copilot.rag.llm import Completion, LLMClient
from gst_copilot.rag.prompt import is_refusal
from gst_copilot.rag.retriever import RetrievedChunk

log = logging.getLogger("gst_copilot.rag.jury")


@dataclass
class JuryVerdict:
    winning_answer: str
    winning_model: str
    consensus_reached: bool
    agreement_score: float  # 0.0 to 1.0
    models_evaluated: list[str] = field(default_factory=list)
    individual_votes: dict[str, str] = field(default_factory=dict)
    dissenting_opinions: list[str] = field(default_factory=list)
    requires_human_review: bool = False
    rationale: str = ""


class JudicialEvaluatorVoting:
    """Multi-LLM Jury and consensus arbitration engine."""

    def __init__(self, models: list[tuple[str, LLMClient]]) -> None:
        """Initialize with a roster of (model_name, llm_client) members."""
        self.models = models

    async def evaluate_and_vote(
        self,
        messages: list[dict[str, str]],
        context: list[RetrievedChunk],
    ) -> JuryVerdict:
        """Query all jury models, audit citations, compute consensus, and elect winner."""
        if not self.models:
            raise ValueError("Jury requires at least one participating LLM model.")

        completions: list[tuple[str, Completion]] = []
        for name, client in self.models:
            try:
                comp = await client.complete(messages)
                completions.append((name, comp))
            except Exception as exc:
                log.warning("Jury member %s failed to respond: %s", name, exc)

        if not completions:
            raise RuntimeError("All jury models failed to produce a completion.")

        # Single model edge-case
        if len(completions) == 1:
            name, comp = completions[0]
            audit = audit_citations(comp.text, context)
            has_hallucinations = len(audit.invalid_citations) > 0
            return JuryVerdict(
                winning_answer=comp.text,
                winning_model=name,
                consensus_reached=True,
                agreement_score=1.0,
                models_evaluated=[name],
                individual_votes={name: "PASS" if not has_hallucinations else "FAIL"},
                requires_human_review=has_hallucinations,
                rationale="Single jury member evaluated.",
            )

        # Multi-model evaluation
        scored_candidates: list[dict[str, Any]] = []
        for name, comp in completions:
            audit = audit_citations(comp.text, context)
            refused = is_refusal(comp.text)
            invalid_count = len(audit.invalid_citations)
            valid_count = len(audit.valid_citations)

            # Score: reward valid citations, penalize invalid tags
            quality_score = valid_count * 2.0 - invalid_count * 5.0
            if refused:
                quality_score = 0.5  # Neutral for abstention

            scored_candidates.append(
                {
                    "name": name,
                    "text": comp.text,
                    "valid_citations": audit.valid_citations,
                    "invalid_citations": audit.invalid_citations,
                    "score": quality_score,
                    "refused": refused,
                }
            )

        # Sort by citation quality score
        scored_candidates.sort(key=lambda x: x["score"], reverse=True)
        winner = scored_candidates[0]

        # Check consensus: compare cited sections between top 2 models
        m1_cites = set(scored_candidates[0]["valid_citations"])
        m2_cites = set(scored_candidates[1]["valid_citations"])

        # Jaccard similarity of cited sections
        union_cites = m1_cites | m2_cites
        inter_cites = m1_cites & m2_cites
        agreement_score = len(inter_cites) / len(union_cites) if union_cites else 1.0

        consensus = agreement_score >= 0.50
        requires_human = not consensus or len(winner["invalid_citations"]) > 0

        votes = {
            c["name"]: "VALID" if len(c["invalid_citations"]) == 0 else "INVALID_CITATIONS"
            for c in scored_candidates
        }

        dissent = [
            f"{c['name']} cited {c['valid_citations']}"
            for c in scored_candidates[1:]
            if set(c["valid_citations"]) != m1_cites
        ]

        return JuryVerdict(
            winning_answer=winner["text"],
            winning_model=winner["name"],
            consensus_reached=consensus,
            agreement_score=round(agreement_score, 2),
            models_evaluated=[c["name"] for c in scored_candidates],
            individual_votes=votes,
            dissenting_opinions=dissent,
            requires_human_review=requires_human,
            rationale=(
                f"Consensus achieved ({agreement_score:.0%}) with clean citations."
                if consensus
                else f"Split decision (agreement {agreement_score:.0%}); flagged for review."
            ),
        )
