"""Verify that non-firing query decomposition produces exact baseline M0 retrieval."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

from gst_copilot.rag import service as rag_service
from gst_copilot.rag.multihop import decompose_query
from gst_copilot.rag.retriever import RetrievedChunk


def _make_chunk(doc_id: str, idx: int, section: str) -> RetrievedChunk:
    return RetrievedChunk(
        doc_id=doc_id,
        title="CGST Act",
        source_url="https://example.test",
        chunk_index=idx,
        text=f"Section {section}. Sample statutory text {idx}",
        score=1.0 - idx * 0.05,
        section=section,
    )


def test_non_firing_decomposition_equals_baseline_m0() -> None:
    """When decompose_query returns <= 1 sub-query, _retrieve must take exact M0 baseline path."""
    question = "What is the time limit for claiming ITC?"
    assert decompose_query(question) == [question]

    sample_chunks = [_make_chunk("CGST-ACT-2017", i, "16") for i in range(5)]

    fake_embedder = MagicMock()
    fake_embedder.embed_query.return_value = [0.1, 0.2, 0.3]

    fake_session = AsyncMock()

    async def _run() -> tuple[list[RetrievedChunk], list[RetrievedChunk]]:
        with (
            patch("gst_copilot.rag.service.search", new=AsyncMock(return_value=sample_chunks)),
            patch(
                "gst_copilot.rag.service.expand",
                new=AsyncMock(side_effect=lambda s, c, q, m: c),
            ),
            patch(
                "gst_copilot.rag.service.fuse_multihop_candidates",
                side_effect=AssertionError(
                    "fuse_multihop_candidates must not be called for M0/M1 non-firing"
                ),
            ),
        ):
            # M0: explicit single-query lambda
            rag_service.decompose_query = lambda q: [q]
            _, m0_chunks, _, _, m0_sq = await rag_service._retrieve(
                question, fake_session, fake_embedder, k=5, reranker=None
            )

            # M1: real decompose_query (fires on 0 triggers -> [question])
            rag_service.decompose_query = decompose_query
            _, m1_chunks, _, _, m1_sq = await rag_service._retrieve(
                question, fake_session, fake_embedder, k=5, reranker=None
            )
            assert m0_sq == m1_sq == [question]
            return m0_chunks, m1_chunks

    m0_chunks, m1_chunks = asyncio.run(_run())
    assert [c.chunk_index for c in m0_chunks] == [c.chunk_index for c in m1_chunks]
    assert [c.doc_id for c in m0_chunks] == [c.doc_id for c in m1_chunks]
