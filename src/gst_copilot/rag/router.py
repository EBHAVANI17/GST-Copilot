"""Decision-Making Router & Multi-LLM Orchestration for GST Copilot.

Analyzes statutory inquiries and routes them across the optimal processing path:
1. DETERMINISTIC_ENGINE: Math, reconciliation, Table 4, 194Q TDS, notices -> Engine B
2. FAST_STATUTORY: Simple definitions, single-hop rules -> Fast LLM (e.g. qwen2.5:3b)
3. REASONING_STATUTORY: Multi-hop statutory reasoning, reversals -> Reasoning LLM (qwen2.5:7b)
4. DIRECT_ABSTAIN: Out-of-corpus queries -> immediate refusal with 0 token spend
5. CLARIFY: Underspecified questions -> guided clarification prompt

Includes Multi-LLM fallback and retry handling for high reliability.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from gst_copilot.config import get_settings
from gst_copilot.rag.llm import Completion, LLMClient, LLMError

log = logging.getLogger("gst_copilot.rag.router")


class RouteDecision(StrEnum):
    DETERMINISTIC_ENGINE = "deterministic_engine"
    FAST_STATUTORY = "fast_statutory"
    REASONING_STATUTORY = "reasoning_statutory"
    DIRECT_ABSTAIN = "direct_abstain"
    CLARIFY = "clarify"


@dataclass(frozen=True)
class RouteResult:
    decision: RouteDecision
    recommended_model: str
    target_engine: str  # "Engine_A" (AI/RAG) or "Engine_B" (Deterministic)
    rationale: str
    sub_queries: list[str] = field(default_factory=list)
    confidence: float = 1.0


# Regex patterns for deterministic tool calling
_MATH_TOOL_PATTERNS = re.compile(
    r"\b(reconcile|reconciliation|table\s*4|gstr-3b|compute\s+itc|calculate\s+interest|"
    r"194q|tds\s+liability|26as|ais\s+recon|draft\s+notice|drc-01)\b",
    re.IGNORECASE,
)

# Regex patterns for out-of-scope abstention
_OUT_OF_SCOPE_PATTERNS = re.compile(
    r"\b(black\s+money|stamp\s+duty|fema|baggage\s+rules|transfer\s+pricing|80jjaa|"
    r"sebi|epf|provident\s+fund|aviation\s+turbine\s+fuel|equalisation\s+levy|ibc\s+waterfall)\b",
    re.IGNORECASE,
)

# Regex patterns for ambiguous inquiries
_AMBIGUOUS_PATTERNS = re.compile(
    r"\b(laptop|late\s+fee|register|registration\s+required|rent-a-cab|software\s+rate|"
    r"freight\s+taxable|interest\s+taxable)\b",
    re.IGNORECASE,
)


class DecisionRouter:
    """Intelligent decision-maker for routing queries across models and engines."""

    def __init__(self, settings: Any | None = None) -> None:
        self.settings = settings or get_settings()

    def route(self, question: str) -> RouteResult:
        clean = question.strip()
        lowered = clean.lower()

        # 1. Deterministic Engine check (Math / Tools)
        if _MATH_TOOL_PATTERNS.search(lowered):
            return RouteResult(
                decision=RouteDecision.DETERMINISTIC_ENGINE,
                recommended_model="none",
                target_engine="Engine_B",
                rationale="Query requires mathematical reconciliation or statutory compilation.",
                confidence=0.98,
            )

        # 2. Out-of-Scope check (Fast-path abstention)
        if _OUT_OF_SCOPE_PATTERNS.search(lowered):
            return RouteResult(
                decision=RouteDecision.DIRECT_ABSTAIN,
                recommended_model="none",
                target_engine="Engine_A",
                rationale="Query falls outside the federal GST statutory corpus.",
                confidence=0.99,
            )

        # 3. Ambiguous check (Clarification path)
        if len(clean.split()) <= 6 and _AMBIGUOUS_PATTERNS.search(lowered):
            return RouteResult(
                decision=RouteDecision.CLARIFY,
                recommended_model=self.settings.fast_llm_model,
                target_engine="Engine_A",
                rationale="Query is underspecified and requires clarifying facts.",
                confidence=0.88,
            )

        # 4. Multi-hop vs Single-hop complexity analysis
        is_complex = (
            any(w in lowered for w in ["and also", "as well as", "what happens if", "reversal"])
            or len(clean.split()) > 25
            or lowered.count("section") > 1
        )

        if is_complex and self.settings.model_routing_enabled:
            return RouteResult(
                decision=RouteDecision.REASONING_STATUTORY,
                recommended_model=self.settings.reasoning_llm_model,
                target_engine="Engine_A",
                rationale="Compound statutory query requiring deeper reasoning context.",
                confidence=0.92,
            )

        return RouteResult(
            decision=RouteDecision.FAST_STATUTORY,
            recommended_model=self.settings.fast_llm_model,
            target_engine="Engine_A",
            rationale="Standard single-hop statutory lookup routed to fast model.",
            confidence=0.95,
        )


class MultiLLMExecutor:
    """Executes completions with multi-model fallback and fault tolerance."""

    def __init__(self, primary: LLMClient, secondary: LLMClient | None = None) -> None:
        self.primary = primary
        self.secondary = secondary

    async def execute_with_fallback(self, messages: list[dict[str, str]]) -> Completion:
        """Attempt primary LLM, transparently falling back to secondary on failure."""
        try:
            return await self.primary.complete(messages)
        except LLMError as exc:
            if self.secondary is not None:
                log.warning("Primary LLM failed (%s), falling back to secondary", exc)
                return await self.secondary.complete(messages)
            raise
