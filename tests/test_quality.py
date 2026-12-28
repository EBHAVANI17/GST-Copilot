# ruff: noqa: F811  (pytest fixtures imported from other test modules)
"""ADR 0063: answer-quality metrics and the quality report on real answers."""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from test_streaming import PIECES, client, fake_stream, no_db, stream_events  # noqa: F401

from gst_copilot import metrics
from gst_copilot.config import get_settings
from gst_copilot.db.models import AskLog
from gst_copilot.evals import online
from gst_copilot.rag.llm import OpenAICompatibleClient, get_llm


def _value(text: str, line_start: str) -> float:
    for line in text.splitlines():
        if line.startswith(line_start + " "):
            return float(line.rsplit(" ", 1)[1])
    raise AssertionError(f"{line_start} not in metrics")


async def test_answers_and_failures_are_counted(client: AsyncClient) -> None:
    metrics.reset()
    llm = OpenAICompatibleClient("http://llm/v1", "m", transport=fake_stream(PIECES))
    client.app.dependency_overrides[get_llm] = lambda: llm  # type: ignore[attr-defined]
    await stream_events(client, "When must I register?")
    down = OpenAICompatibleClient("http://llm/v1", "m", transport=fake_stream([], status=503))
    client.app.dependency_overrides[get_llm] = lambda: down  # type: ignore[attr-defined]
    await stream_events(client, "When must I register?")
    metrics.observe_feedback(1)
    metrics.observe_feedback(-1)
    metrics.observe_feedback(-1)

    text = (await client.get("/metrics")).text
    assert _value(text, 'gst_answers_total{mode="generated",outcome="answered"}') == 1
    assert _value(text, 'gst_answers_total{mode="generated",outcome="error"}') == 1
    assert _value(text, 'gst_answer_stage_seconds_count{stage="first_token"}') == 1
    assert _value(text, 'gst_answer_stage_seconds_count{stage="retrieve"}') == 1
    assert _value(text, 'gst_answer_stage_seconds_bucket{stage="generate",le="+Inf"}') == 1
    assert _value(text, 'gst_feedback_total{vote="down"}') == 2
    assert _value(text, "gst_answer_invalid_citations_total") == 0
    assert "# TYPE gst_answer_stage_seconds histogram" in text
    metrics.reset()


def test_outcomes() -> None:
    assert metrics.answer_outcome(True, False, False) == "refused"
    assert metrics.answer_outcome(False, True, True) == "truncated"
    assert metrics.answer_outcome(False, True, False) == "partial"
    assert metrics.answer_outcome(False, False, False) == "answered"


def test_percentile() -> None:
    assert online.percentile([], 95) is None
    assert online.percentile([5.0], 50) == 5.0
    values = [float(v) for v in range(1, 101)]
    assert online.percentile(values, 50) == 50.0 and online.percentile(values, 95) == 95.0


def _row(i: int, **kw: Any) -> AskLog:
    base: dict[str, Any] = {
        "id": i,
        "created_at": datetime.now(UTC),
        "question": f"question {i}",
        "mode": "llm",
        "answer": "An answer [CGST-ACT-2017#16].",
        "refused": False,
        "partial": False,
        "truncated": False,
        "cited": ["CGST-ACT-2017#16"],
        "invalid_citations": [],
        "retrieved": [{"ref": "CGST-ACT-2017#16", "score": 0.81}],
        "timings_ms": {"first_token": 900.0 + i, "generate": 2000.0, "retrieve": 40.0},
        "prompt_version": "m2-v7",
        "prompt_tokens": 1000,
        "completion_tokens": 200,
        "feedback": None,
    }
    base.update(kw)
    return AskLog(**base)


class FakeSession:
    def __init__(self, rows: list[AskLog]) -> None:
        self.rows = rows

    async def execute(self, stmt: Any) -> Any:
        rows = self.rows

        class Result:
            def scalars(self) -> list[AskLog]:
                return rows

        return Result()


def _traffic() -> list[AskLog]:
    rows = [_row(i) for i in range(1, 31)]  # 30 good answers
    rows += [
        _row(31 + i, refused=True, answer="I could not find this.", cited=[]) for i in range(6)
    ]
    rows += [_row(40 + i, invalid_citations=["CGST-ACT-2017#99"]) for i in (0, 3)]
    rows += [_row(41, retrieved=[{"ref": "X#1", "score": 0.2}])]  # weak evidence
    rows += [_row(42, cited=[])]  # answered, no citation
    rows += [_row(50 + i, feedback=1) for i in range(8)]
    rows += [_row(60 + i, feedback=-1, prompt_version="m2-v6") for i in range(4)]
    return rows


async def test_quality_report_rates_latency_and_versions() -> None:
    report, cands = await online.build(FakeSession(_traffic()), datetime.now(UTC) - timedelta(1))  # type: ignore[arg-type]
    o = report.overall
    assert o["answers"] == 52
    assert o["refusal_rate"] == round(6 / 52, 4)
    answered = 46
    assert o["uncited_rate"] == round(1 / answered, 4)
    assert o["invalid_citation_rate"] == round(2 / 52, 4)
    assert o["weak_evidence_rate"] == round(1 / answered, 4)
    assert o["votes"] == 12 and o["not_helpful_rate"] == round(4 / 12, 4)
    assert o["latency_ms"]["generate"] == {"p50": 2000.0, "p95": 2000.0}
    assert o["avg_prompt_tokens"] == 1000
    assert set(report.by_prompt_version) == {"m2-v6", "m2-v7"}
    assert report.by_prompt_version["m2-v6"]["not_helpful_rate"] == 1.0
    # Over the limits: invalid citations (2% max) and not-helpful votes (25% max).
    assert {b["metric"] for b in report.breaches} == {"invalid_citation_rate", "not_helpful_rate"}
    assert not report.ok
    # Candidates: 6 refused, 2 invented citations, 4 voted not helpful.
    assert len(cands) == report.candidates == 12
    by_id = {c["id"]: c for c in cands}
    assert by_id["prod-40"]["reasons"] == ["cited a passage it was not given"]
    assert by_id["prod-60"]["reasons"] == ["voted not helpful"]
    assert by_id["prod-60"]["type"] == "needs_review"
    md = online.markdown(report)
    assert "**52 answers.** Limits breached:" in md and "| m2-v6 | 4 |" in md
    assert "12 golden-set candidates" in md


async def test_no_verdict_on_too_little_traffic(monkeypatch: pytest.MonkeyPatch) -> None:
    rows = [_row(i, refused=True, cited=[]) for i in range(5)]
    report, _ = await online.build(FakeSession(rows), datetime.now(UTC) - timedelta(1))  # type: ignore[arg-type]
    assert report.overall["refusal_rate"] == 1.0 and report.ok
    monkeypatch.setattr(get_settings(), "quality_min_answers", 5)
    report, _ = await online.build(FakeSession(rows), datetime.now(UTC) - timedelta(1))  # type: ignore[arg-type]
    assert [b["metric"] for b in report.breaches] == ["refusal_rate"]


async def test_slow_first_token_is_a_breach(monkeypatch: pytest.MonkeyPatch) -> None:
    rows = [_row(i, timings_ms={"first_token": 12000.0}) for i in range(25)]
    report, _ = await online.build(FakeSession(rows), datetime.now(UTC) - timedelta(1))  # type: ignore[arg-type]
    assert report.breaches == [{"metric": "p95_first_token_ms", "value": 12000.0, "limit": 8000}]
