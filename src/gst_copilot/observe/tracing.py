"""Traces of every answer, for Langfuse or Arize Phoenix (ADR 0059).

One trace per question, built from what the pipeline already measures:

    gst.ask                       CHAIN     the whole answer; refused, partial, citations
      embed                       EMBEDDING embedding model
      retrieve                    RETRIEVER passages found, with ids and scores
      rerank                      RERANKER  (when on)
      expand                      CHAIN     section context added (when on)
      generate                    LLM       model, tokens in/out, time to first token,
                                            finish reason, truncated

The spans are written when the answer is finished (or fails), with the start and end
times the pipeline measured. Holding spans open across a streamed answer is fragile
in Python's async generators, so this way the streaming and normal paths give the same
trace. Child start times are laid end to end from the measured durations.

Attributes follow two conventions, so both tools show them natively:
- OpenTelemetry GenAI (gen_ai.*), read by Langfuse and most backends;
- OpenInference (openinference.span.kind, llm.token_count.*, retrieval.documents.*),
  read by Arize Phoenix (and by Langfuse too).

Off unless TRACING_ENDPOINT (or the Langfuse keys) is set and the "tracing" extra is
installed. Question and answer text are NOT sent unless TRACING_CAPTURE_CONTENT=true:
questions can name clients and amounts, and a hosted Langfuse is outside the firm.
Tracing must never break answering: every error here is logged and swallowed.
"""

import base64
import logging
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from gst_copilot.config import get_settings

log = logging.getLogger("gst_copilot.observe")

# Pipeline stages in the order they run, with their OpenInference span kind.
STAGES: tuple[tuple[str, str], ...] = (
    ("embed", "EMBEDDING"),
    ("retrieve", "RETRIEVER"),
    ("rerank", "RERANKER"),
    ("expand", "CHAIN"),
    ("generate", "LLM"),
)
MAX_DOCS = 10
MAX_TEXT = 4000

_tracer: Any = None  # an OpenTelemetry Tracer once set up; None = tracing off
_provider: Any = None


def endpoint_and_headers() -> tuple[str, dict[str, str]]:
    """Where to send spans. TRACING_ENDPOINT wins; otherwise Langfuse keys build the
    Langfuse OTLP endpoint and its Basic auth header. ("", {}) = tracing off."""
    s = get_settings()
    headers: dict[str, str] = {}
    for pair in s.tracing_headers.split(","):
        if "=" in pair:
            k, v = pair.split("=", 1)
            headers[k.strip()] = v.strip()
    if s.tracing_endpoint:
        return s.tracing_endpoint, headers
    if s.langfuse_public_key and s.langfuse_secret_key:
        token = base64.b64encode(
            f"{s.langfuse_public_key}:{s.langfuse_secret_key}".encode()
        ).decode()
        headers.setdefault("Authorization", f"Basic {token}")
        return f"{s.langfuse_host.rstrip('/')}/api/public/otel/v1/traces", headers
    return "", {}


def setup_tracing(exporter: Any = None) -> bool:
    """Turn tracing on if configured. Tests pass an in-memory exporter. Idempotent."""
    global _tracer, _provider
    if _tracer is not None:
        return True
    url, headers = endpoint_and_headers()
    if exporter is None and not url:
        return False
    try:
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor, SimpleSpanProcessor
    except ImportError:
        log.warning('Tracing is configured but OpenTelemetry is missing: pip install ".[tracing]"')
        return False
    from gst_copilot import __version__

    s = get_settings()
    provider = TracerProvider(
        resource=Resource.create(
            {
                "service.name": s.tracing_service_name,
                "service.version": __version__,
                "deployment.environment": s.app_env,
            }
        )
    )
    if exporter is None:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

        provider.add_span_processor(
            BatchSpanProcessor(OTLPSpanExporter(endpoint=url, headers=headers))
        )
    else:
        provider.add_span_processor(SimpleSpanProcessor(exporter))
    # Our own provider, not the global one: nothing else in the process is affected.
    _provider = provider
    _tracer = provider.get_tracer("gst_copilot", __version__)
    log.info("Tracing to %s", url or "a test exporter")
    return True


def shutdown_tracing() -> None:
    """Send what is buffered and stop (end of an eval run, app shutdown, tests)."""
    global _tracer, _provider
    if _provider is not None:
        try:
            _provider.shutdown()
        except Exception:  # noqa: BLE001
            log.exception("Tracing shutdown failed")
    _tracer = _provider = None


def enabled() -> bool:
    return _tracer is not None


def _clip(text: str | None) -> str:
    text = text or ""
    return text if len(text) <= MAX_TEXT else text[:MAX_TEXT] + "..."


def _drop_none(attrs: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in attrs.items() if v is not None}


