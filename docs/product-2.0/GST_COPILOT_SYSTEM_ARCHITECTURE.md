# GST Copilot 2.0 — System Architecture

| Field | Value |
|---|---|
| Document state | DESIGN DELIVERABLE — target architecture; only the components marked LIVE exist |
| Prepared | 2026-11-05 |
| Current deployment | Docker Compose: Postgres 16 + pgvector, Redis 7, Alembic migration job, FastAPI API, arq worker, static `/ui` |
| Current security posture | No authentication, no tenancy, no roles, CORS `*`; not production-ready |
| Proposed tenancy design | v3.5, **BLOCKED** by G1 critical defects D-01…D-04 and high defects D-05…D-07 |
| Binding constraints | Dual-engine separation, deterministic money, evidence-bound AI, server-side authorisation, draft-never-filed |

---

## 1. Architecture principles

| ID | Principle | Consequence |
|---|---|---|
| AP-1 | Two engines, no shared state | Engine A (probabilistic) never writes financial results; Engine B (deterministic) never calls an LLM for a number |
| AP-2 | Deterministic core, probabilistic edge | Every monetary figure originates in `Decimal` arithmetic; model output is text and citations only |
| AP-3 | Evidence before assertion | Retrieval evidence and validation results travel with any answer or draft |
| AP-4 | Server authority | Tenant, role and permission are derived server-side; the client is never trusted |
| AP-5 | Boring, explicit transactions | Financial state changes are transactional, versioned and audited |
| AP-6 | Fail closed on security, fail visible on capability | Missing auth denies access; missing backend shows a labelled unavailable state |
| AP-7 | One corpus, many tenants | Statutory content is global reference data; customer data is tenant-scoped |
| AP-8 | Jobs for slow work | Ingestion, extraction, large reconciliation and reports never block an API request (worker pattern already established) |
| AP-9 | Reproducibility | Model, prompt version, corpus date, engine version, tolerance and input hashes are recorded with every result |
| AP-10 | Export, do not file | No filing integration enters scope without separate authorisation and verification |

---

## 2. The nine layers

```text
┌───────────────────────────────────────────────────────────────────────────────┐
│ L1  Presentation          React SPA /app · legacy /ui · public pages          │
├───────────────────────────────────────────────────────────────────────────────┤
│ L2  Edge and API gateway  TLS · routing · rate limit · security headers       │
├───────────────────────────────────────────────────────────────────────────────┤
│ L3  Identity and access   OIDC/session · MFA · RBAC · tenant context          │
├───────────────────────────────────────────────────────────────────────────────┤
│ L4  Application services  FastAPI routers · use cases · validation · SSE      │
├───────────────────────────────────────────────────────────────────────────────┤
│ L5  AI orchestration      Engine A: retrieve · rerank · expand · generate ·    │
│                           audit · refuse                                     │
├───────────────────────────────────────────────────────────────────────────────┤
│ L6  Deterministic engine  Engine B: parse · match · classify · compile ·      │
│                           explain                                            │
├───────────────────────────────────────────────────────────────────────────────┤
│ L7  Knowledge and ingest  Manifest · fetch · extract · chunk · embed · index  │
├───────────────────────────────────────────────────────────────────────────────┤
│ L8  Data and persistence  Postgres + pgvector · Redis · object storage        │
├───────────────────────────────────────────────────────────────────────────────┤
│ L9  Platform operations   Jobs · observability · evaluation · CI/CD · backup  │
└───────────────────────────────────────────────────────────────────────────────┘
```

### 2.1 Layer responsibilities

