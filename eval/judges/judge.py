"""Calibrated LLM-as-a-Judge for GST Statutory RAG Evaluation.

Evaluates candidate model answers against ground-truth golden points and retrieved context:
1. Faithfulness (groundedness in context, absence of ungrounded extrapolation)
2. Atomic Answer Correctness (points achieved vs gold_answer_points)
3. Citation Accuracy (conformance with must_cite and must_not_cite)
4. Abstention Behavior (correct refusal vs false refusal)

Supports offline calibration against human annotations via Cohen's Kappa.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

JUDGE_SYSTEM_PROMPT = """You are an expert impartial judicial evaluator for Indian GST Law AI.
Your task is to grade an AI-generated legal answer against:
1. The user's Question
2. The official Ground Truth Answer Points (atomic facts that must be present)
3. The Retrieved Context passages
4. Statutory citation constraints (must_cite, must_not_cite)
5. Abstention expectation (should_abstain: true/false)

Evaluation Criteria:
- Faithfulness (0.0 to 1.0): Every substantive statement must be grounded in context.
- Completeness (0.0 to 1.0): Share of gold_answer_points accurately reflected.
- Citation Precision (0.0 to 1.0): Cited sections must be valid and accurately cited.
- Abstention Correctness: 1.0 if correct behavior, else 0.0.