def stage_attributes(stage: str, result: Any, capture: bool) -> dict[str, Any]:
    s = get_settings()
    if stage == "embed":
        return {"embedding.model_name": s.embedding_model, "gst.query_expansion": s.query_expansion}
    if stage in ("retrieve", "rerank"):
        attrs: dict[str, Any] = {"gst.retrieved": len(result.retrieved)}
        if stage == "rerank":
            attrs["reranker.model_name"] = s.reranker_model
        for i, c in enumerate(result.retrieved[:MAX_DOCS]):
            p = f"retrieval.documents.{i}.document"
            attrs[f"{p}.id"] = c.ref
            attrs[f"{p}.metadata"] = f'{{"doc_id": "{c.doc_id}", "section": "{c.section}"}}'
            score = c.rerank_score if c.rerank_score is not None else c.score
            attrs[f"{p}.score"] = float(score)
            if capture:
                attrs[f"{p}.content"] = _clip(c.text)
        return attrs
    if stage == "expand":
        return {"gst.context_passages": len(result.context)}
    if stage == "generate":
        pt, ct = result.prompt_tokens, result.completion_tokens
        attrs = {
            "gen_ai.operation.name": "chat",
            "gen_ai.system": "openai_compatible",
            "gen_ai.request.model": s.llm_model or None,
            "gen_ai.response.model": result.model,
            "gen_ai.request.max_tokens": s.llm_max_tokens,
            "gen_ai.request.temperature": 0.0,
            "gen_ai.usage.input_tokens": pt,
            "gen_ai.usage.output_tokens": ct,
            "llm.model_name": result.model,
            "llm.token_count.prompt": pt,
            "llm.token_count.completion": ct,
            "llm.token_count.total": (pt or 0) + (ct or 0) if pt or ct else None,
            "gst.prompt_version": result.prompt_version,
            "gst.first_token_ms": result.timings_ms.get("first_token"),
            "gst.truncated": result.truncated,
            "gst.streamed": result.streamed,
        }
        if result.truncated:
            attrs["gen_ai.response.finish_reasons"] = ("length",)
        if capture:
            attrs["output.value"] = _clip(result.answer)
        return attrs
    return {}


def record_ask(
    question: str, started_ns: int, result: Any = None, error: BaseException | None = None
) -> None:
    """Write the trace of one answer (result) or one failed attempt (error)."""
    if _tracer is None:
        return
    try:
        _write(question, started_ns, result, error)
    except Exception:  # noqa: BLE001 (tracing must never break answering)
        log.exception("Could not record a trace")


def _write(question: str, started_ns: int, result: Any, error: BaseException | None) -> None:
    from opentelemetry import trace
    from opentelemetry.trace import Status, StatusCode

    capture = get_settings().tracing_capture_content
    end_ns = time.time_ns()
    root_attrs: dict[str, Any] = {
        "openinference.span.kind": "CHAIN",
        "gst.question_chars": len(question),
        "langfuse.trace.name": "gst.ask",
    }
    if capture:
        root_attrs["input.value"] = _clip(question)
    if result is not None:
        root_attrs.update(
            {
                "gst.mode": result.mode,
                "gst.refused": result.refused,
                "gst.partial": result.partial,
                "gst.cited": len(result.cited),
                "gst.invalid_citations": len(result.invalid_citations),
                "gst.sub_queries": len(result.sub_queries),
                "gst.as_of": result.as_of.isoformat() if result.as_of else None,
                "gst.prompt_version": result.prompt_version,
            }
        )
        if capture and result.answer:
            root_attrs["output.value"] = _clip(result.answer)
    root = _tracer.start_span("gst.ask", start_time=started_ns, attributes=_drop_none(root_attrs))
    ctx = trace.set_span_in_context(root)
    cursor = started_ns
    timings = result.timings_ms if result is not None else {}
    for stage, kind in STAGES:
        ms = timings.get(stage)
        if ms is None:
            continue
        # At least 1 microsecond, so stages never share a start time and backends
        # list them in the order they ran.
        stop = min(cursor + max(int(ms * 1_000_000), 1_000), end_ns)
        span = _tracer.start_span(
            stage,
            context=ctx,
            start_time=cursor,
            attributes=_drop_none(
                {"openinference.span.kind": kind, **stage_attributes(stage, result, capture)}
            ),
        )
        span.end(end_time=stop)
        cursor = stop
    if error is not None:
        cancelled = isinstance(error, GeneratorExit)
        root.set_attribute("gst.error_type", type(error).__name__)
        if cancelled:
            root.set_attribute("gst.cancelled", True)  # the user left mid-answer
        else:
            root.record_exception(error)
            root.set_status(Status(StatusCode.ERROR, f"{type(error).__name__}: {error}"[:200]))
    else:
        root.set_status(Status(StatusCode.OK))
    root.end(end_time=end_ns)


@contextmanager
def traced_ask(question: str) -> Iterator[dict[str, Any]]:
    """For non-streaming callers: `with traced_ask(q) as t: ...; t["result"] = result`."""
    holder: dict[str, Any] = {"result": None}
    started = time.time_ns()
    try:
        yield holder
    except BaseException as exc:
        record_ask(question, started, holder["result"], exc)
        raise
    record_ask(question, started, holder["result"])