| Layer | Responsibilities | Components | Current status |
|---|---|---|---|
| L1 Presentation | Routing, layout, accessibility, local UI state, streaming rendering, honest unavailable states | React + TypeScript SPA at `/app` (PROP); vanilla four-tab UI at `/ui` (LIVE); public pages (PROP) | PARTIAL |
| L2 Edge | TLS termination, routing `/` `/app` `/api` `/ui`, compression, rate limiting, security headers, upload size limits, request ids | Reverse proxy / platform ingress (not in repo); FastAPI security-header and request-id middleware (LIVE) | PARTIAL |
| L3 Identity and access | Authentication, session lifecycle, MFA, organisation membership, RBAC, tenant resolution, identity assertions | OIDC-compatible auth service (PROP); session store in Postgres/Redis (PROP); v3.5 HMAC identity assertions (BLOCKED) | ABSENT |
| L4 Application services | HTTP contracts, request validation, authorisation checks, orchestration of engines and jobs, response shaping, error envelope | FastAPI routers: `ask`, `feedback`, `reconcile`, `check_invoice`, `health` (LIVE, unauthenticated); `/api/v1` domain routers (PROP) | PARTIAL |
| L5 AI orchestration | Query analysis, retrieval, fusion, rerank, context expansion, prompt construction, generation, citation audit, abstention | `rag/service.py`, `retriever.py`, `rerank.py`, `expand.py`, `glossary.py`, `multihop.py`, `citations.py`, `prompt.py` (LIVE); retrieval inspector API (PROP) | LIVE (single-turn) |
| L6 Deterministic engine | CSV parsing, GSTIN validation, matching, classification, explanations, Table 4 compilation, invoice checks | `recon/csvio.py`, `gstin.py`, `matcher.py`, `explain.py`, `gstr3b.py`, `invoice/extract.py`, `invoice/check.py` (LIVE) | LIVE (per request) |
| L7 Knowledge and ingestion | Manifest validation, fetch, hash, extract, chunk, embed, transactional index update, freshness | `ingest/pipeline.py`, `embeddings.py`, `manifest`, CLI (LIVE); ingestion API and job history (PROP) | PARTIAL |
| L8 Data | Durable relational state, vector index, queue, object storage, caches | Postgres 16 + pgvector (`documents`, `chunks`, `ask_logs`; LIVE); Redis (LIVE); object storage (PROP) | PARTIAL |
| L9 Platform operations | Background execution, health, logging, metrics, tracing, evaluation gates, migrations, backup and restore | arq worker (`ping`, `ingest`; LIVE); `/health`, `/ready` (LIVE); Docker Compose (LIVE); metrics/tracing/CI production pipeline (PROP) | PARTIAL |

---

## 3. Trust boundaries

| Boundary | Inside | Outside | Control |
|---|---|---|---|
| TB-1 Browser to edge | User agent | Public internet | TLS, CSP, HSTS, secure cookies, CSRF, input limits |
| TB-2 Edge to application | Gateway | API process | mTLS or private network, request id, trusted proxy headers only from the gateway |
| TB-3 Application to identity | API | Auth service / session store | Signed tokens or server-side session lookup; no client-supplied tenant claim accepted directly |
| TB-4 Application to database | API/worker | Postgres | Least-privilege role, RLS with non-bypass role (PROP), TLS, connection pooling, statement timeout |
| TB-5 Application to model provider | API | External or local LLM | Egress allow-list, no customer documents in prompts by design, timeout and circuit breaker, response size cap |
| TB-6 Application to document sources | Ingestion | Internet | Allow-listed schemes and hosts, SSRF protection, size and content-type limits, hash verification |
| TB-7 Tenant to tenant | One organisation | Another organisation | Server-derived tenant, composite tenant-safe foreign keys, RLS, no cross-tenant identifiers, 404 on mismatch |
| TB-8 Operator to tenant | Platform Operator | Customer data | Break-glass access only, audited, no bulk export without approval |

The current deployment crosses TB-3, TB-4, TB-7 and TB-8 without controls because identity and tenancy do not exist. This is the primary architectural blocker, not a frontend concern.

---

## 4. Runtime topology

### 4.1 Current (LIVE)

```text
Browser ──HTTP──> FastAPI (uvicorn) ──> Postgres 16 + pgvector
                        │                   documents, chunks, ask_logs
                        ├──> Redis 7 <────── arq worker (ping, ingest)
                        ├──> Embedding provider (BGE local or fake)
                        ├──> Reranker (cross-encoder or fake)
                        └──> LLM (OpenAI-compatible endpoint)
Static UI served from /ui by the same FastAPI process.
Alembic runs as a one-shot compose service before the API starts.
```

### 4.2 Target (PROP)

