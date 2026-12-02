"""The question-answering flow: embed -> retrieve -> prompt -> generate -> check.

ask() returns the whole result at once; ask_stream() yields the same result as
events, so the answer can be shown while the model is still writing it.
"""

import logging
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import date
from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession

from gst_copilot.config import get_settings
from gst_copilot.embeddings import Embedder
from gst_copilot.observe.tracing import trace_stage
from gst_copilot.rag.citations import audit_citations
from gst_copilot.rag.expand import expand
from gst_copilot.rag.glossary import expand_query
from gst_copilot.rag.llm import Completion, LLMClient, LLMError, StreamingLLMClient
from gst_copilot.rag.multihop import decompose_query as decompose_query
from gst_copilot.rag.multihop import fuse_multihop_candidates
from gst_copilot.rag.prompt import build_messages, is_partial, is_refusal
from gst_copilot.rag.rerank import Reranker, rerank
from gst_copilot.rag.retriever import RetrievedChunk, candidate_pool, search
from gst_copilot.rag.stale_law import check_stale_law

log = logging.getLogger("gst_copilot.rag")


@dataclass
class AskResult:
    mode: Literal["generated", "retrieval_only", "no_results"]
    answer: str | None
    retrieved: list[RetrievedChunk]  # top-k as ranked (retrieval metrics use this)
    search_query: str | None = None  # the question as searched (after glossary expansion)
    context: list[RetrievedChunk] = field(default_factory=list)  # what the LLM was shown
    cited: list[str] = field(default_factory=list)
    invalid_citations: list[str] = field(default_factory=list)
    refused: bool = False
    partial: bool = False  # answered part, said the rest is not covered
    truncated: bool = False  # the answer hit llm_max_tokens and was cut off
    timings_ms: dict[str, float] = field(default_factory=dict)
    prompt_version: str | None = None  # None when no LLM was called
    model: str | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    streamed: bool = False  # answered through POST /ask/stream
    as_of: date | None = None
    sub_queries: list[str] = field(default_factory=list)
    citation_completeness: float = 1.0
    uncited_claims: list[str] = field(default_factory=list)
    corpus_as_of: str = "2026-11-26"
    stale_law_warning: str | None = None
    amended_register_matches: list[str] = field(default_factory=list)
    corpus_as_of_by_doc: dict[str, str] = field(default_factory=dict)
    rule_note: str | None = None


async def _retrieve(
    question: str,
    session: AsyncSession,
    embedder: Embedder,
    k: int,
    reranker: Reranker | None,
    as_of: date | None = None,
) -> tuple[str, list[RetrievedChunk], list[RetrievedChunk], dict[str, float], list[str]]:
    """Embed, search, rerank, expand: (search query, top-k, LLM context, timings, sub_queries)."""
    t0 = time.perf_counter()
    settings = get_settings()
    with trace_stage("rag.decompose", {"question.len": len(question)}):
        sub_queries = decompose_query(question)
    # Search with the law's wording added; the LLM still gets the original question.
    query = expand_query(question) if settings.query_expansion == "glossary" else question
    with trace_stage("rag.embed", {"model": settings.embedding_model}):
        qvec = embedder.embed_query(query)
    t1 = time.perf_counter()

    if len(sub_queries) > 1:
        sub_candidate_pools: list[list[RetrievedChunk]] = []
        n_candidates = max(settings.rerank_candidates, k) if reranker is not None else k
        with trace_stage("rag.retrieve", {"subqueries.count": len(sub_queries)}):
            for sq in sub_queries:
                sq_expanded = expand_query(sq) if settings.query_expansion == "glossary" else sq
                sq_vec = embedder.embed_query(sq_expanded)
                if reranker is None:
                    sq_chunks = (
                        await search(session, sq_vec, k, query_text=sq_expanded, as_of=as_of)
                        if as_of is not None
                        else await search(session, sq_vec, k, query_text=sq_expanded)
                    )
                    sub_candidate_pools.append(sq_chunks)
                else:
                    sq_pool = (
                        await candidate_pool(
                            session, sq_vec, sq_expanded, n_candidates, as_of=as_of
                        )
                        if as_of is not None
                        else await candidate_pool(session, sq_vec, sq_expanded, n_candidates)
                    )
                    sub_candidate_pools.append(sq_pool)
        tr = time.perf_counter()
        fused = fuse_multihop_candidates(sub_candidate_pools, k=max(settings.rerank_candidates, k))
        if reranker is None:
            chunks = fused[:k]
            t2 = time.perf_counter()
            timings = {"embed": _ms(t0, t1), "retrieve": _ms(t1, t2)}
        else:
            with trace_stage("rag.rerank", {"reranker": reranker.name}):
                chunks = rerank(reranker, query, fused, k)
            t2 = time.perf_counter()
            timings = {"embed": _ms(t0, t1), "retrieve": _ms(t1, tr), "rerank": _ms(tr, t2)}
    elif reranker is None:
        with trace_stage("rag.retrieve", {"mode": "vector_or_hybrid"}):
            chunks = (
                await search(session, qvec, k, query_text=query, as_of=as_of)
                if as_of is not None
                else await search(session, qvec, k, query_text=query)
            )
        t2 = time.perf_counter()
        timings = {"embed": _ms(t0, t1), "retrieve": _ms(t1, t2)}
    else:
        n = max(settings.rerank_candidates, k)
        with trace_stage("rag.retrieve", {"mode": "candidate_pool"}):
            pool = (
                await candidate_pool(session, qvec, query, n, as_of=as_of)
                if as_of is not None
                else await candidate_pool(session, qvec, query, n)
            )
        tr = time.perf_counter()
        with trace_stage("rag.rerank", {"reranker": reranker.name}):
            chunks = rerank(reranker, query, pool, k)
        t2 = time.perf_counter()
        timings = {"embed": _ms(t0, t1), "retrieve": _ms(t1, tr), "rerank": _ms(tr, t2)}

    context = chunks
    if chunks and settings.context_expansion == "section":
        with trace_stage("rag.expand", {"max_chars": settings.context_max_chars}):
            context = await expand(session, chunks, qvec, settings.context_max_chars)
        timings["expand"] = _ms(t2, time.perf_counter())
    return query, chunks, context, timings, sub_queries


