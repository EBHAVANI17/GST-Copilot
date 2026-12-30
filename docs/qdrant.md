# Qdrant as the vector index (ADR 0062)

By default vector search runs in Postgres (pgvector). With a large corpus, or to run
search on its own machine, point it at Qdrant instead. Postgres stays the source of
truth: documents, chunks, embeddings and keyword search all stay there. Qdrant holds a
copy of each chunk's vector, plus what an answer needs (title, text, citation and
validity dates).

## Turn it on

```
pip install ".[qdrant]"           # or build the image with EXTRAS=qdrant
VECTOR_STORE=qdrant
QDRANT_URL=http://qdrant:6333     # or a Qdrant Cloud URL (free 1 GB cluster) + QDRANT_API_KEY
QDRANT_COLLECTION=gst_chunks

python -m gst_copilot.rag.qdrant_store sync    # copy every chunk across, once
python -m gst_copilot.rag.qdrant_store check   # counts match? exit 1 if not
```

Locally: `docker compose --profile qdrant up -d qdrant`. Without a server,
`QDRANT_PATH=/data/qdrant` runs Qdrant inside the app, saved to that folder.

After this, every ingest run syncs Qdrant itself: new and changed chunks are upserted,
and points for removed chunks are deleted. `sync` can be run again at any time; it
makes Qdrant hold exactly what Postgres holds.

## What stays the same

- Hybrid retrieval: Qdrant's vector ranks and Postgres keyword ranks are fused (RRF)
  just as before.
- "Law as on date": validity dates are filters in Qdrant, with the same rule (no start,
  or start on or before the date; and no end, or end on or after it).
- Citations, reranking, context expansion and tracing don't change.

The tests check that the same searches return the same chunks, scores and order
(chunks with equal scores may swap places) from either store, with and without a date,
against a real Qdrant server in CI.

## Switching back

Set `VECTOR_STORE=pgvector` (or remove it). Nothing in Postgres was changed.

If the embedding model changes size (for example 384 to 768), delete the collection and
run `sync` again: a mismatched collection is refused, never mixed.
