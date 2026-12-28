"""ADR 0058: the dataset, ID-based metrics and the Ragas / DeepEval / Promptfoo adapters.

No model and no network: the LLM-judged parts get fakes. The DeepEval check runs only
where deepeval is installed (pip install -e ".[evals]")."""

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from gst_copilot.evals.dataset import (
    EvalRecord,
    load_dataset,
    records_from_report,
    summarise,
    write_dataset,
)
from gst_copilot.evals.golden import GoldenItem
from gst_copilot.evals.metrics import context_id_recall, context_precision, mean_of
from gst_copilot.evals.promptfoo import CITATION_JS, assertions, call_api, to_tests
from gst_copilot.evals.ragas_run import build_report, id_scores, score_records
from gst_copilot.rag.prompt import REFUSAL

ANSWERED = EvalRecord(
    id="q001",
    type="lookup",
    user_input="What does ITC need?",
    response="A tax invoice [CGST-ACT-2017#16].",
    retrieved_contexts=["s.16 ... tax invoice", "s.22 ... registration"],
    retrieved_context_ids=["CGST-ACT-2017:16", "CGST-ACT-2017:22"],
    reference="A tax invoice, the goods, tax paid, return filed.",
    reference_context_ids=["CGST-ACT-2017:16"],
)
REFUSED = EvalRecord(
    id="q009", type="unanswerable", user_input="Income tax slab?", response=REFUSAL, refused=True
)


def test_id_context_precision_rewards_ranking_the_right_section_first() -> None:
    ref = {"A:16", "A:17"}
    assert context_precision(["A:16", "A:17", "B:1"], ref) == 1.0
    # Relevant at ranks 2 and 3: (1/2 + 2/3) / 2
    assert context_precision(["B:1", "A:16", "A:17"], ref) == pytest.approx(7 / 12)
    assert context_precision(["B:1", "B:2"], ref) == 0.0
    assert context_precision(["A:16"], set()) is None  # nothing to find
    assert context_id_recall(["A:16", "B:1"], ref) == 0.5
    assert mean_of([1.0, None, 0.5]) == 0.75 and mean_of([None]) is None


def test_dataset_round_trip_from_an_eval_report(tmp_path: Path) -> None:
    report = {
        "rows": [
            {
                "id": "q001",
                "type": "lookup",
                "question": ANSWERED.user_input,
                "answer": ANSWERED.response,
                "contexts": ANSWERED.retrieved_contexts,
                "retrieved_ids": ANSWERED.retrieved_context_ids,
                "reference": ANSWERED.reference,
                "reference_ids": ANSWERED.reference_context_ids,
                "refused": False,
            },
            {
                "id": "q009",
                "type": "unanswerable",
                "question": "x",
                "answer": None,
                "refused": True,
            },
        ]
    }
    recs = records_from_report(report)
    assert recs[0] == ANSWERED
    assert recs[1].response == "" and not recs[1].scorable and not recs[1].answerable
    path = tmp_path / "run.dataset.jsonl"
    write_dataset(path, recs)
    first = json.loads(path.read_text().splitlines()[0])
    # Ragas' SingleTurnSample field names, so the file loads into Ragas as it is.
    assert {"user_input", "response", "retrieved_contexts", "reference"} <= set(first)
    assert load_dataset(path) == recs
    path.write_text('{"id": "q1", "type": "lookup"}\n')
    with pytest.raises(ValueError, match="missing response, user_input"):
        load_dataset(path)


class FakeScore:
    def __init__(self, value: float) -> None:
        self.value = value


