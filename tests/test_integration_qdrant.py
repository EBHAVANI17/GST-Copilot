"""ADR 0062: Qdrant gives the same vector search as pgvector, kept in step by sync.

Real Postgres + pgvector, and Qdrant in-process (qdrant-client's local mode, the same
engine as the server for these calls). Run with: EMBEDDING_PROVIDER=fake pytest -m integration
"""

import os
from collections.abc import AsyncIterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import text, update
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from gst_copilot.config import get_settings
from gst_copilot.db.models import Document
from gst_copilot.embeddings import FakeEmbedder
from gst_copilot.ingest.pipeline import ingest_manifest
from gst_copilot.rag import qdrant_store
from gst_copilot.rag.retriever import search, vector_search

qdrant_client = pytest.importorskip("qdrant_client")
pytestmark = pytest.mark.integration
FIXTURES = Path(__file__).parent / "fixtures" / "sample_corpus"
EMB = FakeEmbedder(384)
QUESTIONS = [
    "within how many days must a supplier apply for registration",
    "input credit monthly credit statement invoice",
    "levy rate category blue widgets schedule",
    "who is liable to pay the tax",
]


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine(get_settings().database_url)
    async with engine.begin() as conn:
        await conn.execute(text("TRUNCATE documents RESTART IDENTITY CASCADE"))
    async with AsyncSession(engine, expire_on_commit=False) as s:
        yield s
    await engine.dispose()


@pytest.fixture
async def qdrant(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Any]:
    """In-process Qdrant, or a real server with QDRANT_TEST_URL=http://localhost:6333."""
    url = os.environ.get("QDRANT_TEST_URL")
    client = (
        qdrant_client.AsyncQdrantClient(url=url)
        if url
        else qdrant_client.AsyncQdrantClient(location=":memory:")
    )
    monkeypatch.setattr(get_settings(), "qdrant_collection", "gst_chunks_test")
    await client.delete_collection("gst_chunks_test")
    monkeypatch.setattr(qdrant_store, "get_qdrant", lambda: client)
    yield client
    await client.delete_collection("gst_chunks_test")


def _ids(hits: dict[int, Any]) -> list[tuple[float, frozenset[str]]]:
    """Ranked groups of equal score: chunks that tie may come back in either order."""
    groups: list[tuple[float, set[str]]] = []
    for h in hits.values():
        score = round(h.score, 3)
        if groups and groups[-1][0] == score:
            groups[-1][1].add(h.ref)
        else:
            groups.append((score, {h.ref}))
    return [(sc, frozenset(refs)) for sc, refs in groups]


async def test_qdrant_matches_pgvector(
    session: AsyncSession, qdrant: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    await ingest_manifest(session, EMB, FIXTURES / "manifest.csv")  # pgvector only
    report = await qdrant_store.sync_from_postgres(session)
    assert report.upserted == report.total > 4 and report.deleted == 0

    for q in QUESTIONS:
        v = EMB.embed_query(q)
        # Every chunk, so a group of ties is never cut in two by the limit.
        pg = await vector_search(session, v, 50)
        qd = await qdrant_store.qdrant_vector_search(v, 50)
        assert len(qd) == len(pg) == report.total
        assert _ids(qd) == _ids(pg), q
        for cid, a in pg.items():
            b = qd[cid]
            assert b.score == pytest.approx(a.score, abs=1e-3)
            assert (b.ref, b.text, b.title, b.section) == (a.ref, a.text, a.title, a.section)

    # The whole retriever, hybrid included, gives the same answer on either store.
    monkeypatch.setattr(get_settings(), "retrieval_mode", "hybrid")
    v = EMB.embed_query(QUESTIONS[1])
    pg_hybrid = [h.ref for h in await search(session, v, 4, query_text=QUESTIONS[1])]
    monkeypatch.setattr(get_settings(), "vector_store", "qdrant")
    qd_hybrid = [h.ref for h in await search(session, v, 4, query_text=QUESTIONS[1])]
    assert qd_hybrid == pg_hybrid


async def test_law_as_on_a_date_filters_the_same(session: AsyncSession, qdrant: Any) -> None:
    await ingest_manifest(session, EMB, FIXTURES / "manifest.csv")
    await session.execute(
        update(Document)
        .where(Document.doc_id == "SAMPLE-RULES")
        .values(effective_from=date(2022, 1, 1), effective_to=date(2023, 3, 31))
    )
    await session.execute(
        update(Document).where(Document.doc_id == "SAMPLE-ACT").values(effective_to=None)
    )
    await session.commit()
    await qdrant_store.sync_from_postgres(session)
    v = EMB.embed_query(QUESTIONS[1])
    for day in (date(2021, 6, 1), date(2022, 6, 1), date(2023, 3, 31), date(2024, 1, 1)):
        pg = await vector_search(session, v, 10, as_of=day)
        qd = await qdrant_store.qdrant_vector_search(v, 10, as_of=day)
        assert _ids(qd) == _ids(pg), day
        in_rules = any(h.doc_id == "SAMPLE-RULES" for h in qd.values())
        assert in_rules == (date(2022, 1, 1) <= day <= date(2023, 3, 31))


async def test_ingest_keeps_qdrant_in_step(
    session: AsyncSession, qdrant: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "vector_store", "qdrant")
    for name in ("registration.txt", "credit.txt"):
        (tmp_path / name).write_text((FIXTURES / name).read_text())
    rows = (FIXTURES / "manifest.csv").read_text().splitlines()[:3]
    (tmp_path / "manifest.csv").write_text("\n".join(rows) + "\n")
    first = await ingest_manifest(session, EMB, tmp_path / "manifest.csv")
    name = get_settings().qdrant_collection
    assert (await qdrant.count(name, exact=True)).count == first.chunks_written

    # Drop a document: its points go from Qdrant too.
    (tmp_path / "manifest.csv").write_text("\n".join([rows[0], rows[2]]) + "\n")
    await ingest_manifest(session, EMB, tmp_path / "manifest.csv")
    pg = (await session.execute(text("SELECT count(*) FROM chunks"))).scalar_one()
    assert (await qdrant.count(name, exact=True)).count == pg
    hits = await qdrant_store.qdrant_vector_search(EMB.embed_query("registration"), 10)
    assert {h.doc_id for h in hits.values()} == {"SAMPLE-RULES"}

    # A different embedding size is refused, not mixed in.
    monkeypatch.setattr(get_settings(), "embedding_dim", 768)
    with pytest.raises(RuntimeError, match="384-dim"):
        await qdrant_store.sync_from_postgres(session)
