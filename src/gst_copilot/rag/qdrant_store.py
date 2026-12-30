"""Qdrant as the vector index (ADR 0062). VECTOR_STORE=qdrant.

Postgres stays the source of truth: documents, chunks, their text and embeddings, and
keyword search. Qdrant holds a copy of each chunk's vector with the fields an answer
needs (title, text, citation, validity dates), so a vector search is one Qdrant call.
Hybrid retrieval still fuses Qdrant's vector ranks with Postgres keyword ranks (RRF).

Why have it: pgvector scans every row unless an index is built and tuned; Qdrant's HNSW
index, payload filters and quantisation keep search fast as the corpus grows to
millions of chunks, and it can run on its own machine.

Keeping it in step: ingest syncs after each run; `python -m gst_copilot.rag.qdrant_store
sync` rebuilds from Postgres at any time (upserts every chunk, deletes points whose chunk
is gone), and `check` compares the two counts.

Point id = chunks.id. Dates are stored as YYYYMMDD integers for range filters.
"""

import asyncio
import logging
import sys
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from gst_copilot.config import get_settings
from gst_copilot.db.models import Chunk, Document

log = logging.getLogger("gst_copilot.qdrant")
BATCH = 256


def _day(d: date | None) -> int | None:
    return None if d is None else d.year * 10000 + d.month * 100 + d.day


@lru_cache
def get_qdrant() -> Any:
    """AsyncQdrantClient: a server (QDRANT_URL), a local folder (QDRANT_PATH), or memory."""
    try:
        from qdrant_client import AsyncQdrantClient
    except ImportError as exc:
        raise RuntimeError('VECTOR_STORE=qdrant needs: pip install ".[qdrant]"') from exc
    s = get_settings()
    if s.qdrant_url:
        return AsyncQdrantClient(url=s.qdrant_url, api_key=s.qdrant_api_key or None, timeout=10)
    if s.qdrant_path:
        return AsyncQdrantClient(path=s.qdrant_path)
    return AsyncQdrantClient(location=":memory:")


async def ensure_collection(client: Any, dim: int) -> None:
    from qdrant_client import models

    name = get_settings().qdrant_collection
    if await client.collection_exists(name):
        info = await client.get_collection(name)
        size = info.config.params.vectors.size
        if size != dim:
            raise RuntimeError(
                f"Qdrant collection {name} holds {size}-dim vectors, the embedder makes {dim}. "
                "Delete the collection and run sync again."
            )
        return
    await client.create_collection(
        name, vectors_config=models.VectorParams(size=dim, distance=models.Distance.COSINE)
    )
    for field in ("effective_from", "effective_to"):
        await client.create_payload_index(name, field, models.PayloadSchemaType.INTEGER)
    await client.create_payload_index(name, "doc_id", models.PayloadSchemaType.KEYWORD)


@dataclass
class SyncReport:
    upserted: int = 0
    deleted: int = 0
    total: int = 0


async def sync_from_postgres(session: AsyncSession, client: Any | None = None) -> SyncReport:
    """Make Qdrant hold exactly the chunks Postgres holds."""
    from qdrant_client import models

    client = client or get_qdrant()
    s = get_settings()
    await ensure_collection(client, s.embedding_dim)
    stmt = select(
        Chunk.id,
        Chunk.chunk_index,
        Chunk.text,
        Chunk.section,
        Chunk.embedding,
        Document.doc_id,
        Document.title,
        Document.source_url,
        Document.effective_from,
        Document.effective_to,
    ).join(Document, Document.id == Chunk.document_id)
    report = SyncReport()
    keep: set[int] = set()
    batch: list[Any] = []
    for r in (await session.execute(stmt)).all():
        keep.add(r.id)
        batch.append(
            models.PointStruct(
                id=r.id,
                vector=[float(x) for x in r.embedding],
                payload={
                    "doc_id": r.doc_id,
                    "title": r.title,
                    "source_url": r.source_url,
                    "chunk_index": r.chunk_index,
                    "text": r.text,
                    "section": r.section,
                    "effective_from": _day(r.effective_from),
                    "effective_to": _day(r.effective_to),
                },
            )
        )
        if len(batch) >= BATCH:
            await client.upsert(s.qdrant_collection, batch, wait=True)
            report.upserted += len(batch)
            batch = []
    if batch:
        await client.upsert(s.qdrant_collection, batch, wait=True)
        report.upserted += len(batch)

    stale: list[int] = []
    offset = None
    while True:
        points, offset = await client.scroll(
            s.qdrant_collection, limit=1000, offset=offset, with_payload=False, with_vectors=False
        )
        stale.extend(int(p.id) for p in points if int(p.id) not in keep)
        if offset is None:
            break
    if stale:
        await client.delete(s.qdrant_collection, models.PointIdsList(points=stale), wait=True)
    report.deleted = len(stale)
    report.total = (await client.count(s.qdrant_collection, exact=True)).count
    log.info("qdrant synced", extra={"fields": vars(report)})
    return report


def _date_filter(as_of: date | None) -> Any:
    """In force on as_of: (from is null or from <= d) and (to is null or to >= d)."""
    if as_of is None:
        return None
    from qdrant_client import models

    d = _day(as_of)

    def open_or(field: str, rng: Any) -> Any:
        return models.Filter(
            should=[
                models.IsNullCondition(is_null=models.PayloadField(key=field)),
                models.FieldCondition(key=field, range=rng),
            ]
        )

    return models.Filter(
        must=[
            open_or("effective_from", models.Range(lte=d)),
            open_or("effective_to", models.Range(gte=d)),
        ]
    )


async def qdrant_vector_search(
    query_vector: list[float], n: int, as_of: date | None = None, client: Any | None = None
) -> dict[int, Any]:
    """Same shape as retriever.vector_search: {chunk id: RetrievedChunk}, best first."""
    from gst_copilot.rag.retriever import RetrievedChunk

    client = client or get_qdrant()
    res = await client.query_points(
        get_settings().qdrant_collection,
        query=query_vector,
        limit=n,
        query_filter=_date_filter(as_of),
        with_payload=True,
    )
    out: dict[int, Any] = {}
    for p in res.points:
        pl = p.payload or {}
        out[int(p.id)] = RetrievedChunk(
            doc_id=pl["doc_id"],
            title=pl["title"],
            source_url=pl["source_url"],
            chunk_index=int(pl["chunk_index"]),
            text=pl["text"],
            section=pl.get("section"),
            score=round(float(p.score), 4),  # Qdrant's cosine score is the similarity
        )
    return out


async def _main(cmd: str) -> int:
    from sqlalchemy import func

    from gst_copilot.db.session import get_sessionmaker

    async with get_sessionmaker()() as session:
        if cmd == "sync":
            r = await sync_from_postgres(session)
            print(f"upserted {r.upserted}, deleted {r.deleted}, now {r.total} points")
            return 0
        pg = (await session.execute(select(func.count(Chunk.id)))).scalar_one()
        client = get_qdrant()
        name = get_settings().qdrant_collection
        qd = (
            (await client.count(name, exact=True)).count
            if await client.collection_exists(name)
            else 0
        )
        print(
            f"postgres chunks: {pg}; qdrant points: {qd}; "
            + ("in step" if pg == qd else "OUT OF STEP: run sync")
        )
        return 0 if pg == qd else 1


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "check"
    if cmd not in {"sync", "check"}:
        sys.exit("usage: python -m gst_copilot.rag.qdrant_store [sync|check]")
    sys.exit(asyncio.run(_main(cmd)))