class FakeMetric:
    def __init__(self, value: float | None = None, fail: bool = False) -> None:
        self.value, self.fail, self.calls = value, fail, []  # type: ignore[var-annotated]

    async def ascore(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        if self.fail:
            raise TimeoutError("judge took too long")
        return FakeScore(self.value) if self.value is not None else 0.25


def test_ragas_scoring_maps_fields_skips_refusals_and_keeps_going() -> None:
    faith, rel, prec = FakeMetric(0.8), FakeMetric(), FakeMetric(fail=True)
    rows = asyncio.run(
        score_records(
            [ANSWERED, REFUSED],
            {"faithfulness": faith, "answer_relevancy": rel, "context_precision": prec},
        )
    )
    # Each metric got exactly the arguments its Ragas ascore() takes.
    assert faith.calls == [
        {
            "user_input": ANSWERED.user_input,
            "response": ANSWERED.response,
            "retrieved_contexts": ANSWERED.retrieved_contexts,
        }
    ]
    assert rel.calls == [{"user_input": ANSWERED.user_input, "response": ANSWERED.response}]
    assert set(prec.calls[0]) == {"user_input", "reference", "retrieved_contexts"}
    first, second = rows
    assert first["scores"]["faithfulness"] == 0.8 and first["scores"]["answer_relevancy"] == 0.25
    assert first["scores"]["context_precision"] is None
    assert "TimeoutError" in first["errors"]["context_precision"]
    assert first["scores"]["id_context_precision"] == 1.0
    # The refusal is not sent to the judge at all.
    assert second["scores"] == id_scores(REFUSED) and second["errors"] == {}

    report = build_report(rows, ["faithfulness"], "qwen2.5:7b")
    assert report["summary"]["faithfulness"] == 0.8 and report["errors"] == 1
    assert set(report["by_type"]) == {"lookup", "unanswerable"}
    assert summarise([{"a": 1.0}, {"a": None}, {"a": 0.0}]) == {"a": 0.5}


def test_promptfoo_tests_from_the_golden_set() -> None:
    lookup = GoldenItem(
        id="q001",
        question="What does ITC need?",
        type="lookup",
        expected_keywords=["tax invoice"],
        reference_answer="A tax invoice.",
    )
    out = GoldenItem(id="q009", question="Income tax slab?", type="unanswerable")
    tests = to_tests([lookup, out])
    assert tests[0]["vars"] == {
        "question": lookup.question,
        "id": "q001",
        "type": "lookup",
        "reference": "A tax invoice.",
    }
    kinds = [a["type"] for a in tests[0]["assert"]]
    assert kinds == ["not-icontains", "javascript", "icontains-all"]
    assert assertions(out) == [{"type": "icontains", "value": REFUSAL, "metric": "correct_refusal"}]
    # The citation check accepts the tags our prompts produce.
    assert CITATION_JS.startswith("/\\[") and "#\\d+" in CITATION_JS
    assert (
        "Unknown prompt_version"
        in call_api("q", {"config": {"prompt_version": "v99"}}, {})["error"]
    )


def test_the_committed_promptfoo_tests_match_the_golden_set() -> None:
    from gst_copilot.evals.golden import load_golden

    root = Path(__file__).resolve().parents[1]
    text = (root / "evals/promptfoo/tests.yaml").read_text()
    committed = json.loads(text[text.index("[") :])
    assert committed == to_tests(load_golden(root / "evals/golden.jsonl")), (
        "Regenerate: python -m gst_copilot.evals.promptfoo evals/golden.jsonl"
    )


def test_deepeval_metrics_run_with_our_judge() -> None:
    pytest.importorskip("deepeval")
    from gst_copilot.evals.deepeval_suite import make_judge, metrics_for, test_case
    from gst_copilot.rag.llm import Completion

    class JsonJudge:
        """Answers every DeepEval prompt with one JSON object holding all the keys."""

        async def complete(self, messages: list[dict[str, str]]) -> Completion:
            blob = {
                "truths": ["ITC needs a tax invoice."],
                "claims": ["ITC needs a tax invoice."],
                "statements": ["ITC needs a tax invoice."],
                "verdicts": [{"verdict": "yes", "reason": "supported"}],
                "reason": "fine",
            }
            return Completion(
                text=json.dumps(blob),
                model="fake",
                finish_reason="stop",
                prompt_tokens=1,
                completion_tokens=1,
            )

    judge = make_judge(JsonJudge(), "fake")
    assert metrics_for(REFUSED, judge) == []
    rec = EvalRecord(**{**ANSWERED.__dict__, "retrieved_contexts": ["s.16 ... tax invoice"]})
    metrics = metrics_for(rec, judge)
    names = sorted(type(m).__name__ for m in metrics)
    assert names == [
        "AnswerRelevancyMetric",
        "ContextualPrecisionMetric",
        "FaithfulnessMetric",
        "HallucinationMetric",
    ]
    case = test_case(rec)
    assert case.input == rec.user_input and case.retrieval_context == rec.retrieved_contexts
    for m in metrics:
        m.measure(case)
        assert m.score == 1.0 and m.is_successful(), type(m).__name__
