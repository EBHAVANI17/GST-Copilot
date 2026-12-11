"""POST /ask: answer a GST question from the indexed documents, with citations.

POST /ask/stream: the same answer as server-sent events, so the client can show the
passages at once and the answer word by word while the model writes it.
"""

import json
import logging
from collections.abc import AsyncIterator
from datetime import date
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from gst_copilot.config import get_settings
from gst_copilot.db.session import get_session
from gst_copilot.embeddings import Embedder, get_embedder
from gst_copilot.governance.audit import AuditLog, get_audit_log, sha256_hex
from gst_copilot.governance.pii import MaskResult, mask
from gst_copilot.governance.tenant import get_tenant
from gst_copilot.logging import request_id_var
from gst_copilot.observe.store import AskRecorder, get_ask_recorder
from gst_copilot.rag.grounding import GroundingReport, check_grounding
from gst_copilot.rag.llm import LLMClient, LLMError, get_llm
from gst_copilot.rag.rerank import Reranker, get_reranker
from gst_copilot.rag.service import AskResult, Retrieved, Token, ask, ask_stream

log = logging.getLogger("gst_copilot.api")
router = APIRouter(tags=["ask"])
LLM_UNAVAILABLE = "The language model is unavailable."


class AskRequest(BaseModel):
    question: str = Field(description="3 to ASK_MAX_QUESTION_CHARS (1000) characters")
    top_k: int | None = Field(default=None, ge=1, le=20)
    as_of: date | None = Field(
        default=None,
        description="Filter retrieval to provisions in force on this date (YYYY-MM-DD)",
    )

    @field_validator("question")
    @classmethod
    def _length(cls, value: str) -> str:
        # Trim first, so "   " is not a question; the limit is a setting (ADR 0025).
        value = value.strip()
        limit = get_settings().ask_max_question_chars
        if len(value) < 3:
            raise ValueError("question must have at least 3 characters")
        if len(value) > limit:
            raise ValueError(f"question must have at most {limit} characters")
        return value


class Passage(BaseModel):
    ref: str
    doc_id: str
    title: str
    source_url: str
    section: str | None
    score: float
    # Rank in vector / keyword search (1 = best); null = not found by that search.
    vector_rank: int | None
    keyword_rank: int | None
    rerank_score: float | None
    cited: bool  # in /ask/stream's "passages" event always false: see "done".cited
    text: str


class GroundingClaim(BaseModel):
    text: str
    refs: list[str]
    status: Literal["supported", "weak", "unsupported", "uncited"]
    overlap: float
    missing_numbers: list[str]


class Grounding(BaseModel):
    """Is each sentence of the answer backed by the passage it cites? (ADR 0032)"""

    score: float
    supported: int
    weak: int
    unsupported: int
    uncited: int
    claims: list[GroundingClaim]


class AskResponse(BaseModel):
    ask_id: int | None = None  # send it to POST /feedback; null if logging is off or failed
    mode: Literal["generated", "retrieval_only", "no_results"]
    answer: str | None
    refused: bool
    partial: bool
    truncated: bool
    passages: list[Passage]
    invalid_citations: list[str]
    prompt_version: str | None
    model: str | None
    timings_ms: dict[str, float]
    disclaimer: str = "Information, not tax advice."
    as_of: date | None = None
    sub_queries: list[str] = Field(default_factory=list)
    grounding: Grounding | None = None  # null when there is no generated answer
    pii_masked: dict[str, int] = Field(default_factory=dict)  # kind -> count (ADR 0030)


