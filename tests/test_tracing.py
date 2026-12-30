"""ADR 0059: traces for Langfuse / Arize Phoenix, checked in memory (no backend)."""

import asyncio
import base64
from collections.abc import AsyncIterator, Iterator
from typing import Any

import pytest

pytest.importorskip("opentelemetry.sdk")
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter  # noqa: E402
from opentelemetry.trace import StatusCode  # noqa: E402

from gst_copilot.config import get_settings  # noqa: E402
from gst_copilot.observe import tracing  # noqa: E402
from gst_copilot.rag import service  # noqa: E402
from gst_copilot.rag.llm import Completion, LLMError  # noqa: E402
from gst_copilot.rag.retriever import RetrievedChunk  # noqa: E402

QUESTION = "Can Acme Traders claim ITC on the Rs 4,20,000 invoice?"
ANSWER = "Yes, if the goods were received [CGST-ACT-2017#3]."
CHUNKS = [
    RetrievedChunk(
        "CGST-ACT-2017",
        "CGST Act",
        "u",
        3,
        "Section 16. ... tax invoice",
        0.82,
        "16",
        rerank_score=4.1,
    ),
    RetrievedChunk(
        "CGST-ACT-2017",
        "CGST Act",
        "u",
        9,
        "Section 17. ... blocked credit",
        0.71,
        "17",
        rerank_score=1.2,
    ),
]


@pytest.fixture
def spans(monkeypatch: pytest.MonkeyPatch) -> Iterator[InMemorySpanExporter]:
    exporter = InMemorySpanExporter()
    tracing.shutdown_tracing()
    assert tracing.setup_tracing(exporter)

    async def fake_retrieve(*args: Any, **kwargs: Any) -> Any:
        await asyncio.sleep(0.125)  # as long as the stages below claim to take
        timings = {"embed": 12.0, "retrieve": 30.0, "rerank": 80.0}
        return "itc question", CHUNKS, CHUNKS, timings, []

    monkeypatch.setattr(service, "_retrieve", fake_retrieve)
    yield exporter
    tracing.shutdown_tracing()


class StreamingLLM:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail

    async def complete(self, messages: list[dict[str, str]]) -> Completion:
        return Completion(ANSWER, "qwen2.5:7b", 900, 40, "stop")

    async def stream(self, messages: list[dict[str, str]]) -> AsyncIterator[str | Completion]:
        yield "Yes, if the goods were received "
        if self.fail:
            raise LLMError("LLM stream failed: ReadTimeout")
        yield "[CGST-ACT-2017#3]."
        yield Completion(ANSWER, "qwen2.5:7b", 900, 40, "stop")


def by_name(exporter: InMemorySpanExporter) -> dict[str, Any]:
    return {s.name: s for s in exporter.get_finished_spans()}


async def test_a_streamed_answer_becomes_one_trace(spans: InMemorySpanExporter) -> None:
    events = [
        e async for e in service.ask_stream(QUESTION, None, None, StreamingLLM(), 5, object())
    ]  # type: ignore[arg-type]
    assert isinstance(events[-1], service.Answered)
    got = by_name(spans)
    assert set(got) == {"gst.ask", "embed", "retrieve", "rerank", "generate"}
    root = got["gst.ask"]
    trace_id = root.context.trace_id
    assert all(s.context.trace_id == trace_id for s in got.values())
    assert all(got[n].parent.span_id == root.context.span_id for n in got if n != "gst.ask")
    assert root.status.status_code == StatusCode.OK
    assert root.attributes["openinference.span.kind"] == "CHAIN"
    assert root.attributes["gst.cited"] == 1 and root.attributes["gst.refused"] is False
    # Stages run one after the other, inside the root span.
    order = [got[n] for n in ("embed", "retrieve", "rerank", "generate")]
    assert all(a.end_time <= b.start_time for a, b in zip(order, order[1:], strict=False))
    assert root.start_time <= order[0].start_time and order[-1].end_time <= root.end_time
    assert (got["embed"].end_time - got["embed"].start_time) == 12_000_000

    gen = got["generate"].attributes
    assert gen["openinference.span.kind"] == "LLM"
    assert gen["gen_ai.usage.input_tokens"] == 900 and gen["llm.token_count.total"] == 940
    assert gen["gen_ai.response.model"] == "qwen2.5:7b" and gen["gst.streamed"] is True
    assert "gst.first_token_ms" in gen
    ret = got["retrieve"].attributes
    assert ret["openinference.span.kind"] == "RETRIEVER"
    assert ret["retrieval.documents.0.document.id"] == "CGST-ACT-2017#3"
    assert ret["retrieval.documents.0.document.score"] == 4.1
    # Privacy by default: no question, answer or passage text leaves the app.
    sent = [str(v) for s in got.values() for v in s.attributes.values()]
    assert not any("Acme" in v or "goods were received" in v or "tax invoice" in v for v in sent)
    assert root.attributes["gst.question_chars"] == len(QUESTION)