```text
Client
  │ HTTPS
  ▼
CDN / WAF ── static SPA (/app assets)
  │
  ▼
Ingress ──> API replicas (stateless FastAPI)
              │        │            │
              │        │            └──> Model gateway (internal LLM proxy, quotas, timeouts)
              │        └──> Redis (sessions, rate limits, queue)
              └──> Postgres primary + read replica (tenant data, vector index, audit)
                         ▲
Worker replicas ─────────┘
  ├── ingestion
  ├── document extraction
  ├── reconciliation (large batches)
  ├── report generation
  └── notifications

Object storage (tenant-prefixed, encrypted, signed URLs)
Metrics / logs / traces (operator-only)
Backup and restore (PITR + object storage versioning)
```

Topology rules:

- API replicas are stateless. Sessions live in the session store, not process memory.
- The worker is a separate deployment with its own scaling and concurrency limits. It never serves HTTP.
- Database migrations run as a distinct job before a deployment, never at application start.
- The LLM is reached only through the model gateway; API keys never enter the browser or logs.
- Static assets are immutable and content-hashed; `index.html` is no-store.

### 4.3 Deployment environments

| Environment | Data | Purpose | Restrictions |
|---|---|---|---|
| Local | Synthetic only | Development | Debug endpoints allowed; never public |
| Test | Synthetic | Automated tests | Fake embedding/reranker; no external legal answers |
| Staging | Synthetic or approved de-identified | Release verification | Production-like auth and tenancy; no real customer data |
| Production | Customer data | Service | Break-glass only; audited; no debug endpoints |

No environment may seed the UI with sample financial values. Demo data is confined to the retained `/ui` demo and is explicitly labelled.

---

## 5. Layer contracts

### 5.1 L1 to L2/L4: API client contract

| Concern | Contract |
|---|---|
| Base path | `/api/v1` for domain APIs; `/health`, `/ready` remain operational; legacy `/ask`, `/reconcile`, `/check-invoice` remain during migration |
| Auth | HttpOnly `Secure` `SameSite=Lax` session cookie; CSRF token for state-changing calls; no bearer token in local storage |
| Content | `application/json` except uploads (`multipart/form-data`) and SSE (`text/event-stream`) |
| Errors | RFC 9457 `application/problem+json`: `type`, `title`, `status`, `detail`, `instance`, `request_id`, optional `errors[]` field path |
| Pagination | Cursor-based `?cursor=&limit=`; responses include `next_cursor`, `has_more`; total counts only when cheap and permitted |
| Idempotency | `Idempotency-Key` required for financial mutations and uploads |
| Time | ISO 8601 UTC with `Z`; display in IST with the zone label |
| Money | JSON strings with two decimals, never floats: `"1234.50"`; currency `INR` implied and explicitly labelled where exported |
| Identifiers | Opaque UUID strings; no financial identifiers in URLs |
| Rate limits | `429` with `Retry-After`; per-user and per-tenant buckets |
| Versioning | Additive changes within `v1`; breaking changes require `v2`; deprecation announced via `Deprecation` and `Sunset` headers |

### 5.2 L2 to L3: identity context

```json
{
  "sub": "user_uuid",
  "session_id": "session_uuid",
  "tenant_id": "org_uuid",
  "membership_id": "membership_uuid",
  "roles": ["finance_manager"],
  "permissions": ["recon.run", "recon.read", "reports.read"],
  "mfa": true,
  "email_verified": true,
  "issued_at": "2026-11-05T10:00:00Z",
  "expires_at": "2026-11-05T10:30:00Z"
}
```

Rules:

- The API derives `tenant_id`, roles and permissions from the session or a verifiable identity assertion. It never accepts `X-Tenant-ID`, `X-Organization-ID` or a role header as authority.
- A request without a valid context is rejected before any business logic (`401`).
- A resource whose `tenant_id` differs from the context returns `404`, not `403`.
- Permission checks are centralized in a dependency, not duplicated per route, and each route declares the permission it requires.
- Sensitive actions (role change, retention change, export of raw data, approval) require re-authentication within a short window.

### 5.3 L4 to L5: AI request/response

Request (`POST /api/v1/ai/ask`):

```json
{
  "question": "string, 1..1000",
  "as_of": "2026-04-30",
  "top_k": 8,
  "mode": "standard",
  "conversation_id": "uuid or null"
}
```

Response (non-streaming):

