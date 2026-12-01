# GST Copilot

A date-aware GST compliance assistant for small businesses and their accountants:

- **Law Q&A:** answers correct for the transaction date, with section-level citations, and refusal when no source supports an answer
- **ITC reconciliation:** purchase register vs GSTR-2B, with explained mismatches
- **Invoice checker:** GSTIN, tax type, rate on date, totals
- **Return preparation:** a traceable draft GSTR-3B (drafts only; it never files returns)

> Information, not tax advice. Built on public law documents and synthetic transaction data.

## Status

| Milestone | Scope | Status |
|---|---|---|
| M0 | Skeleton: API, worker, Postgres + pgvector, Redis, migrations, CI/CD | ✅ |
| M1 | Baseline RAG: ingestion, embeddings, vector search, `/ask`, evaluation harness | ✅ |
| M2 | Retrieval and answer quality, measured by ablations | ✅ |
| M3 | Observability, cost, latency | ✅ |
| M4 | ITC reconciliation + invoice checker | ✅ |
| M4b | Return preparation | ✅ |
| M5 | Data freshness + safety | ✅ |
| M6 | Hardening + launch | ✅ |

Milestone summaries: [M3](docs/milestones/m3.md), [M4](docs/milestones/m4.md), [M5](docs/milestones/m5.md), [M6](docs/milestones/m6.md)

## Targets (SLOs) & Measured Benchmarks

Full empirical results and methodology: [docs/RESULTS.md](docs/RESULTS.md) | [docs/EVAL_METHOD.md](docs/EVAL_METHOD.md)

| Metric | Target | Measured Baseline (Config P) | Status / Notes |
|---|---|---|---|
| Retrieval Hit@5 (section-level) | ≥ 0.85 | **0.904** (47/52 questions) | ⚠️ Lenient section-level; phrase-level evaluation pending labels |
| Retrieval Hit@10 (section-level) | ≥ 0.90 | **0.942** (49/52 questions) | ✅ Exceeds target (95% CI: [0.87, 1.00]) |
| Gold in Context (post-expansion) | ≥ 0.85 | **0.904** (47/52 questions) | ✅ Captures statutory provisions |
| Multi-hop All-Gold@10 | ≥ 0.50 | **0.500** live (**7/14**; `v4_P.json` **8/14**) | ℹ️ Heading-based Oracle reaches **14/14** (diagnostic, not pre-registered) |
| Correct refusal on unanswerable | ≥ 0.90 | **1.000** (17/17 out-of-scope) | ✅ Fail-closed abstention |
| Retrieval Latency P50 (Config P) | ≤ 2.0 s | **0.91–7.37 s** (3-session range) | ℹ️ Indicative, laptop CPU, varies run to run |
| Retrieval Latency P50 (Config A) | ≤ 100 ms | **20.65–727.20 ms** (3-session range) | ℹ️ Indicative, laptop CPU, varies run to run |
| Corpus Freshness (Phase 6) | Current | *BLOCKED* (Act as of 2021-08-31) | Manual CBIC PDF download required |
| End-to-End LLM Generation (Phase 8, Config F) | Refuse ≥ 0.90 / Invalid Cit = 0 | **94.1%** abstain (16/17), **0/38** invalid citations | ✅ `qwen2.5:3b` via Ollama (19.2% false refusal; E2E P50 = 8.24 s) |

## Architecture: The Dual-Engine Pattern

```
corpus/manifest.csv ─→ ingest: extract → repair → section chunks → embed ─→ Postgres + pgvector
client ─→ FastAPI (/ui, /ask, /ask/stream, /reconcile, /check-invoice):
          ├── ENGINE 1 (Statutory RAG):
          │   Multi-hop planner → PostgreSQL FTS (ts_rank_cd) + BGE embeddings
          │   → Reciprocal Rank Fusion (RRF) → Cross-encoder rerank → Section expansion
          │   → Grounded prompt → LLM streaming → 3-Layer citation verification
          └── ENGINE 2 (Deterministic Core):
              In-memory CSV/PDF parse → Mod-36 GSTIN checksum → Place of supply checks
              → Rule-based 10-category reconciliation → Circular 170 GSTR-3B Table 4 draft
```

