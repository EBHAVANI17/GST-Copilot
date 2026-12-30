# GST Copilot

A date-aware GST compliance assistant for small businesses and their accountants:

- **Law Q&A:** answers correct for the transaction date, with section-level citations, and refusal when no source supports an answer
- **ITC reconciliation:** purchase register vs GSTR-2B, with explained mismatches
- **Invoice checker:** GSTIN, tax type, totals, CGST = SGST, tax at a valid GST rate for
  the date, and the exact rate from your firm's HSN/SAC list
- **Return preparation:** a traceable draft GSTR-3B (drafts only; it never files returns)
- **Firm workspace (multi-user):** each tax firm gets its own workspace with any number of
  employees (seat limit per firm), roles (owner, admin, manager, staff), a client
  portfolio, a compliance calendar of GSTR-1/3B/9 tasks with assignment, review and
  comments, a team workload dashboard and an audit trail of who did what for which client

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
| M7 | Multi-user firm workspace: accounts, roles, seats, clients, tasks, audit | ✅ |
| M7.1 | Invoice rate checks + firm HSN/SAC list, state-wise QRMP dates, email invites, password reset, daily reminders | ✅ |
| M8 | Client-level access: staff see only the clients they lead or are added to (firm setting) | ✅ |
| M9 | GSTR-1 tables and GSTR-3B 3.1/3.2 drafted from a sales register | ✅ |
| M10 | Security: two-factor sign-in, HttpOnly cookie sessions with CSRF, rate limits | ✅ |
| M11 | Data governance: retention, firm export, member erasure, firm deletion; platform console | ✅ |
| M12 | Operations: offline-safe tests, browser tests in CI, Prometheus metrics, backup/restore runbook | ✅ |
| M13 | Notice Desk: read GST notices, track reply dates as tasks, draft replies citing the law | ✅ |

Milestone summaries: [M3](docs/milestones/m3.md), [M4](docs/milestones/m4.md), [M5](docs/milestones/m5.md), [M6](docs/milestones/m6.md), [M7](docs/milestones/m7.md)

## Deploy for free

- **Recommended:** Google Cloud Run plus Neon Postgres. One script, `scripts/deploy-cloudrun.sh`, run in Cloud Shell: [docs/deploy/cloud-run.md](docs/deploy/cloud-run.md).
- **No card:** Render plus Neon with the `render.yaml` Blueprint. Steps, limits, and why Cloudflare cannot host this app: [docs/deploy/free-hosting.md](docs/deploy/free-hosting.md).

## Targets (SLOs)

| Metric | Target | Current |
|---|---|---|
| Retrieval section_hit@5 | ≥ 0.85 | 0.786 golden v2, 0.625 held-out |
| Citation accuracy | ≥ 0.95 | 0.74 (3B model; ADR 0009) |
| Correct refusal on unanswerable | ≥ 0.90 | 1.0 |
| Time to first word, Q&A (p95) | ≤ 5 s | 2.5 s (streaming) |
| Full answer, Q&A (p95) | ≤ 5 s | 7.6 s |
| New notification indexed | within 24 h | – (M5) |

## Architecture

```
corpus/manifest.csv ─→ ingest: extract → repair → section chunks → embed ─→ Postgres + pgvector
client ─→ FastAPI /ask, /ask/stream:
          glossary expansion → vector search → cross-encoder rerank → whole sections
          → grounded prompt → LLM (any OpenAI-compatible API) → citation + refusal checks
          → ask_logs (answers, timings, tokens) ← /feedback
          /health, /ready (waits for model warm-up)
```

Design decisions are recorded in [docs/adr](docs/adr). Key architectural choices include:

- **Storage & Infrastructure:** [ADR 0002](docs/adr/0002-postgres-pgvector-as-single-store.md) (Postgres + pgvector as unified operational and vector store), [ADR 0029](docs/adr/0029-m6-hardening-and-launch.md) (QueuePool tuning, security headers, CORS, graceful shutdown).
- **Ingestion & Text Processing:** [ADR 0004](docs/adr/0004-structure-aware-chunking.md) (Statutory section-boundary chunking), [ADR 0010](docs/adr/0010-pdf-text-repair.md) (Official PDF repair and OCR artifact cleanup).
- **Retrieval Precision:** [ADR 0005](docs/adr/0005-hybrid-retrieval.md) (Hybrid dense/sparse search), [ADR 0006](docs/adr/0006-cross-encoder-reranker.md) (Cross-encoder reranking), [ADR 0008](docs/adr/0008-section-expansion.md) (Full section context expansion), [ADR 0028](docs/adr/0028-date-aware-retrieval.md) (Date-aware temporal SQL filtering).
- **Deterministic Core vs Model Role:** [ADR 0019](docs/adr/0019-itc-reconciliation-data.md) (*"Deterministic rules decide; a model only explains"*), [ADR 0020](docs/adr/0020-reconciliation-matcher.md) / [ADR 0022](docs/adr/0022-hard-reconciliation-data.md) (Deterministic 10-category reconciliation engine), [ADR 0023](docs/adr/0023-invoice-checker.md) (Format, Mod-36 GSTIN checksum, and arithmetic checks), [ADR 0026](docs/adr/0026-reconciliation-explanations.md) (Statutory citations and action guidance), [ADR 0027](docs/adr/0027-draft-gstr3b-table4.md) (Auditable Form GSTR-3B Table 4 return compilation).
- **Safety, Freshness & Observability:** [ADR 0012](docs/adr/0012-ask-logs-and-feedback.md) (AskLog and feedback tracing), [ADR 0024](docs/adr/0024-notification-watcher.md) (24-hour gazette SLA and `/ready` freshness checks), [ADR 0025](docs/adr/0025-ask-safety.md) (Input boundaries and prompt injection defense).

### Statutory Corpus Coverage

Built on public statutory law:
- **Acts & Rules:** Central Goods and Services Tax (CGST) Act 2017, Integrated Goods and Services Tax (IGST) Act 2017, and CGST Rules 2017.
- **Circulars & Notifications:** Key administrative and clarification circulars including Circular No. 170/02/2022-GST (GSTR-3B Table 4 reporting) and Circular No. 193/05/2023-GST.
- **Temporal Freshness:** Monitored against CBIC gazette releases under ADR 0024. Ingest new notifications or amendments by updating `corpus/manifest.csv` and running `python -m gst_copilot.ingest corpus/manifest.csv`.

## Run locally

Requirements: Python 3.11+, Docker Desktop, Git.

```bash
cp .env.example .env              # Windows PowerShell: copy .env.example .env
# set SECRET_KEY in .env:  python -c "import secrets; print(secrets.token_urlsafe(48))"
docker compose up --build         # db, redis, migrations, api, worker
curl http://localhost:8000/ready  # {"status":"ready", ...}
```

Open http://localhost:8000/ui and choose **Create firm account**: you become the firm's
owner. Then:

1. **Team** tab: add employees one by one or many at once; each gets a one-time
   password to change at first sign-in.
2. **Clients** tab: add clients or import a CSV
   (`name,gstin,trade_name,filing_frequency,contact_name,contact_email,contact_phone,assigned_email,notes`).
3. **Tasks** tab: *Generate return calendar* creates GSTR-1, GSTR-3B and ITC
   reconciliation tasks for every client, assigned to the client's employee.
4. Employees pick a client in **Working for**, then use Ask Law, Reconcile ITC and
   Check Invoice; every run is filed under that client in the activity trail.

To email invite links, "forgot password" links and a daily due-date reminder, set
`EMAIL_BACKEND=smtp`, the `SMTP_*` settings and `APP_BASE_URL` (see `.env.example`); the
worker sends reminders every day at 09:01 IST. Managers keep the firm's HSN/SAC rate list
under **Check Invoice**. In **Team**, an owner can limit staff to the clients they lead
or are added to (ADR 0032); managers add people to a client from its page.

For a private deployment set `ALLOW_SIGNUP=false` and create firms yourself:

```bash
python -m gst_copilot.workspace create-firm "Sharma & Associates" owner@sharma.in "Priya Sharma" --seats 50
python -m gst_copilot.workspace set-seats sharma-associates 0   # 0 = unlimited
python -m gst_copilot.workspace list-firms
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

# 4. Standard metrics on the same answers (pip install -e ".[evals]"; evals/README.md)
python -m gst_copilot.evals.ragas_run reports/eval-<time>.dataset.jsonl     # Ragas
GSTC_EVAL_DATASET=reports/eval-<time>.dataset.jsonl pytest -m llm_eval tests/llm_evals   # DeepEval
cd evals/promptfoo && npx promptfoo@latest eval -j 1                          # Promptfoo
```

Traces of every answer (embed, retrieve, rerank, generate, tokens, errors) can go to
Arize Phoenix or Langfuse over OpenTelemetry: see [docs/tracing.md](docs/tracing.md).

Questions can be spoken (Whisper, or the browser's own recognition) and answers read
aloud: see [docs/voice.md](docs/voice.md).

Clients' photos and scans can be sorted by type (invoice, e-way bill, bank statement,
receipt, notice...) with CLIP, zero-shot: see [docs/document-sorting.md](docs/document-sorting.md).

Vector search can run on Qdrant instead of pgvector: see [docs/qdrant.md](docs/qdrant.md).

Production monitoring (Prometheus metrics and alerts, a Grafana dashboard, and a daily
quality report on real answers): see [docs/monitoring.md](docs/monitoring.md).

Ask a client for documents with a secure upload link they open on their phone, with no
account needed: see [docs/document-requests.md](docs/document-requests.md).

Everything can run on free, open-source software, including the answering model
(Qwen2.5 on Ollama or llama.cpp): see [docs/free-and-open-source.md](docs/free-and-open-source.md).

## Results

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
pip install -e ".[ui]" && playwright install chromium
pytest -m ui                                 # browser tests; needs a migrated database
```

Backups: `scripts/backup.sh` and `scripts/restore.sh`; see
[docs/runbooks/backup-restore.md](docs/runbooks/backup-restore.md). Prometheus metrics are
at `/metrics` (ADR 0036).

## Project layout

```
src/gst_copilot/
  api/main.py        app factory, request-ID + logging middleware, warm-up at startup
  api/health.py      /health (liveness) and /ready (readiness, waits for warm-up)
  api/ask.py         POST /ask and POST /ask/stream (server-sent events)
  api/feedback.py    POST /feedback
  api/auth.py        sign-up, sign-in, /auth/me, password change (M7)
  api/team.py        firm, employees, seats, roles (M7)
  api/clients.py     client portfolio, CSV import (M7)
  api/tasks.py       compliance tasks, return calendar, comments (M7)
  api/dashboard.py   /dashboard and /activity (M7)
  api/rates.py       the firm's HSN/SAC rate list (M7.1)
  api/returns.py     POST /returns/outward: GSTR-1 and GSTR-3B 3.1 draft (M9)
  api/governance.py  firm export, retention, member erasure, firm deletion (M11)
  api/platform.py    platform console: every firm, plans, seats (M11)
  api/notices.py     Notice Desk: read, track and draft replies to GST notices (M13)
  returns/           sales register reader and outward return compiler (M9)
  notices/           notice reader, form catalogue, reply drafter (M13)
  workspace/         passwords, tokens, 2FA, rate limits, roles, client access, due dates, audit, email, CLI (M7-M10)
  metrics.py         Prometheus metrics at /metrics (M12)
  config.py          settings from environment variables
  logging.py         JSON logs with request IDs
  db/                async SQLAlchemy engine, sessions, tables
  worker.py          arq background worker (ping, ingest jobs)
  embeddings.py      Embedder interface: fastembed (local) and fake (tests)
  ingest/            manifest → extract → repair → section chunks → embed → store
  rag/               retriever, reranker, glossary, section expansion, prompt, LLM, ask service
  observe/           ask logs, usage report, tokens and cost
  evals/             golden sets, metrics, checker, LLM judge, evaluation CLI,
                     Ragas / DeepEval / Promptfoo adapters (ADR 0058)
  client.py          terminal client for streamed answers
corpus/              manifest.csv (committed) and raw/ documents (not committed)
evals/               golden.jsonl and holdout.jsonl
migrations/          alembic database migrations
tests/               unit and integration tests
docs/adr/            architecture decision records
docs/milestones/     milestone summaries
.github/workflows/   CI: lint, types, tests, integration, image publish
```