```json
{
  "ask_id": 123,
  "mode": "standard",
  "answer": "string",
  "refused": false,
  "partial": false,
  "truncated": false,
  "as_of": "2026-04-30",
  "passages": [
    {
      "citation": "[S1]",
      "doc_id": "uuid",
      "title": "string",
      "section": "16",
      "effective_from": "2017-07-01",
      "effective_to": null,
      "text": "string",
      "score": 0.83
    }
  ],
  "invalid_citations": [],
  "uncited_claims": [],
  "citation_completeness": 0.94,
  "sub_queries": [],
  "prompt_version": "m2-v7",
  "model": "string",
  "timings": {"retrieval_ms": 120, "rerank_ms": 1400, "generation_ms": 10000, "total_ms": 11590},
  "disclaimer": "Information only; not tax advice.",
  "corpus_date": "2026-09-30"
}
```

SSE events (`POST /api/v1/ai/ask/stream`):

| Event | Payload | Ordering |
|---|---|---|
| `passages` | Passage list and corpus date | First, before tokens |
| `token` | Text delta | Zero or more |
| `audit` | Valid/invalid citations, completeness | After final token |
| `done` | Ask id, flags, timings, disclaimer | Last |
| `error` | Problem document with request id | Terminal |

The same refusal, partial, citation and disclaimer fields exist in streaming and non-streaming modes. A stream that ends without `done` is treated as failed by the client, and the partial text is labelled incomplete.

### 5.4 L4 to L6: deterministic request/response

Request (`POST /api/v1/reconciliation/runs`):

```json
{
  "period": "2026-04",
  "gstin": "27AAPFU0939F1ZV",
  "tolerance": "1.00",
  "books_file_id": "uuid",
  "gstr2b_file_id": "uuid",
  "retention": "ephemeral"
}
```

Result contract (stable fields):

```json
{
  "run_id": "uuid",
  "engine_version": "string",
  "period": "2026-04",
  "gstin": "27AAPFU0939F1ZV",
  "tolerance": "1.00",
  "inputs": [{"file_id": "uuid", "sha256": "hex", "rows": 1200}],
  "summary": {
    "books_rows": 1200,
    "twob_rows": 1180,
    "matched": 900,
    "matched_value": "1234567.89",
    "books_value": "2000000.00",
    "twob_value": "1980000.00"
  },
  "tax_by_label": {
    "matched": {"count": 900, "books_value": "...", "twob_value": "...", "difference": "..."},
    "amount_diff": {"count": 40, "...": "..."}
  },
  "draft_3b": {
    "a5_all_other_itc": {"igst": "...", "cgst": "...", "sgst": "...", "cess": "...", "invoice_refs": ["..."]},
    "b1_permanent_reversals": {"...": "..."},
    "b2_temporary_reversals": {"...": "..."},
    "c_net_itc": {"igst": "...", "cgst": "...", "sgst": "...", "cess": "..."},
    "d1_reclaimed": {"...": "..."},
    "d2_ineligible": {"...": "..."},
    "pending_review": {"...": "..."}
  },
  "explanations": [{"label": "amount_diff", "invoice_ref": "...", "text": "...", "reference": "..."}],
  "state": "COMPLETED",
  "created_at": "2026-11-05T10:00:00Z"
}
```

Contract rules:

- Money is a decimal string; `invoice_refs` are stable `row_id:row_id` or entity ids, never raw invoice numbers in URLs.
- `engine_version` and `inputs[].sha256` make the result reproducible.
- `exceptions` are exposed as separate resources in `/api/v1`, not embedded unbounded in the run payload.
- `state` is authoritative; the client never computes it.
- The live `POST /reconcile` response is the compatible subset of this contract but without a persisted run id.

### 5.5 L4/L5 to L7: ingestion contract

Manifest entry:

```json
{
  "doc_type": "act|rule|notification|circular|form|faq",
  "title": "string",
  "source_url": "https://...",
  "issued_on": "date",
  "effective_from": "date",
  "effective_to": "date or null",
  "sha256": "optional expected hash"
}
```

Ingestion job result:

```json
{
  "manifest": "string",
  "started_at": "...",
  "finished_at": "...",
  "added": 3,
  "updated": 1,
  "unchanged": 40,
  "removed": 1,
  "failed": [{"title": "...", "stage": "extract", "error_class": "NoTextLayer"}],
  "status": "COMPLETED|FAILED"
}
```

Rules:

- Ingestion is transactional: all index mutations commit together.
- `failed` is non-empty → the job is not reported as fully successful, even if the transaction committed safe partial changes; the UI shows per-document outcomes.
- A document with a missing effective date on statutory text is rejected at manifest validation.
- The corpus is global; no tenant column is added to statutory reference tables.

