"""Unit tests for empirical retrieval ablation runner using stubbed retrievals."""

from __future__ import annotations

import pytest
from eval.runners.run_retrieval_ablations import (
    compute_auroc,
    compute_pairwise_delta,
    evaluate_rankings,
    format_measured_ablation_markdown,
)

from gst_copilot.rag.retriever import RetrievedChunk


def _chunk(doc_id: str, section: str, text: str, idx: int = 1) -> RetrievedChunk:
    return RetrievedChunk(
        doc_id=doc_id,
        title="Test Doc",
        source_url="http://example.com",
        chunk_index=idx,
        text=text,
        score=0.9,
        section=section,
    )


def test_metrics_change_when_stub_retriever_output_changes() -> None:
    questions = [
        {
            "id": "q-1",
            "source": "human",
            "question": "What is the time limit under Section 16(4)?",
            "gold_sources": ["CGST Act s.16(4)"],
        },
        {
            "id": "q-2",
            "source": "generated",
            "question": "What is blocked under Section 17(5)(a)?",
            "gold_sources": ["CGST Act s.17(5)(a)"],
        },
    ]

    # Stub 1: Strong retriever returns exact gold chunks at rank 1
    strong_rankings = {
        "q-1": [_chunk("CGST-ACT-2017", "16", "(4) A registered person shall not be entitled...")],
        "q-2": [_chunk("CGST-ACT-2017", "17", "(5) Notwithstanding... (a) motor vehicles...")],
    }
    evals_strong, agg_strong = evaluate_rankings(questions, strong_rankings, mode="strict")
    assert agg_strong["hit_5"]["mean"] == 1.0
    assert agg_strong["mrr"]["mean"] == 1.0

    # Stub 2: Weak retriever returns wrong section for q-1 and pushes q-2 to rank 4
    irrelevant = _chunk("CGST-ACT-2017", "9", "Section 9 levy and collection")
    weak_rankings = {
        "q-1": [irrelevant, irrelevant],
        "q-2": [
            irrelevant,
            irrelevant,
            irrelevant,
            _chunk("CGST-ACT-2017", "17", "(5) Notwithstanding... (a) motor vehicles..."),
        ],
    }
    evals_weak, agg_weak = evaluate_rankings(questions, weak_rankings, mode="strict")
    assert agg_weak["hit_5"]["mean"] == 0.5
    assert agg_weak["mrr"]["mean"] == 0.125  # (0.0 + 0.25) / 2

    # Pairwise delta check
    delta = compute_pairwise_delta(evals_weak, evals_strong)
    assert delta["improved_count"] == 2
    assert delta["improved_ids"] == ["q-1", "q-2"]
    assert delta["regressed_count"] == 0


def test_section_vs_strict_matching() -> None:
    questions = [
        {
            "id": "q-1",
            "source": "human",
            "question": "Sub-clause check",
            "gold_sources": ["CGST Act s.17(5)(a)"],
        }
    ]
    # Chunk is in section 17, but contains subsection (1) rather than (5)(a)
    rankings = {
        "q-1": [_chunk("CGST-ACT-2017", "17", "(1) Where the goods or services are used partly...")]
    }
    _, sec_agg = evaluate_rankings(questions, rankings, mode="section")
    _, strict_agg = evaluate_rankings(questions, rankings, mode="strict")

    assert sec_agg["hit_5"]["mean"] == 1.0
    assert strict_agg["hit_5"]["mean"] == 0.0


def test_auroc_computation() -> None:
    # Perfect separation
    assert compute_auroc([2.0, 3.0], [-1.0, -2.0]) == 1.0
    # Complete overlap / reversed
    assert compute_auroc([-2.0, -3.0], [1.0, 2.0]) == 0.0


