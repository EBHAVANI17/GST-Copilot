"""Unit tests for Decision Router and Judicial Evaluator & Voting (JEV) Jury."""

from __future__ import annotations

import pytest

from gst_copilot.rag.jury import JudicialEvaluatorVoting
from gst_copilot.rag.llm import Completion, LLMClient, LLMError
from gst_copilot.rag.retriever import RetrievedChunk
from gst_copilot.rag.router import DecisionRouter, MultiLLMExecutor, RouteDecision


class FakeLLM(LLMClient):
    def __init__(self, text: str, model: str = "fake-model", should_fail: bool = False) -> None:
        self.text = text
        self.model = model
        self.should_fail = should_fail

    async def complete(self, messages: list[dict[str, str]]) -> Completion:
        if self.should_fail:
            raise LLMError("Simulated LLM outage")
        return Completion(text=self.text, model=self.model, prompt_tokens=10, completion_tokens=10)


def test_router_routes_math_to_engine_b() -> None:
    router = DecisionRouter()
    res = router.route("Please reconcile these invoices and compile Table 4 GSTR-3B.")
    assert res.decision == RouteDecision.DETERMINISTIC_ENGINE
    assert res.target_engine == "Engine_B"


def test_router_routes_out_of_scope_to_direct_abstain() -> None:
    router = DecisionRouter()
    res = router.route("What is the penalty under the Black Money Act for foreign assets?")
    assert res.decision == RouteDecision.DIRECT_ABSTAIN
    assert res.target_engine == "Engine_A"


def test_router_routes_ambiguous_to_clarify() -> None:
    router = DecisionRouter()
    res = router.route("Can I claim laptop ITC?")
    assert res.decision == RouteDecision.CLARIFY


def test_router_routes_complex_to_reasoning_llm() -> None:
    router = DecisionRouter()
    res = router.route(
        "What happens if payment to supplier is delayed beyond 180 days and also "
        "interest applies under Section 50 alongside GSTR-2B reflection under Section 16(2)(aa)?"
    )
    assert res.decision == RouteDecision.REASONING_STATUTORY
    assert res.recommended_model == "qwen2.5:7b"


def test_router_routes_simple_to_fast_llm() -> None:
    router = DecisionRouter()
    res = router.route("What is the cutoff date under Section 16(4)?")
    assert res.decision == RouteDecision.FAST_STATUTORY
    assert res.recommended_model == "qwen2.5:3b"


@pytest.mark.asyncio
async def test_multi_llm_executor_fallback() -> None:
    primary = FakeLLM("primary", should_fail=True)
    secondary = FakeLLM("secondary_success", model="fallback-model")
    executor = MultiLLMExecutor(primary=primary, secondary=secondary)

    result = await executor.execute_with_fallback([{"role": "user", "content": "hi"}])
    assert result.text == "secondary_success"
    assert result.model == "fallback-model"


@pytest.mark.asyncio
async def test_jev_jury_consensus_reached() -> None:
    chunks = [
        RetrievedChunk(
            doc_id="CGST-ACT-2017",
            title="CGST Act",
            source_url="http://example.com",
            chunk_index=12,
            text="Section 16(4) time-limit text",
            score=0.95,
            section="16(4)",
        )
    ]
    model_a = FakeLLM("ITC is time-barred after 30th November [CGST-ACT-2017#12].", model="model-a")
    model_b = FakeLLM("Cutoff is 30 November under [CGST-ACT-2017#12].", model="model-b")

    jury = JudicialEvaluatorVoting([("Model_A", model_a), ("Model_B", model_b)])
    verdict = await jury.evaluate_and_vote([{"role": "user", "content": "cutoff?"}], chunks)

    assert verdict.consensus_reached is True
    assert verdict.agreement_score == 1.0
    assert verdict.winning_model in ["Model_A", "Model_B"]
    assert not verdict.requires_human_review


@pytest.mark.asyncio
async def test_jev_jury_detects_split_decision() -> None:
    chunks = [
        RetrievedChunk(
            doc_id="CGST-ACT-2017",
            title="CGST Act",
            source_url="http://example.com",
            chunk_index=12,
            text="Section 16 text",
            score=0.95,
            section="16",
        ),
        RetrievedChunk(
            doc_id="CGST-ACT-2017",
            title="CGST Act",
            source_url="http://example.com",
            chunk_index=14,
            text="Section 17 text",
            score=0.92,
            section="17",
        ),
    ]
    # Model A cites chunk 12, Model B cites chunk 14 (split statutory citations)
    model_a = FakeLLM("Eligible under [CGST-ACT-2017#12].", model="model-a")
    model_b = FakeLLM("Ineligible under [CGST-ACT-2017#14].", model="model-b")

    jury = JudicialEvaluatorVoting([("Model_A", model_a), ("Model_B", model_b)])
    verdict = await jury.evaluate_and_vote([{"role": "user", "content": "rule?"}], chunks)

    assert verdict.consensus_reached is False
    assert verdict.requires_human_review is True
    assert verdict.agreement_score == 0.0