### 5.6 L4 to L8: persistence contracts

| Data | Store | Key rules |
|---|---|---|
| Users, memberships, roles | Postgres (PROP) | Unique active membership per user+tenant; last-Owner protection |
| Sessions | Redis or Postgres (PROP) | Server-side revocation, idle and absolute expiry, rotation |
| Tenant financial records | Postgres (PROP) | `tenant_id` non-null, composite FKs, RLS, append-only decisions |
| Documents (customer) | Object storage + metadata row (PROP) | Tenant-prefixed keys, encryption, signed short-lived URLs, retention |
| Reconciliation results | Postgres (PROP) | Immutable after sign-off, versioned, input hashes |
| Audit events | Append-only table (PROP) | No update/delete grants for the app role; hash chain optional |
| Statutory corpus | `documents`, `chunks` (LIVE) | Global, versioned, SHA-256, effective dates |
| Ask telemetry | `ask_logs` (LIVE) | Operational, not user-workspace storage; needs user/tenant scoping |
| Jobs | Redis queue + job history table (PROP) | At-least-once with idempotency keys |
| Exports | Object storage + metadata (PROP) | Expiring signed links, access audited |

### 5.7 L9: operational contracts

| Concern | Contract |
|---|---|
| Request id | Accepted from a trusted gateway or generated; echoed in `x-request-id`; included in logs and problem responses |
| Logging | Structured JSON; no invoice numbers, amounts, PANs, question text or answer text; actor and tenant as opaque ids |
| Metrics | RED metrics per route, queue depth, job duration, dependency latency, refusal rate, citation failure rate |
| Tracing | One trace per request, spans across API → DB → model gateway; no prompt or answer content in span attributes |
| Health | `/health` liveness never touches dependencies; `/ready` checks Postgres, Redis, models and corpus freshness |
| Evaluation | Release gate uses golden set and thresholds in `evals/gates.py`; results stored (PROP) before promotion |
| Backups | Daily full + PITR; restore tested quarterly; tenant-level export available for offboarding (PROP) |

---

## 6. Security architecture

### 6.1 Authentication and session

| Control | Design | Status |
|---|---|---|
| Password hashing | Argon2id with per-user salt and tuned parameters | PROP |
| Session | Server-side session, HttpOnly Secure SameSite cookie, rotation on privilege change | PROP |
| MFA | TOTP with recovery codes; enforceable per organisation | PROP |
| Email verification | Single-use token, 24 h expiry | PROP |
| Password reset | Single-use token, 30 min, revokes sessions | PROP |
| Rate limiting | Per IP and per account on login, reset and ask | PROP |
| Account enumeration | Uniform responses for login and reset | PROP |
| Idle/absolute timeout | 30 min idle / 12 h absolute (configurable within bounds) | PROP |

### 6.2 Authorisation and tenancy

- Role-based access control with the eight organisation roles and a separate Platform Operator identity.
- Every route declares a permission; a centralized dependency enforces it after resolving tenant context.
- Shared-schema tenancy with `tenant_id` on all customer tables and composite foreign keys.
- RLS plus `FORCE ROW LEVEL SECURITY`; the application role is not the table owner and cannot bypass RLS.
- Tenant context is set per transaction from verified identity, never from a request header.
- Cross-tenant reads and writes return `404` to avoid existence disclosure.
- The v3.5 identity-assertion design (HMAC, nonce, window, request hash) is **BLOCKED**. Its defects (D-05, D-06) must be corrected before it can be used, and the tenancy model must be re-audited.

### 6.3 Application security

| Threat | Control |
|---|---|
| SQL injection | Parameterized queries via SQLAlchemy; no string-built SQL |
| XSS | React escaping by default; no `dangerouslySetInnerHTML` for model output; strict CSP |
| CSRF | SameSite cookies plus CSRF token on mutations |
| Clickjacking | `frame-ancestors 'none'`; `X-Frame-Options: DENY` |
| SSRF (ingestion) | Scheme and host allow-list, DNS resolution checks, no redirects to private ranges |
| Upload attacks | Type sniffing, size limits, text-layer validation, no execution, isolated parsing, encrypted-at-rest when persisted |
| Prompt injection via documents | Retrieved text is data, not instructions; system prompt separates instructions from evidence; citations are verified |
| Model data leakage | No customer documents sent to the LLM by design; only statutory passages; gateway egress allow-list |
| Secret exposure | Secrets from environment/secret manager; never in logs, client bundles or error responses |
| Dependency risk | Pinned lockfiles, automated vulnerability scanning, SBOM (PROP) |
| Log injection | Structured fields, length caps, no raw user content |