@router.post("/ask", response_model=AskResponse)
async def ask_endpoint(
    body: AskRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
    embedder: Annotated[Embedder, Depends(get_embedder)],
    llm: Annotated[LLMClient | None, Depends(get_llm)],
    reranker: Annotated[Reranker | None, Depends(get_reranker)],
    recorder: Annotated[AskRecorder | None, Depends(get_ask_recorder)],
    tenant: Annotated[str, Depends(get_tenant)],
    audit: Annotated[AuditLog | None, Depends(get_audit_log)],
) -> AskResponse:
    k = body.top_k or get_settings().retrieval_top_k
    masked = _mask(body.question)
    question = masked.text
    try:
        result = await ask(question, session, embedder, llm, k, reranker, as_of=body.as_of)
    except LLMError as exc:
        # Don't leak provider details to the caller; they are in the logs.
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, LLM_UNAVAILABLE) from exc
    request_id = request_id_var.get()
    ask_id = (
        await recorder.record(session, question, result, request_id, tenant)
        if recorder is not None
        else None
    )
    grounding = _grounding(result)
    await _audit(audit, tenant, request_id, question, result, grounding, masked, ask_id)
    return AskResponse(
        ask_id=ask_id,
        mode=result.mode,
        answer=result.answer,
        refused=result.refused,
        partial=result.partial,
        truncated=result.truncated,
        passages=_passages(result),
        invalid_citations=result.invalid_citations,
        prompt_version=result.prompt_version,
        model=result.model,
        timings_ms=result.timings_ms,
        disclaimer=_build_disclaimer(result),
        as_of=result.as_of,
        sub_queries=result.sub_queries,
        grounding=_grounding_out(grounding),
        pii_masked=masked.found,
    )


def _mask(question: str) -> MaskResult:
    """Personal data never reaches the model, ask_logs or the audit trail (ADR 0030)."""
    return mask(question) if get_settings().pii_masking else MaskResult(question)


def _grounding(result: AskResult) -> GroundingReport | None:
    if result.mode != "generated" or not result.answer or result.refused:
        return None
    return check_grounding(
        result.answer, result.context or result.retrieved, get_settings().grounding_min_overlap
    )


def _grounding_out(report: GroundingReport | None) -> Grounding | None:
    if report is None:
        return None
    return Grounding(
        score=report.score,
        supported=report.supported,
        weak=report.weak,
        unsupported=report.unsupported,
        uncited=report.uncited,
        claims=[GroundingClaim(**vars(c)) for c in report.claims],
    )


async def _audit(
    audit: AuditLog | None,
    tenant: str,
    request_id: str | None,
    question: str,
    result: AskResult,
    grounding: GroundingReport | None,
    masked: MaskResult,
    ask_id: int | None,
) -> None:
    if audit is None:
        return
    await audit.record(
        tenant,
        "ask",
        {
            "ask_id": ask_id,
            "question_sha256": sha256_hex(question),
            "mode": result.mode,
            "refused": result.refused,
            "cited": result.cited,
            "invalid_citations": len(result.invalid_citations),
            "grounding_score": grounding.score if grounding else None,
            "unsupported_claims": grounding.unsupported if grounding else 0,
            "pii_masked": masked.found,
            "as_of": result.as_of.isoformat() if result.as_of else None,
            "streamed": result.streamed,
        },
        request_id,
    )


def _build_disclaimer(result: AskResult) -> str:
    base = "Information, not tax advice."
    chunks = result.context or result.retrieved
    if not chunks:
        return base
    titles: list[str] = []
    seen: set[str] = set()
    for c in chunks:
        if c.title and c.title not in seen:
            seen.add(c.title)
            titles.append(c.title)
    if not titles:
        return base
    return f"{base} Law versions used: {'; '.join(titles)}. Law may have changed after these dates."


def _passages(result: AskResult) -> list[Passage]:
    cited = set(result.cited)
    return [
        Passage(
            ref=c.ref,
            doc_id=c.doc_id,
            title=c.title,
            source_url=c.source_url,
            section=c.section,
            score=c.score,
            vector_rank=c.vector_rank,
            keyword_rank=c.keyword_rank,
            rerank_score=c.rerank_score,
            cited=c.ref in cited,
            text=c.text,
        )
        for c in (result.context or result.retrieved)
    ]


