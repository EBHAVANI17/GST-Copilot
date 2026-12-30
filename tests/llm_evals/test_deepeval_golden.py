"""DeepEval tests over an eval run's answers (ADR 0058). Not part of the normal suite:

    GSTC_EVAL_DATASET=reports/eval-<time>.dataset.jsonl pytest -m llm_eval tests/llm_evals

Each golden question is one test. Answerable ones must clear every DeepEval metric
(see gst_copilot.evals.deepeval_suite.THRESHOLDS); unanswerable ones must be refused.
"""

import os
from pathlib import Path

import pytest

from gst_copilot.evals.dataset import EvalRecord, load_dataset

pytestmark = pytest.mark.llm_eval

_PATH = os.environ.get("GSTC_EVAL_DATASET", "")
RECORDS: list[EvalRecord] = load_dataset(Path(_PATH)) if _PATH else []


@pytest.fixture(scope="module")
def judge() -> object:
    pytest.importorskip("deepeval")
    from gst_copilot.evals.deepeval_suite import make_judge

    return make_judge()


@pytest.mark.skipif(not RECORDS, reason="set GSTC_EVAL_DATASET to an eval dataset file")
@pytest.mark.parametrize("rec", RECORDS, ids=[r.id for r in RECORDS])
def test_golden_answer(rec: EvalRecord, judge: object) -> None:
    if not rec.answerable:
        assert rec.refused, f"{rec.id} is outside GST or the corpus and should be refused"
        return
    assert rec.response and not rec.refused, f"{rec.id} was not answered"
    from deepeval import assert_test

    from gst_copilot.evals.deepeval_suite import metrics_for, test_case

    assert_test(test_case(rec), metrics_for(rec, judge))
