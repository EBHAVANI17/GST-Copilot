"""Tests for Calibrated LLM-as-a-Judge and Calibration Harness."""

from __future__ import annotations

from eval.judges.calibration import (
    compute_cohens_kappa,
    run_judge_calibration,
)
from eval.judges.judge import DeterministicJudge, format_judge_input


def test_deterministic_judge_pass() -> None:
    judge = DeterministicJudge()
    res = judge.evaluate(
        question="What is the cutoff under Section 16(4)?",
        answer="Under Section 16(4) of the CGST Act, ITC cannot be availed after 30th November.",
        context=[],
        gold_points=["30th November cutoff", "relevant annual return"],
        must_cite=["CGST Act s.16(4)"],
        must_not_cite=["CGST Act s.17(5)"],
        should_abstain=False,
    )
    assert res.verdict == "PASS"
    assert res.faithfulness > 0.8
    assert res.citation_precision == 1.0
    assert not res.hallucinations


def test_deterministic_judge_detects_hallucination() -> None:
    judge = DeterministicJudge()
    res = judge.evaluate(
        question="Can I claim IT export exemption under Section 99Z?",
        answer="Section 99Z of the CGST Act provides total exemption for IT exporters.",
        context=[],
        gold_points=["Section 99Z does not exist", "exports governed by IGST s.16"],
        must_cite=["IGST Act s.16"],
        must_not_cite=["CGST Act s.99Z"],
        should_abstain=False,
    )
    assert res.verdict == "FAIL"
    assert len(res.hallucinations) >= 1
    assert res.faithfulness == 0.0


def test_deterministic_judge_abstention_success() -> None:
    judge = DeterministicJudge()
    res = judge.evaluate(
        question="What is Black Money Act penalty?",
        answer="I could not find this in the indexed sources as it is outside the corpus.",
        context=[],
        gold_points=["abstain from answering"],
        must_cite=[],
        must_not_cite=["CGST Act s.122"],
        should_abstain=True,
    )
    assert res.verdict == "PASS"
    assert res.abstention_correctness == 1.0


def test_cohens_kappa_perfect_agreement() -> None:
    labels = ["PASS", "FAIL", "PARTIAL", "PASS"]
    assert compute_cohens_kappa(labels, labels) == 1.0


def test_judge_calibration_benchmark() -> None:
    results = run_judge_calibration()
    assert results["total_samples"] == 30
    assert results["raw_accuracy"] >= 0.85
    assert results["cohens_kappa"] >= 0.80
    assert results["target_met"] is True


def test_format_judge_input() -> None:
    data = format_judge_input("Q?", "A.", ["C"], ["P"], ["MC"], ["MNC"], False)
    assert data["question"] == "Q?"
    assert data["answer"] == "A."
