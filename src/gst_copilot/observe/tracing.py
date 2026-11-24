"""OpenTelemetry Distributed Tracing & Stage Instrumentation for GST Copilot RAG.

Conforms to OpenTelemetry GenAI semantic conventions:
- Traces end-to-end question answering lifecycles across all statutory stages:
  - `rag.decompose`: intent classification and subquery generation
  - `rag.embed`: vector encoding with BAAI/bge-small-en-v1.5
  - `rag.retrieve`: hybrid vector/keyword search with RRF
  - `rag.rerank`: cross-encoder candidate re-scoring
  - `rag.expand`: small-to-big statutory section assembly
  - `rag.generate`: LLM inference latency and token accounting
  - `rag.audit_citations`: two-layer validity and completeness gates
- Records stage latencies (P50/P95), token counts, and tenant-level abstention rates.
"""

from __future__ import annotations

import contextlib
import logging
from collections.abc import Generator
from typing import Any

from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode

log = logging.getLogger("gst_copilot.observe.tracing")

_TRACER_NAME = "gst_copilot.rag"
_tracer = trace.get_tracer(_TRACER_NAME)


def get_tracer() -> trace.Tracer:
    """Return the global OpenTelemetry tracer for GST Copilot."""
    return _tracer


@contextlib.contextmanager
def trace_stage(
    stage_name: str,
    attributes: dict[str, Any] | None = None,
) -> Generator[trace.Span, None, None]:
    """Context manager for tracing an individual statutory RAG stage.

    Sets stage attributes, handles exceptions, and records OpenTelemetry span status.
    """
    tracer = get_tracer()
    with tracer.start_as_current_span(stage_name) as span:
        if attributes:
            for key, val in attributes.items():
                if val is not None:
                    span.set_attribute(key, val)
        try:
            yield span
            span.set_status(Status(StatusCode.OK))
        except Exception as exc:
            span.record_exception(exc)
            span.set_status(Status(StatusCode.ERROR, str(exc)))
            raise


def record_rag_metrics(
    span: trace.Span,
    mode: str,
    refused: bool,
    prompt_tokens: int | None,
    completion_tokens: int | None,
    timings_ms: dict[str, float],
    tenant_id: str | None = None,
) -> None:
    """Record GenAI semantic attributes onto the parent RAG span."""
    span.set_attribute("gen_ai.system", "gst_copilot")
    span.set_attribute("rag.mode", mode)
    span.set_attribute("rag.abstention.refused", refused)
    if tenant_id:
        span.set_attribute("tenant.id", tenant_id)
    if prompt_tokens is not None:
        span.set_attribute("gen_ai.usage.prompt_tokens", prompt_tokens)
    if completion_tokens is not None:
        span.set_attribute("gen_ai.usage.completion_tokens", completion_tokens)
    for stage, duration in timings_ms.items():
        span.set_attribute(f"rag.stage_ms.{stage}", duration)