def _without_llm(
    query: str,
    chunks: list[RetrievedChunk],
    context: list[RetrievedChunk],
    timings: dict[str, float],
    as_of: date | None = None,
    sub_queries: list[str] | None = None,
) -> AskResult:
    audit_stale = check_stale_law(chunks)
    if not chunks:
        return AskResult(
            mode="no_results",
            answer=None,
            retrieved=[],
            search_query=query,
            timings_ms=timings,
            as_of=as_of,
            corpus_as_of=audit_stale.corpus_as_of,
            corpus_as_of_by_doc=audit_stale.corpus_as_of_by_doc,
            rule_note=audit_stale.rule_note,
            stale_law_warning=None,
            amended_register_matches=[],
            sub_queries=sub_queries or [],
        )
    return AskResult(
        mode="retrieval_only",
        answer=None,
        retrieved=chunks,
        search_query=query,
        context=context,
        timings_ms=timings,
        as_of=as_of,
        corpus_as_of=audit_stale.corpus_as_of,
        stale_law_warning=audit_stale.warning_banner,
        amended_register_matches=audit_stale.matched_sections,
        sub_queries=sub_queries or [],
    )


def _answered(
    query: str,
    chunks: list[RetrievedChunk],
    context: list[RetrievedChunk],
    completion: Completion,
    version: str,
    timings: dict[str, float],
    streamed: bool = False,
    as_of: date | None = None,
    sub_queries: list[str] | None = None,
) -> AskResult:
    with trace_stage("rag.audit_citations", {"context.chunks": len(context)}):
        audit = audit_citations(completion.text, context)

    audit_stale = check_stale_law(context or chunks)
    final_answer = completion.text
    if audit_stale.warning_banner and final_answer and not is_refusal(final_answer):
        final_answer = f"{final_answer}{audit_stale.warning_banner}"

    result = AskResult(
        mode="generated",
        answer=final_answer,
        retrieved=chunks,
        search_query=query,
        context=context,
        cited=audit.valid_citations,
        # A tag the model invented is a red flag: it is citing something it wasn't shown.
        invalid_citations=audit.invalid_citations,
        uncited_claims=audit.uncited_claims,
        citation_completeness=audit.completeness_score,
        refused=is_refusal(completion.text),
        partial=is_partial(completion.text),
        truncated=completion.truncated,
        prompt_version=version,
        timings_ms=timings,
        model=completion.model,
        prompt_tokens=completion.prompt_tokens,
        completion_tokens=completion.completion_tokens,
        streamed=streamed,
        as_of=as_of,
        corpus_as_of=audit_stale.corpus_as_of,
        stale_law_warning=audit_stale.warning_banner,
        amended_register_matches=audit_stale.matched_sections,
        sub_queries=sub_queries or [],
    )
    log.info(
        "question answered",
        extra={
            "fields": {
                "mode": result.mode,
                "streamed": streamed,
                "refused": result.refused,
                "partial": result.partial,
                "truncated": result.truncated,
                "prompt_version": result.prompt_version,
                "cited": len(result.cited),
                "invalid_citations": len(result.invalid_citations),
                "prompt_tokens": result.prompt_tokens,
                "completion_tokens": result.completion_tokens,
                **{f"ms_{k}": v for k, v in timings.items()},
            }
        },
    )
    return result