Design decisions are recorded in [docs/adr](docs/adr). Key architectural choices include:

- **Storage & Infrastructure:** [ADR 0002](docs/adr/0002-postgres-pgvector-as-single-store.md) (Postgres + pgvector as unified operational and vector store), [ADR 0029](docs/adr/0029-m6-hardening-and-launch.md) (QueuePool tuning, security headers, CORS, graceful shutdown).
- **Ingestion & Text Processing:** [ADR 0004](docs/adr/0004-structure-aware-chunking.md) (Statutory section-boundary chunking), [ADR 0010](docs/adr/0010-pdf-text-repair.md) (Official PDF repair and OCR artifact cleanup).
- **Retrieval Precision:** [ADR 0005](docs/adr/0005-hybrid-retrieval.md) (Hybrid dense/sparse search combining PostgreSQL full-text search with cover density ranking `ts_rank_cd` and BGE vector search via Reciprocal Rank Fusion), [ADR 0006](docs/adr/0006-cross-encoder-reranker.md) (Cross-encoder reranking), [ADR 0008](docs/adr/0008-section-expansion.md) (Full section context expansion), [ADR 0028](docs/adr/0028-date-aware-retrieval.md) (Date-aware temporal SQL filtering).
- **Deterministic Core vs Model Role:** [ADR 0019](docs/adr/0019-itc-reconciliation-data.md) (*"Deterministic rules decide; a model only explains"*), [ADR 0020](docs/adr/0020-reconciliation-matcher.md) / [ADR 0022](docs/adr/0022-hard-reconciliation-data.md) (Deterministic 10-category reconciliation engine), [ADR 0023](docs/adr/0023-invoice-checker.md) (Format, official GSTN Mod-36 checksum, and arithmetic checks), [ADR 0026](docs/adr/0026-reconciliation-explanations.md) (Statutory citations and action guidance), [ADR 0027](docs/adr/0027-draft-gstr3b-table4.md) (Auditable Form GSTR-3B Table 4 return compilation).
- **Safety, Freshness & Observability:** [ADR 0012](docs/adr/0012-ask-logs-and-feedback.md) (AskLog and feedback tracing), [ADR 0024](docs/adr/0024-notification-watcher.md) (24-hour gazette SLA and `/ready` freshness checks), [ADR 0025](docs/adr/0025-ask-safety.md) (Input boundaries and prompt injection defense).

### Statutory GSTR-3B Table 4 Reporting (CBIC Circular No. 170/02/2022-GST)

The deterministic reconciliation engine classifies every input transaction into Form GSTR-3B Table 4 categories following CBIC Circular 170/02/2022-GST and GSTN Notification No. 14/2022-CT:

| GSTR-3B Table 4 Row | Statutory Classification | Underlying Law & Rules | Handling in GST Copilot |
|---|---|---|---|
| **Table 4(A)(5)** | All other ITC (Eligible Inward Supplies) | CGST Act s.16(2), s.16(2)(aa) | All eligible invoices matched from GSTR-2B enter gross credit. |
| **Table 4(B)(1)** | Permanent Reversals (Ineligible ITC) | CGST Rules r.38, r.42, r.43; CGST Act s.17(5) | Blocked credits (motor vehicles, food/catering, personal consumption). |
| **Table 4(B)(2)** | Temporary Reversals (Reversible Others) | CGST Act s.16(2)(b); CGST Rules r.37 | Invoices in GSTR-2B missing from books (goods in transit) or subject to Rule 37 180-day proportionate reversal with Section 50 interest. |
| **Table 4(C)** | Net ITC Available | 4(A) minus 4(B) | Net statutory credit available for tax payment ledger credit. |
| **Table 4(D)(1)** | Other Details: Reclaimed ITC | Circular 170 Para 4.3(E) | Re-availment of temporary credit previously reversed under 4(B)(2) upon subsequent payment. |
| **Table 4(D)(2)** | Other Details: Ineligible ITC | CGST Act s.16(4); Place of Supply rules | Ineligible credit due to annual return cut-offs or PoS state restrictions. |

