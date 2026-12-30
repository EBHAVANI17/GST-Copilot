"""DeepEval over the eval dataset (ADR 0058): test cases, metrics and the judge model.

DeepEval is pytest-style: each golden question becomes a test that passes only if
every metric clears its threshold. Run it with:

    pip install -e ".[evals]"
    python -m gst_copilot.evals evals/golden.jsonl         # writes reports/eval-*.dataset.jsonl
    GSTC_EVAL_DATASET=reports/eval-<time>.dataset.jsonl pytest -m llm_eval tests/llm_evals

Metrics:
- FaithfulnessMetric: claims in the answer that the retrieved passages contradict.
- AnswerRelevancyMetric: share of the answer's statements that address the question.
- ContextualPrecisionMetric: are the useful passages ranked first? (needs a reference)
- HallucinationMetric: share of the passages the answer agrees with (does not
  contradict). In DeepEval 4 higher is better, like the others; older versions scored
  it the other way round, which is why pyproject.toml pins deepeval 4.
- Unanswerable questions (outside GST, not in the law) must be refused: no LLM needed.

The judge is the same OpenAI-compatible server as evals/judge.py (JUDGE_BASE_URL,
JUDGE_MODEL), so a local Ollama model works and nothing is sent to DeepEval's cloud.
"""

import asyncio
import os
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from gst_copilot.config import get_settings
from gst_copilot.evals.dataset import EvalRecord
from gst_copilot.rag.llm import LLMClient, OpenAICompatibleClient

# DeepEval reports usage to its vendor unless told not to; keep eval data local.
os.environ.setdefault("DEEPEVAL_TELEMETRY_OPT_OUT", "YES")

THRESHOLDS = {
    "faithfulness": 0.7,
    "answer_relevancy": 0.7,
    "contextual_precision": 0.5,
    "hallucination": 0.5,
}


def judge_client() -> LLMClient:
    s = get_settings()
    base = s.judge_base_url or s.llm_base_url
    if not base or not s.judge_model:
        raise RuntimeError("Set JUDGE_BASE_URL (or LLM_BASE_URL) and JUDGE_MODEL.")
    # DeepEval asks for longer JSON (lists of claims and verdicts) than our judge does.
    return OpenAICompatibleClient(
        base,
        s.judge_model,
        s.judge_api_key or s.llm_api_key,
        s.judge_timeout_seconds,
        max_tokens=1500,
    )


def make_judge(client: LLMClient | None = None, name: str | None = None) -> Any:
    """A DeepEval model that asks our judge. DeepEval sends a prompt asking for JSON and
    parses the reply itself, so plain text is all it needs back."""
    from deepeval.models import DeepEvalBaseLLM

    llm = client or judge_client()
    label = name or get_settings().judge_model
    pool = ThreadPoolExecutor(max_workers=1)

    base: Any = DeepEvalBaseLLM  # Any: the same for mypy with or without deepeval

    class AppJudge(base):  # type: ignore[misc]
        def __init__(self) -> None:
            self.model = llm  # DeepEval reads .model; it is not called directly

        def load_model(self) -> Any:
            return llm

        async def a_generate(self, prompt: str, *args: Any, **kwargs: Any) -> str:
            completion = await llm.complete([{"role": "user", "content": prompt}])
            return completion.text

        def generate(self, prompt: str, *args: Any, **kwargs: Any) -> str:
            # DeepEval may call this from inside a running event loop: use a thread.
            return pool.submit(asyncio.run, self.a_generate(prompt)).result()

        def get_model_name(self) -> str:
            return f"gst-copilot judge ({label})"

    return AppJudge()


def test_case(rec: EvalRecord) -> Any:
    from deepeval.test_case import LLMTestCase

    return LLMTestCase(
        name=rec.id,
        input=rec.user_input,
        actual_output=rec.response,
        expected_output=rec.reference or None,
        retrieval_context=rec.retrieved_contexts or None,
        # HallucinationMetric compares the answer with `context`: what it was given.
        context=rec.retrieved_contexts or None,
        additional_metadata={"type": rec.type},
    )


def metrics_for(rec: EvalRecord, judge: Any) -> list[Any]:
    """The metrics that make sense for this record (none for refusals)."""
    from deepeval.metrics import (
        AnswerRelevancyMetric,
        ContextualPrecisionMetric,
        FaithfulnessMetric,
        HallucinationMetric,
    )

    if not rec.scorable:
        return []
    out: list[Any] = [AnswerRelevancyMetric(threshold=THRESHOLDS["answer_relevancy"], model=judge)]
    if rec.retrieved_contexts:
        out += [
            FaithfulnessMetric(threshold=THRESHOLDS["faithfulness"], model=judge),
            HallucinationMetric(threshold=THRESHOLDS["hallucination"], model=judge),
        ]
        if rec.reference:
            out.append(
                ContextualPrecisionMetric(threshold=THRESHOLDS["contextual_precision"], model=judge)
            )
    return out