def test_measured_summary_missing_cohort_metadata_raises_error() -> None:
    """Verify format_measured_ablation_markdown fails loudly on missing cohort metadata."""
    # Missing cohort_size
    with pytest.raises(KeyError) as exc_info_cohort:
        format_measured_ablation_markdown({"match_mode": "section", "cohort_counts": {}}, 52)
    assert "cohort_size" in str(exc_info_cohort.value)

    # Missing match_mode
    with pytest.raises(KeyError) as exc_info_mode:
        format_measured_ablation_markdown({"cohort_size": 52, "cohort_counts": {}}, 52)
    assert "match_mode" in str(exc_info_mode.value)

    # Missing abstain in cohort_counts
    with pytest.raises(KeyError) as exc_info_abs:
        format_measured_ablation_markdown(
            {"cohort_size": 52, "match_mode": "section", "cohort_counts": {}}, 52
        )
    assert "abstain" in str(exc_info_abs.value)


def test_measured_summary_missing_key_raises_error() -> None:
    """Verify format_measured_ablation_markdown fails loudly on missing metric keys."""
    # Summary with missing 'metrics' structure
    broken_summary = {
        "git_sha": "abc1234",
        "label": "test_broken",
        "cohort_size": 52,
        "match_mode": "section",
        "cohort_counts": {"abstain": 17},
        "configs": {
            "A": {
                "label": "Config A",
                # missing 'metrics' key entirely
            }
        },
    }
    with pytest.raises(KeyError) as exc_info:
        format_measured_ablation_markdown(broken_summary, 52)
    assert "Missing required measured metric" in str(exc_info.value)

    # Summary with incomplete metrics (missing hit_10)
    incomplete_summary = {
        "git_sha": "abc1234",
        "label": "test_incomplete",
        "cohort_size": 52,
        "match_mode": "section",
        "cohort_counts": {"abstain": 17},
        "configs": {
            "A": {
                "label": "Config A",
                "metrics": {
                    "pre_expansion": {
                        "section": {
                            "retrieval_52": {
                                "hit_5": {"mean": 0.8, "ci95": [0.7, 0.9]},
                                "hit_5_count": 42,
                                # missing hit_10
                            }
                        }
                    }
                },
                "gold_in_ctx": {"retrieval_52_sec": {"count": 45}},
                "mh_all_gold_10": {"section": {"count": 10, "n": 12}},
            }
        },
    }
    with pytest.raises(KeyError) as exc_info_incomplete:
        format_measured_ablation_markdown(incomplete_summary, 52)
    assert "Missing required measured metric" in str(exc_info_incomplete.value)


def test_measured_summary_dynamic_cohort_and_match_mode() -> None:
    """Verify format_measured_ablation_markdown derives cohort and match mode dynamically."""
    valid_summary = {
        "git_sha": "abc1234",
        "label": "dynamic_test",
        "cohort_size": 40,
        "match_mode": "strict",
        "cohort_counts": {
            "retrieval_40": 40,
            "abstain": 12,
        },
        "configs": {
            "CFG_1": {
                "label": "Config 1",
                "metrics": {
                    "pre_expansion": {
                        "section": {
                            "retrieval_40": {
                                "hit_5": {"mean": 0.85, "ci95": [0.75, 0.95]},
                                "hit_5_count": 34,
                                "hit_10": {"mean": 0.925},
                                "hit_10_count": 37,
                            }
                        }
                    }
                },
                "gold_in_ctx": {"retrieval_52_sec": {"count": 36}},
                "mh_all_gold_10": {"section": {"count": 8, "n": 10}},
            }
        },
    }
    md = format_measured_ablation_markdown(valid_summary, 100)
    assert "Hit@5 (Cohort: 40, Mode: strict)" in md
    assert "**Evaluated Cohort:** 40 answerable questions (strict-level match mode)." in md
    assert "**Non-Cohort Questions (60 total):** Includes 12 unanswerable/abstain controls" in md
    assert "34/40 (85.0%)" in md
    assert "37/40 (92.5%)" in md
    assert "36/40" in md