### Data Privacy & In-Memory Processing Guarantee

GST Copilot strictly safeguards financial records:
- **Zero Disk Persistence:** Purchase register CSVs, GSTR-2B CSVs, and vendor PDF bills are processed entirely within volatile RAM streams (`io.StringIO` / `io.BytesIO`) bounded by strict byte limits (5 MB).
- **No Third-Party Transmission of Financials:** Raw invoices are never forwarded to external LLMs, hosted embeddings, or remote telemetry APIs.
- **Traceable Audit Logs:** The application logs operational execution metadata (row counts, checksum rule failures, latency) without storing party names, line item amounts, or invoice descriptions.

### Statutory Corpus Coverage

Built on public statutory law:
- **Acts & Rules:** Central Goods and Services Tax (CGST) Act 2017, Integrated Goods and Services Tax (IGST) Act 2017, and CGST Rules 2017.
- **Circulars & Notifications:** Key administrative and clarification circulars including Circular No. 170/02/2022-GST (GSTR-3B Table 4 reporting) and Circular No. 193/05/2023-GST.
- **Temporal Freshness:** Monitored against CBIC gazette releases under ADR 0024. Ingest new notifications or amendments by updating `corpus/manifest.csv` and running `python -m gst_copilot.ingest corpus/manifest.csv`.

## Run locally

Requirements: Python 3.11+, Docker Desktop, Git.

```bash
cp .env.example .env              # Windows PowerShell: copy .env.example .env
docker compose up --build         # db, redis, migrations, api, worker
curl http://localhost:8000/ready  # {"status":"ready", ...}
```

Open http://localhost:8000/docs for the interactive API docs.

### Load documents and ask a question

```bash
# 1. Put official PDFs in corpus/raw/ and list them in corpus/manifest.csv (see corpus/README.md)
python -m gst_copilot.ingest corpus/manifest.csv

# 2. Ask (retrieval-only until an LLM is configured in .env)
curl -X POST http://localhost:8000/ask -H "content-type: application/json" \
     -d '{"question": "What does the Act say about registration?"}'

# 2b. Watch a streamed answer in the terminal
python -m gst_copilot.client "What are the conditions for taking input tax credit?"

# 3. Evaluate on your golden set; usage report from real questions
python -m gst_copilot.evals evals/golden.jsonl
python -m gst_copilot.observe --days 7
```

## Results

### Measured Benchmarks (52-question answerable evaluation cohort)