async def test_content_is_sent_only_when_asked(
    spans: InMemorySpanExporter, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "tracing_capture_content", True)
    await service.ask(QUESTION, None, None, StreamingLLM(), 5, object())  # type: ignore[arg-type]
    got = by_name(spans)
    assert got["gst.ask"].attributes["input.value"] == QUESTION
    assert got["gst.ask"].attributes["output.value"] == ANSWER
    assert (
        got["retrieve"]
        .attributes["retrieval.documents.1.document.content"]
        .startswith("Section 17")
    )
    assert got["generate"].attributes["gst.streamed"] is False


async def test_a_failed_answer_is_an_error_trace(spans: InMemorySpanExporter) -> None:
    with pytest.raises(LLMError):
        async for _ in service.ask_stream(
            QUESTION, None, None, StreamingLLM(fail=True), 5, object()
        ):  # type: ignore[arg-type]
            pass
    root = by_name(spans)["gst.ask"]
    assert root.status.status_code == StatusCode.ERROR
    assert "ReadTimeout" in root.status.description
    assert root.attributes["gst.error_type"] == "LLMError"
    assert [e.name for e in root.events] == ["exception"]
    # Retrieval had finished, so its stages are still in the trace.
    assert "retrieve" in by_name(spans) and "generate" not in by_name(spans)


async def test_a_user_leaving_mid_answer_is_cancelled_not_an_error(
    spans: InMemorySpanExporter,
) -> None:
    gen = service.ask_stream(QUESTION, None, None, StreamingLLM(), 5, object())  # type: ignore[arg-type]
    await gen.__anext__()  # Retrieved
    await gen.__anext__()  # first token
    await gen.aclose()
    root = by_name(spans)["gst.ask"]
    assert root.attributes["gst.cancelled"] is True
    assert root.status.status_code != StatusCode.ERROR


async def test_off_by_default_and_never_breaks_answering(monkeypatch: pytest.MonkeyPatch) -> None:
    tracing.shutdown_tracing()
    assert tracing.endpoint_and_headers() == ("", {})
    assert tracing.setup_tracing() is False and not tracing.enabled()

    async def fake_retrieve(*args: Any, **kwargs: Any) -> Any:
        return "q", CHUNKS, CHUNKS, {"embed": 1.0}, []

    monkeypatch.setattr(service, "_retrieve", fake_retrieve)
    result = await service.ask(QUESTION, None, None, StreamingLLM(), 5)  # type: ignore[arg-type]
    assert result.answer == ANSWER

    # A broken tracer is logged, not raised.
    class Broken:
        def start_span(self, *a: Any, **k: Any) -> Any:
            raise RuntimeError("collector down")

    monkeypatch.setattr(tracing, "_tracer", Broken())
    tracing.record_ask(QUESTION, 0, result)


def test_langfuse_keys_build_the_endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "langfuse_public_key", "pk-lf-1")
    monkeypatch.setattr(s, "langfuse_secret_key", "sk-lf-2")
    monkeypatch.setattr(s, "langfuse_host", "https://langfuse.example.in/")
    url, headers = tracing.endpoint_and_headers()
    assert url == "https://langfuse.example.in/api/public/otel/v1/traces"
    assert headers["Authorization"] == "Basic " + base64.b64encode(b"pk-lf-1:sk-lf-2").decode()
    # An explicit endpoint (Phoenix) wins, with its own headers.
    monkeypatch.setattr(s, "tracing_endpoint", "http://localhost:6006/v1/traces")
    monkeypatch.setattr(s, "tracing_headers", "api_key=abc, x-team = tax")
    assert tracing.endpoint_and_headers() == (
        "http://localhost:6006/v1/traces",
        {"api_key": "abc", "x-team": "tax"},
    )


async def test_stopping_after_the_last_event_is_not_a_cancellation(
    spans: InMemorySpanExporter,
) -> None:
    """The eval runner returns as soon as it sees Answered, closing the stream."""
    gen = service.ask_stream(QUESTION, None, None, StreamingLLM(), 5, object())  # type: ignore[arg-type]
    async for event in gen:
        if isinstance(event, service.Answered):
            break
    await gen.aclose()
    roots = [s for s in spans.get_finished_spans() if s.name == "gst.ask"]
    assert len(roots) == 1
    assert roots[0].status.status_code == StatusCode.OK
    assert "gst.cancelled" not in roots[0].attributes