async def ask(
    question: str,
    session: AsyncSession,
    embedder: Embedder,
    llm: LLMClient | None,
    k: int,
    reranker: Reranker | None = None,
    as_of: date | None = None,
) -> AskResult:
    query, chunks, context, timings, sub_queries = await _retrieve(
        question, session, embedder, k, reranker, as_of=as_of
    )
    if not chunks or llm is None:
        return _without_llm(query, chunks, context, timings, as_of=as_of, sub_queries=sub_queries)
    version = get_settings().prompt_version
    t = time.perf_counter()
    with trace_stage("rag.generate", {"prompt_version": version}):
        completion = await llm.complete(build_messages(question, context, version))
    timings["generate"] = _ms(t, time.perf_counter())
    return _answered(
        query, chunks, context, completion, version, timings, as_of=as_of, sub_queries=sub_queries
    )


# ---------- streaming: the same flow, the answer sent piece by piece ----------


@dataclass(frozen=True)
class Retrieved:
    """First event: the passages, before the LLM starts (answer is still None)."""

    result: AskResult


@dataclass(frozen=True)
class Token:
    text: str


@dataclass(frozen=True)
class Answered:
    """Last event: the finished result, with citation checks, flags and timings."""

    result: AskResult


StreamEvent = Retrieved | Token | Answered


async def ask_stream(
    question: str,
    session: AsyncSession,
    embedder: Embedder,
    llm: LLMClient | None,
    k: int,
    reranker: Reranker | None = None,
    as_of: date | None = None,
) -> AsyncIterator[StreamEvent]:
    """Retrieved, then Token* as the model writes, then Answered.

    timings_ms gets "first_token": ms from the start of generation to the first
    piece of text. It is part of "generate", not an extra stage. Citation and
    refusal checks need the whole answer, so they arrive only with Answered.
    """
    query, chunks, context, timings, sub_queries = await _retrieve(
        question, session, embedder, k, reranker, as_of=as_of
    )
    if not chunks or llm is None:
        result = _without_llm(query, chunks, context, timings, as_of=as_of, sub_queries=sub_queries)
        yield Retrieved(result)
        yield Answered(result)
        return

    yield Retrieved(
        AskResult(
            mode="generated",
            answer=None,
            retrieved=chunks,
            search_query=query,
            context=context,
            timings_ms=dict(timings),
            as_of=as_of,
            sub_queries=sub_queries,
        )
    )
    version = get_settings().prompt_version
    messages = build_messages(question, context, version)
    t = time.perf_counter()
    completion: Completion | None = None
    if isinstance(llm, StreamingLLMClient):
        async for piece in llm.stream(messages):
            if isinstance(piece, Completion):
                completion = piece
                continue
            timings.setdefault("first_token", _ms(t, time.perf_counter()))
            yield Token(piece)
        if completion is None:
            raise LLMError("LLM stream ended without a final result")
    else:  # a client that cannot stream: one piece with the whole answer
        completion = await llm.complete(messages)
        timings["first_token"] = _ms(t, time.perf_counter())
        if completion.text:
            yield Token(completion.text)
    timings["generate"] = _ms(t, time.perf_counter())
    yield Answered(
        _answered(
            query,
            chunks,
            context,
            completion,
            version,
            timings,
            streamed=True,
            as_of=as_of,
            sub_queries=sub_queries,
        )
    )


def _ms(a: float, b: float) -> float:
    return round((b - a) * 1000, 1)
