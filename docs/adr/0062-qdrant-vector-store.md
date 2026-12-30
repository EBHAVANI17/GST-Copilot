# ADR 0062: Qdrant as an optional vector index

Status: accepted (v0.57.0)

## Context

Vector search runs in Postgres with pgvector, which suits the current corpus. A larger
corpus (all notifications, circulars and case law, per state), or many firms asking at
once, would need a tuned ANN index and search on its own machine. Qdrant is a common
choice: HNSW, payload filters, quantisation, a free cloud tier and a single binary.

## Decision

1. **`VECTOR_STORE=pgvector|qdrant`**, with pgvector as the default. Only
   `vector_search` changes; keyword search, RRF fusion, reranking and expansion are
   shared, so hybrid search behaves the same on either store.
2. **Postgres is the source of truth.** Qdrant is a derived index: point id = chunk id;
   payload = what an answer needs plus validity dates as YYYYMMDD integers (with
   payload indexes). Ingest syncs after its commit; `qdrant_store sync` rebuilds it
   (upsert all, delete stale), and `check` compares counts for monitoring.
3. **Same date semantics** as SQL: (from is null or from <= d) and (to is null or
   to >= d), as nested should/must filters.
4. **A vector-size mismatch is refused**, so a model change can't mix 384-dim and 768-dim
   vectors.
5. **Parity is tested** on real Postgres against Qdrant (in-process locally, a real
   server in CI): same chunks, scores within 0.001, same order up to ties, same date
   filtering, the full hybrid retriever equal, and ingest keeping counts in step.

## Verification

- Parity tests pass in-process and against a real Qdrant 1.21.0 server.
- `sync` and `check` were run against that server: out of step (exit 1), then in step
  (exit 0) after sync.

## Consequences

- Two stores to keep in step. Ingest is the only writer of chunks, and it syncs; a
  failed sync leaves Qdrant behind, and `check` catches that.
- Answers need one Qdrant call for vectors plus a Postgres call for keywords in hybrid
  mode.