class StreamDone(BaseModel):
    """The last event of /ask/stream: everything /ask returns except the passages."""

    ask_id: int | None = None
    mode: Literal["generated", "retrieval_only", "no_results"]
    answer: str | None
    refused: bool
    partial: bool
    truncated: bool
    cited: list[str]
    invalid_citations: list[str]
    prompt_version: str | None
    model: str | None
    timings_ms: dict[str, float]
    disclaimer: str = "Information, not tax advice."
    as_of: date | None = None
    sub_queries: list[str] = Field(default_factory=list)
    grounding: Grounding | None = None  # null when there is no generated answer
    pii_masked: dict[str, int] = Field(default_factory=dict)  # kind -> count (ADR 0030)


def sse(event: str, data: BaseModel | dict[str, Any]) -> str:
    """One server-sent event. JSON has no raw newlines, so "data:" is one line."""
    payload = (
        data.model_dump_json()
        if isinstance(data, BaseModel)
        else json.dumps(data, ensure_ascii=False)
    )
    return f"event: {event}\ndata: {payload}\n\n"


STREAM_DOC = """Server-sent events (text/event-stream), in this order:

- `passages`: `{"mode", "search_query", "passages": [...]}` before generation starts
- `token`: `{"text": "..."}` many times, the answer as the model writes it
- `done`: `{"ask_id", "answer", "refused", "cited", "timings_ms", ...}` (see StreamDone)
- `error`: `{"detail": "..."}` instead of `done` if the language model fails

The HTTP status is 200 once streaming starts, so errors arrive as an `error` event."""


@router.post(
    "/ask/stream",
    response_class=StreamingResponse,
    description=STREAM_DOC,
    responses={200: {"content": {"text/event-stream": {}}, "description": "Event stream"}},
)
async def ask_stream_endpoint(
    body: AskRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
    embedder: Annotated[Embedder, Depends(get_embedder)],
    llm: Annotated[LLMClient | None, Depends(get_llm)],
    reranker: Annotated[Reranker | None, Depends(get_reranker)],
    recorder: Annotated[AskRecorder | None, Depends(get_ask_recorder)],
    tenant: Annotated[str, Depends(get_tenant)],
    audit: Annotated[AuditLog | None, Depends(get_audit_log)],
) -> StreamingResponse:
    k = body.top_k or get_settings().retrieval_top_k
    # The body is sent after the request middleware has finished, so keep the ID now.
    request_id = request_id_var.get()
    masked = _mask(body.question)
    question = masked.text

    async def events() -> AsyncIterator[str]:
        token = request_id_var.set(request_id)
        try:
            async for event in ask_stream(
                question, session, embedder, llm, k, reranker, as_of=body.as_of
            ):
                if isinstance(event, Token):
                    yield sse("token", {"text": event.text})
                elif isinstance(event, Retrieved):
                    r = event.result
                    yield sse(
                        "passages",
                        {
                            "mode": r.mode,
                            "search_query": r.search_query,
                            "sub_queries": r.sub_queries,
                            "passages": [p.model_dump() for p in _passages(r)],
                        },
                    )
                else:
                    r = event.result
                    ask_id = (
                        await recorder.record(session, question, r, request_id, tenant)
                        if recorder is not None
                        else None
                    )
                    grounding = _grounding(r)
                    await _audit(audit, tenant, request_id, question, r, grounding, masked, ask_id)
                    yield sse(
                        "done",
                        StreamDone(
                            ask_id=ask_id,
                            mode=r.mode,
                            answer=r.answer,
                            refused=r.refused,
                            partial=r.partial,
                            truncated=r.truncated,
                            cited=r.cited,
                            invalid_citations=r.invalid_citations,
                            prompt_version=r.prompt_version,
                            model=r.model,
                            timings_ms=r.timings_ms,
                            disclaimer=_build_disclaimer(r),
                            as_of=r.as_of,
                            sub_queries=r.sub_queries,
                            grounding=_grounding_out(grounding),
                            pii_masked=masked.found,
                        ),
                    )
        except LLMError as exc:
            log.warning("stream failed", extra={"fields": {"error": str(exc)}})
            yield sse("error", {"detail": LLM_UNAVAILABLE})
        finally:
            request_id_var.reset(token)

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        # no-cache: never store; X-Accel-Buffering: tell nginx not to buffer the stream.
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