### 6.4 Data protection

| Data class | Examples | Protection |
|---|---|---|
| Statutory public | Acts, rules, notifications | Integrity via hash; no confidentiality requirement |
| Customer financial | Invoices, amounts, GSTINs | Tenant isolation, encryption at rest, access audit, no raw values in logs or URLs |
| Customer identity | Names, emails, roles | Least privilege, masking in lists for non-admin roles |
| Credentials | Passwords, MFA secrets, API keys | Argon2id / encryption, never readable by the app after creation |
| Telemetry | Questions, answers, passages | Restricted access, retention window, redaction in exports |
| Audit | Decisions, actors, evidence references | Append-only, immutable, long retention |

### 6.5 Privacy of the current reconciliation path

The running `/reconcile` endpoint processes uploads with `SpooledTemporaryFile`: files up to about 1 MB stay in memory, larger files (up to 5 MB) may spool to the host temporary directory. The product must state this exactly. "Zero disk" is not a truthful claim until the deployment mounts a tmpfs and that is verified. The privacy tests assert no raw invoice values in logs; they do not prove filesystem absence.

---

## 7. Failure modes and degradation

| Failure | Impact | Detection | Behaviour |
|---|---|---|---|
| Postgres unavailable | No retrieval, reconciliation, persistence | `/ready` fails; connection errors | `503` with retry; no partial financial writes |
| Redis unavailable | Queue and sessions (if Redis-backed) fail | `/ready` fails | Jobs rejected clearly; sessions fall back only if designed, otherwise sign-in unavailable |
| Model provider unavailable | Answers impossible | `502`; readiness model check | Explicit error, no fabricated answer; deterministic engine unaffected |
| Embedding provider unavailable | Ingestion and retrieval fail | Ingestion stops; readiness fails | Keep prior index; no partial corpus |
| Worker down | Jobs queue indefinitely | Queue depth metric; worker heartbeat | UI shows queued, not "processing"; alert operator |
| Database failover | Brief write errors | Connection errors, retries | Retry idempotent reads; financial writes fail closed |
| Object storage failure | Uploads and exports fail | Signed URL errors | Per-file error; no false success |
| Clock skew | Wrong effective-law dates and session expiry | NTP monitoring | Fail closed on severe skew for auth; display warning for law `as_of` |
| Corpus stale | Answers may be outdated | Freshness from `/ready` | Warning attached to answers; no auto-assertion of currency |

Degradation rule: the deterministic engine and the statutory assistant fail independently. A model outage must not block reconciliation, and a database outage must not produce an answer from cache presented as current.

---

## 8. Scalability and performance

| Dimension | Current measured or configured | Target approach |
|---|---|---|
| CSV size | 5 MB per file; 20,000 rows per file | Keep synchronous limits; move larger runs to the worker with chunked streaming |
| Reconciliation latency | Not measured for 20k rows in this review | Worker job with progress; no user-facing promise until measured |
| Retrieval latency | Historical p95 2.5 s to first word; live 11.59 s total with a local 7B q3 model | Model gateway with timeout; streaming first token; caching of embeddings |
| Concurrent users | Not measured | Stateless API replicas; connection pooling; per-tenant rate limits |
| Vector index | pgvector HNSW | Tune lists/ef; monitor recall; reindex on model change |
| Queue | arq, `max_jobs=10`, `job_timeout=600` | Separate queues per job class; per-tenant fairness; dead-letter handling |
| Reports | None | Async generation with signed download links and expiry |
| Audit growth | None | Partition by month; retention policy; export to cold storage |

No performance figure may be published in the product unless measured in the same environment and labelled with its conditions.

---

## 9. Observability and evaluation

### 9.1 Signals

