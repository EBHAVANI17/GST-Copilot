"""Unit tests for empirical retrieval ablation runner using stubbed retrievals."""

from __future__ import annotations

from eval.runners.run_retrieval_ablations import (
    compute_auroc,
    compute_pairwise_delta,
    evaluate_rankings,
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