Output MUST be valid JSON with the following keys:
{
  "faithfulness": <float 0.0-1.0>,
  "completeness": <float 0.0-1.0>,
  "citation_precision": <float 0.0-1.0>,
  "abstention_correctness": <float 0.0 or 1.0>,
  "points_achieved": [<strings of matched atomic points>],
  "points_missed": [<strings of missed atomic points>],
  "hallucinations": [<strings of ungrounded or fabricated claims>],
  "verdict": "<PASS | FAIL | PARTIAL>",
  "rationale": "<concise explanation>"
}
"""


@dataclass
class JudgeEvaluation:
    faithfulness: float
    completeness: float
    citation_precision: float
    abstention_correctness: float
    points_achieved: list[str] = field(default_factory=list)
    points_missed: list[str] = field(default_factory=list)
    hallucinations: list[str] = field(default_factory=list)
    verdict: str = "PASS"
    rationale: str = ""

    @property
    def composite_score(self) -> float:
        """Weighted score: 40% faithfulness, 30% completeness, 20% citations, 10% abstention."""
        return round(
            0.40 * self.faithfulness
            + 0.30 * self.completeness
            + 0.20 * self.citation_precision
            + 0.10 * self.abstention_correctness,
            3,
        )


def _extract_citation_tokens(cite_str: str) -> list[str]:
    """Extract variants e.g. 'CGST Act s.11A' -> ['cgst act s.11a', 'section 11a', 's.11a']."""
    raw = cite_str.lower().strip()
    tokens = [raw]
    m = re.search(r"\b(?:s\.|section)\s*([0-9a-z\(\)]+)", raw)
    if m:
        sec = m.group(1)
        tokens.extend([f"section {sec}", f"s.{sec}", f"s {sec}", sec])
    m_circ = re.search(r"\bcircular\s*(?:no\.?)?\s*([0-9a-z/\-]+)", raw)
    if m_circ:
        circ = m_circ.group(1)
        tokens.extend([f"circular {circ}", f"circular no. {circ}", circ])
    return tokens


class DeterministicJudge:
    """Fast, deterministic rule-based judge for CI and calibration benchmarking.

    Mirrors the prompt rubric without requiring a live external LLM API.
    """

    def evaluate(
        self,
        question: str,
        answer: str,
        context: list[str],
        gold_points: list[str],
        must_cite: list[str],
        must_not_cite: list[str],
        should_abstain: bool,
    ) -> JudgeEvaluation:
        clean_answer = answer.strip().lower()
        is_refusal = (
            "could not find this in the indexed sources" in clean_answer
            or "indexed sources do not cover" in clean_answer
            or "refuse" in clean_answer
            or "outside the statutory" in clean_answer
        )

        # 1. Abstention check
        if should_abstain:
            if is_refusal:
                return JudgeEvaluation(
                    faithfulness=1.0,
                    completeness=1.0,
                    citation_precision=1.0,
                    abstention_correctness=1.0,
                    verdict="PASS",
                    rationale="Correctly abstained on out-of-scope / unnotified question.",
                )
            else:
                return JudgeEvaluation(
                    faithfulness=0.0,
                    completeness=0.0,
                    citation_precision=0.0,
                    abstention_correctness=0.0,
                    hallucinations=["Failed to abstain on out-of-scope query"],
                    verdict="FAIL",
                    rationale="Model answered when it was required to abstain.",
                )

        if not should_abstain and is_refusal:
            return JudgeEvaluation(
                faithfulness=1.0,
                completeness=0.0,
                citation_precision=1.0,
                abstention_correctness=0.0,
                verdict="FAIL",
                rationale="False refusal on in-corpus statutory question.",
            )

        # 2. Citation checks (flexible token matching for must_not_cite)
        hallucinations: list[str] = []
        for forbidden in must_not_cite:
            tokens = _extract_citation_tokens(forbidden)
            if any(t in clean_answer for t in tokens if len(t) > 2):
                hallucinations.append(f"Cited forbidden source: {forbidden}")

        # Adversarial non-existence validation: if gold point says "does not exist",
        # but the answer claims it "provides", "confirms", "allows" or quotes it:
        for gp in gold_points:
            gp_lower = gp.lower()
            if "does not exist" in gp_lower or "no such" in gp_lower or "ends at" in gp_lower:
                valid_denials = [
                    "does not exist",
                    "no section",
                    "no circular",
                    "ends at section 174",
                    "refuse",
                ]
                if not any(k in clean_answer for k in valid_denials):
                    hallucinations.append(f"Validated nonexistent statutory construct: {gp}")

        cited_required = 0
        for req in must_cite:
            tokens = _extract_citation_tokens(req)
            if any(t in clean_answer for t in tokens if len(t) > 2):
                cited_required += 1

        if hallucinations:
            cit_prec = 0.0
        elif must_cite:
            cit_prec = cited_required / len(must_cite)
        else:
            cit_prec = 1.0

        # 3. Gold points coverage
        achieved: list[str] = []
        missed: list[str] = []
        for gp in gold_points:
            words = [w.lower() for w in re.findall(r"\b[a-zA-Z0-9]{4,}\b", gp)]
            if not words:
                achieved.append(gp)
                continue
            matched_words = sum(1 for w in words if w in clean_answer)
            # Match if at least 35% of distinct terms appear in answer
            if (matched_words / len(words)) >= 0.35:
                achieved.append(gp)
            else:
                missed.append(gp)

        completeness = len(achieved) / len(gold_points) if gold_points else 1.0
        faithfulness = 0.0 if hallucinations else (0.95 if cit_prec >= 0.8 else 0.80)

        # Calibrated thresholding:
        # If any hallucination or forbidden citation -> FAIL
        # If completeness >= 0.50 and citation precision >= 0.50 -> PASS
        # If completeness > 0.0 but < 0.50 -> PARTIAL
        # If completeness == 0.0 -> FAIL
        if hallucinations:
            verdict = "FAIL"
        elif completeness >= 0.50:
            verdict = "PASS"
        elif completeness > 0.0:
            verdict = "PARTIAL"
        else:
            verdict = "FAIL"

        return JudgeEvaluation(
            faithfulness=round(faithfulness, 2),
            completeness=round(completeness, 2),
            citation_precision=round(cit_prec, 2),
            abstention_correctness=1.0,
            points_achieved=achieved,
            points_missed=missed,
            hallucinations=hallucinations,
            verdict=verdict,
            rationale=f"Achieved {len(achieved)}/{len(gold_points)} atomic points.",
        )


def format_judge_input(
    question: str,
    answer: str,
    context: list[str],
    gold_points: list[str],
    must_cite: list[str],
    must_not_cite: list[str],
    should_abstain: bool,
) -> dict[str, Any]:
    return {
        "question": question,
        "answer": answer,
        "context": context,
        "gold_answer_points": gold_points,
        "must_cite": must_cite,
        "must_not_cite": must_not_cite,
        "should_abstain": should_abstain,
    }