| Signal | Implementation | Status |
|---|---|---|
| Request logs | Structured JSON with request id, route, status, duration, actor id, tenant id | LIVE (without actor/tenant) |
| Request id propagation | Middleware accepts trusted inbound id or generates one | LIVE |
| Health and readiness | `/health`, `/ready` with dependency checks | LIVE |
| Business metrics | Refusal rate, citation failure rate, thumbs-down, match ratio, exception aging | CLI only (PROP API) |
| Queue metrics | Depth, age, failures | PROP |
| Traces | API → DB → model gateway spans | PROP |
| Audit | Domain decisions and security events | ABSENT (only `ask_logs`) |
| Evaluation | Golden set, gates, optional judge | LIVE via CLI; no stored UI |

### 9.2 Release gates

The existing gate thresholds in `evals/gates.py` are the starting point. A release must not advance the corpus or the prompt version if the gate fails. The UI may show gate results only from a stored run; it may not display a green state by default.

### 9.3 Logging redaction rules

Never log: invoice numbers, amounts, supplier names, PAN, GSTIN beyond an opaque reference, question text, answer text, passage text, file contents, tokens, secrets. Log instead: counts, labels, durations, error classes, opaque ids, request id. The privacy test `test_zero_raw_invoice_logging` already enforces the reconciliation subset.

---

## 10. Current-to-target gap

| Layer | Exists | Missing for 2.0 | Blocking dependency |
|---|---|---|---|
| L1 | Static four-tab UI | SPA, router, shell, 57 pages, design system, states | Auth for any `/app` surface |
| L2 | FastAPI headers, request id, 5 MB limits | Gateway, WAF, rate limiting, CSP, TLS termination | Deployment choice |
| L3 | None | Users, sessions, MFA, roles, tenancy | v3.5 corrections + re-audit |
| L4 | Five routers, unauthenticated | Domain APIs, authorization dependency, problem envelope, versioning | L3 |
| L5 | Full single-turn pipeline, streaming, citations | Trace API, history scoping, saved research, inspector | Auth + storage |
| L6 | Full deterministic engine, ephemeral | Persistence, exception decisions, run versioning, job execution | Data model |
| L7 | Manifest ingest, embeddings, HNSW | Ingestion API, job history, coverage, publish gate | Data model + queue |
| L8 | Three tables | Tenant schema, documents, runs, drafts, approvals, audit, exports | v3.5 corrections |
| L9 | Health, CLI eval, worker | Metrics, traces, stored evals, backups, CI/CD | Platform work |

### 10.1 Architecture decision records referenced by this document

| ADR | Subject | Implication |
|---|---|---|
| Existing ADR 0005 | Vector retrieval default; hybrid opt-in | Do not silently switch retrieval mode |
| Existing ADR 0009 | Model/prompt choices and citation accuracy | Prompt version is pinned and observable |
| Existing ADR 0012 | Ask-log retention | Retention copy must match the implemented policy |
| Existing ADR 0023 | Tax-type check marked unverified | Invoice checker must not claim rate validation |
| Proposed D-01 | React/TS SPA at `/app`, retain `/ui` | Two surfaces during migration |
| Proposed D-02 | OIDC-compatible session auth | No token in local storage |
| Proposed D-03 | Shared-schema tenancy with RLS | Blocked pending v3.5 correction and re-audit |
| Proposed D-04 | Persistence opt-in | Document workspace depends on organisation policy |
| Proposed D-05 | Sequential four-eyes | Workflow F depends on corrected state machine |
| Proposed D-06 | Export-only, no filing | No filing route or button |

---

## 11. Architecture acceptance criteria

1. No request reaches a domain service without a resolved identity and tenant context.
2. Cross-tenant access returns `404` for reads and writes, proven by test.
3. Engine B produces identical output for identical inputs and tolerance.
4. Engine A never returns an answer without a citation audit result or an explicit refusal.
5. The API never logs raw financial or question content.
6. A model outage leaves reconciliation fully functional.
7. A failed ingestion transaction leaves the previous corpus queryable.
8. Every financial state transition is transactional and audited.
9. Every exported draft carries the not-filed marker and provenance.
10. The system can restore a backup and reproduce a signed-off run from its input hashes.
11. No layer bypasses the gateway or the authorisation dependency.
12. The deployment can state, in writing, whether uploads touch disk in that environment.

None of these criteria is claimed as met today.

---

*End of system architecture. The target architecture depends on identity, tenancy and persistence that do not exist in the current codebase; v3.5 remains a blocked proposal.*