For comprehensive, reproducible results from the systematic ablations, chunk-size sweeps, component latencies, and multi-hop decomposition experiments, see [docs/RESULTS.md](file:///c:/Users/Bhavani/GST/gst-copilot-m0/gst-copilot/docs/RESULTS.md).

- **Production Retrieval (Config P):** Section Hit@5: 90.4% (47/52) | Strict Clause Hit@5: 84.6% (44/52) | Section Hit@10: 94.2% (49/52) | Strict Clause Hit@10: 90.4% (47/52).
- **Latency Breakdown (Config P):** Embed P50 = 11.60 ms, Candidate Pool Retrieve P50 = 8.00 ms (dense-only), Rerank P50 = 726.60 ms, Section Expand P50 = 4.70 ms, Total P50 = 750.10 ms (P95 = 951.55 ms).
- **Chunk-Size Sweep:** 1200-char baseline outperforms 900-char and 600-char alternatives; smaller chunks cause 98% chunk explosion and degrade multi-hop all-gold recall from 57.1% to 35.7%.
- **Multi-Hop Decomposition:** Method M1b and Gold-Section Oracle evaluated under pre-registered protocol; decision rule rejected adoption (multi-hop all-gold delta = -1 vs +2 required). Decomposition remains disabled by default (`decomposition_mode="none"`).

### Golden set v1 (10 questions: 8 answerable, 2 unanswerable)

| Version | hit@5 | MRR | Keyword correctness | Citation accuracy | Correct refusal | p95 latency |
|---|---|---|---|---|---|---|
| M1 baseline (fixed chunks, vector only) | 0.875 | 0.635 | – | – | – | 58.5 ms (retrieval only) |
| M1 + qwen2.5:3b (Ollama, RTX 4050) | 0.875 | 0.635 | 0.25 | 0.60 | 1.00 | 3.0 s |
| M1 + qwen2.5:7b (18% on CPU) | 0.875 | 0.635 | 0.25 | 0.80 | 1.00 | 32.3 s |
| M2.1 section chunks + qwen2.5:3b | 0.875 | 0.688 | 0.375 | 0.80 | 1.00 | 4.5 s |
| M2.2 + numbers in digits, vector (default) | 1.0 | 0.65 | 0.25 | 0.71 | 1.00 | 17.7 s* |
| M2.2 hybrid RRF (opt-in, not default) | 1.0 | 0.854 | 0.25 | 1.00 | 1.00 | 9.7 s* |
| M2.3 + cross-encoder reranker (default) | 1.0 | 0.938 | 0.25 | 0.83 | 1.00 | – |
| M2.5 + section expansion (3 runs) | 1.0 | 0.938 | 0.616 | 0.905 | 1.00 | 12.6 s |
| M2.5 with qwen2.5:7b q4 (18% CPU) | 1.0 | 0.938 | 0.756 | 0.857 | 1.00 | 49.6 s |
| M2.5 with qwen2.5:7b q3 (100% GPU) | 1.0 | 0.938 | 0.594 | 0.875 | 1.00 | 24.4 s* |
| M2.6 + PDF text repair (3 runs) | 1.0 | 1.0 | 0.583 | 0.822 | 1.00 | 10.3 s |

*includes the LLM's first-load time. From M2.5 the keyword column is keyword_recall and
the citation column is citation_section_accuracy (stricter: the right section, not only
the right document).

- **M1:** the 7B model improved citations only, at 10x latency: the bottleneck was retrieval, not model size.
- **M2.1:** section_hit@5 0.875; s.16(3) found, the s.16(2) 180-day proviso lost.
- **M2.2:** hybrid ranked documents better but lost the right section for q001/q002, so vector stays the default (ADR 0005).
- **M2.3:** section_hit@1 0.375 → 0.875. Retrieval stopped being the bottleneck (ADR 0006).
- **M2.4:** prompt ablation, one change at a time; "at most 6 points" (m2-v3) won, section headers hurt (ADR 0007).
- **M2.5:** context_recall 0.662 → 0.938 (ADR 0008).
- **Model choice (ADR 0009):** 7B q4 answers best but does not fit 6 GB VRAM; 3-bit fits but loses the gain. Default stays qwen2.5:3b.
- **M2.6:** context_recall 1.0; answer metrics did not improve, so generation with the 3B model is the bottleneck.

### Golden set v2 and held-out set (retrieval)

Every keyword checked against the PDFs (`python -m gst_copilot.evals.check`).

| Version | hit@5 | hit@1 | section_hit@5 | section_hit@1 | section MRR |
|---|---|---|---|---|---|
| M2.6 on golden v2 (30 questions) | 0.80 | 0.60 | 0.68 | 0.44 | 0.537 |
| M2.7 + GST glossary query expansion | 0.92 | 0.76 | 0.76 | 0.52 | 0.613 |
| M2.7 on held-out set (10 new questions, run once) | 0.625 | 0.50 | 0.625 | 0.375 | 0.463 |
| M3 on golden v2 + 3 application questions (33) | 0.893 | 0.75 | 0.786 | 0.536 | 0.643 |

Golden v1 overstated quality: the system had been tuned on its 8 ITC questions. Held-out
answers (3 runs): keyword_recall 0.271, citation_section_accuracy 0.667, correct refusal
1.0, false refusal 0.125. This is the honest estimate on unseen GST topics.

### M3: latency and cost (golden v2, 33 questions)

| Change | Before | After | ADR |
|---|---|---|---|
| Warm-up at startup | first question 17 s | models loaded before /ready | 0015 |
| Streaming (`/ask/stream`) | first word with the whole answer (~13 s) | first word while writing | 0016 |
| Rerank 10 candidates | ttft p50 3.4 s | ttft p50 1.5-2.3 s | 0017 |

Cost (ADR 0018): 2425 prompt + 115 answer tokens per answer. Local model: no per-token
cost; on GPT-5 mini about 0.84 USD per 1,000 answers.

## What M2 changed, and how it was measured

Every change was an ablation (one variable at a time) with an ADR in docs/adr.

| Step | Change | Effect | ADR |
|---|---|---|---|
| 1 | Section-aware chunks + noise removal | right section found for s.16(3) | 0004 |
| 2 | Numbers in digits; hybrid search tried | hybrid lowered section_hit, kept off | 0005 |
| 3 | Cross-encoder reranker | section_hit@1 0.375 → 0.875 (v1) | 0006 |
| 4 | Answer limits, prompt ablation | p95 9.3 s → 5.8 s; "≤ 6 points" prompt won | 0007 |
| 5 | Whole sections to the LLM | context_recall 0.66 → 0.94 | 0008 |
| 6 | Model comparison on 6 GB GPU | 7B best but 4x slower; 3B default | 0009 |
| 7 | PDF word repair | context_recall 1.0 (v1) | 0010 |
| 8 | Golden v2 + glossary query expansion | section_hit@5 0.68 → 0.76 (v2) | 0011 |

Evaluation in three levels: golden v1 (8 questions) and v2 (25) were used for tuning;
a held-out set (8 answerable + 2 unanswerable, run once) gives the honest estimate:
section_hit@5 0.625, correct refusal 1.0. Golden keywords are checked against the
PDFs before every run (python -m gst_copilot.evals.check).

## Develop

```bash
python -m venv .venv
source .venv/bin/activate         # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
pre-commit install

ruff check . && ruff format --check .
mypy src
pytest -q                                    # unit tests
EMBEDDING_PROVIDER=fake pytest -m integration  # needs Postgres (docker compose up db)
```

## Project layout

```
src/gst_copilot/
  api/main.py        app factory, request-ID + logging middleware, warm-up at startup
  api/health.py      /health (liveness) and /ready (readiness, waits for warm-up)
  api/ask.py         POST /ask and POST /ask/stream (server-sent events)
  api/feedback.py    POST /feedback
  config.py          settings from environment variables
  logging.py         JSON logs with request IDs
  db/                async SQLAlchemy engine, sessions, tables
  worker.py          arq background worker (ping, ingest jobs)
  embeddings.py      Embedder interface: fastembed (local) and fake (tests)
  ingest/            manifest → extract → repair → section chunks → embed → store
  rag/               retriever, reranker, glossary, section expansion, prompt, LLM, ask service
  observe/           ask logs, usage report, tokens and cost
  evals/             golden sets, metrics, checker, LLM judge, evaluation CLI
  client.py          terminal client for streamed answers
corpus/              manifest.csv (committed) and raw/ documents (not committed)
evals/               golden.jsonl and holdout.jsonl
migrations/          alembic database migrations
tests/               unit and integration tests
docs/adr/            architecture decision records
docs/milestones/     milestone summaries
.github/workflows/   CI: lint, types, tests, integration, image publish
```
