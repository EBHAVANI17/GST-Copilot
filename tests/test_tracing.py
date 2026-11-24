"""Unit tests for OpenTelemetry distributed tracing and RAG stage instrumentation."""

from __future__ import annotations

import pytest
from opentelemetry import trace

from gst_copilot.observe.tracing import get_tracer, record_rag_metrics, trace_stage


def test_get_tracer() -> None:
    tracer = get_tracer()
    assert tracer is not None
    assert isinstance(tracer, trace.Tracer)


def test_trace_stage_success() -> None:
    with trace_stage("test.stage", {"test.attr": "value"}) as span:
        assert span is not None


def test_trace_stage_exception() -> None:
    with pytest.raises(ValueError, match="simulated failure"):
        with trace_stage("test.failure"):
            raise ValueError("simulated failure")


def test_record_rag_metrics() -> None:
    tracer = get_tracer()
    with tracer.start_as_current_span("parent.rag") as span:
        record_rag_metrics(
            span=span,
            mode="generated",
            refused=False,
            prompt_tokens=150,
            completion_tokens=42,
            timings_ms={"embed": 12.5, "retrieve": 24.1, "generate": 110.0},
            tenant_id="tenant-alpha",
        )
