# GST Copilot 2.0 — Product Blueprint

| Field | Value |
|---|---|
| Document state | DESIGN DELIVERABLE — no application, schema or migration change is authorised by this document |
| Prepared | 2026-11-05 |
| Repository | `gst-copilot` @ `5e1e0e6` plus uncommitted working-tree changes |
| Baseline documents | v3.4 (469,217 bytes, byte-for-byte preserved) and v3.5 PROPOSED (567,550 bytes) |
| v3.5 audit state | G1 independent static review returned **FAIL** (critical defects D-01…D-04). v3.5 is a proposal, not an approved or verified implementation baseline. |
| Verification basis | 339 non-integration tests passed on 2026-11-05 (`EMBEDDING_PROVIDER=fake RERANKER=fake`); 8 DB integration tests deselected under the "no SQL execution" constraint; `/ask`, `/reconcile`, `/check-invoice` exercised live through the served UI on 2026-11-05. No claim of production readiness is made. |

---

## 1. Product definition

**GST Copilot 2.0** is an enterprise GST intelligence platform for Indian chartered accountants, finance teams, GST practitioners and compliance departments. It combines two deliberately separate engines:

- **Engine A — Statutory Intelligence (probabilistic, evidence-bound).** Answers GST law questions from indexed primary sources, with section-level citations, date-aware retrieval and explicit abstention.
- **Engine B — Deterministic Financial Intelligence (arithmetic, reproducible).** Extracts invoice fields, validates GSTINs, reconciles purchase registers against GSTR-2B, classifies ten mismatch categories, and drafts GSTR-3B Table 4 from reconciliation output.
- **Governance Layer.** Evidence verification, tenant isolation, authorisation, human review, four-eyes approval and audit trails around both engines.

The product must never present model output as financial arithmetic, never present a draft as a filed return, and never present an unverified statutory rule as settled law.

### 1.1 Product category

Premium enterprise fintech + regulatory intelligence. The experience should read as a controlled financial operations system, not a chatbot with finance themes and not a generic admin template.

### 1.2 Non-negotiable axioms

| ID | Axiom | Consequence for every screen |
|---|---|---|
| AX-1 | The LLM never computes money. | Every monetary figure shown as authoritative must originate in `Decimal` arithmetic in Engine B and expose its calculation trace. |
| AX-2 | Legal answers without sources are refusals. | The AI surface must show passages, citation coverage and abstention state; unsupported text is never styled as verified. |
| AX-3 | Draft is not filed. | GSTR-3B screens, exports and PDFs carry a persistent "DRAFT — NOT FILED" marker. No filing action exists without a verified integration and explicit authorisation. |
| AX-4 | Tenant data is isolated by the server, not by the browser. | Hiding a sidebar item is not authorisation. Every endpoint enforces tenant + role server-side. |
| AX-5 | Human authority is explicit. | Sign-off and approval are separate steps by different active members; approval cannot be inferred from a match. |
| AX-6 | Evidence is immutable after a decision. | Extracted candidates, correction history and approval decisions are append-only or freeze-protected once signed. |
| AX-7 | No invented data. | Missing backend capability renders a labelled "Unavailable — backend not implemented" state, never sample financial or legal data. |

---

## 2. Personas and jobs

| Persona | Primary jobs | Success signal | Current product coverage |
|---|---|---|---|
| Organisation Owner | Owns billing, tenancy and risk; appoints approvers | Governance configured, no unauthorised approvals | Not implemented (no auth/tenancy) |
| Organisation Administrator | Manages users, roles, GSTINs, integrations, retention | Correct access at scale, auditable changes | Not implemented |
| Finance Manager | Owns period close, ITC position and return review | Reconciliation explained, exceptions closed | Partial (ephemeral reconciliation only) |
| GST Practitioner | Researches law, prepares positions, drafts replies | Cited answer with effective date and source | Implemented for single-turn Q&A |
| Accountant | Uploads registers, corrects extracted fields, prepares drafts | Clean data, low rework | Partial (CSV + single PDF check) |
| Reviewer | Reviews exceptions and evidence, signs off | Every exception has a decision and reason | Not implemented |
| Approver | Four-eyes approval of returns and reversals | Separation of duties evidenced | Not implemented |
| Read-only Auditor | Inspects history, evidence and decisions | Complete, immutable trail | Partial (ask logs only) |
| Platform Operator | Runs ingestion, models, evaluation and health | Fresh corpus, passing gates, no incidents | Partial (CLI + `/ready` only) |

**Role profiles are PROPOSED** until verified against an implemented authorisation model. Today there is no authentication on any endpoint (`src/gst_copilot/api/*.py`), so no role claim can be made about the running system.

---

## 3. Engine boundaries

| Capability | Engine A (Statutory RAG) | Engine B (Deterministic) | Governance |
|---|---|---|---|
| Question answering | Retrieve, cite, generate or abstain | — | Citation audit, refusal flags, ask log |
| Invoice field extraction | — | Regex/PyPDF extraction, GSTIN checksum | Field confidence and human correction (PROPOSED) |
| ITC reconciliation | — | 5-pass matcher, 10 labels, tolerance | Exception explanation, review queue (PROPOSED) |
| GSTR-3B Table 4 | — | Circular 170 classification, `Decimal` totals | Draft marker, validation, approval (PROPOSED) |
| Legal corpus | Manifest ingest, version/effective dates, retrieval | — | Freshness check, evaluation gates |
| Knowledge of rates | Not asserted | Not asserted | Rates remain `LEGAL_VERIFICATION_PENDING`; no rate table is shipped |

The engines share no state. Engine A may never write to a reconciliation result; Engine B may never call the LLM for a number.

---

## 4. Capability inventory

Status vocabulary (fixed for this programme):

| Code | Meaning |
|---|---|
| IAV | Implemented and verified — code exists, automated tests pass, and (where an endpoint) the behaviour was exercised at runtime on 2026-11-05 |
| INV | Implemented but not verified — code exists; no dedicated automated evidence in this review |
| PI | Partially implemented — a working subset exists; material scope is missing |
| UIO | UI only — presentation exists without a functioning backend |
| BEO | Backend only — no user-facing surface |
| PROP | Proposed — design or document only; no executable artefact |
| BLOCKED | Blocked by architecture or security — cannot proceed until a named defect/decision is resolved |
| NI | Not implemented |

### 4.1 Statutory intelligence

| ID | Capability | Status | Evidence / gap |
|---|---|---|---|
| A-01 | Single-question statutory Q&A | IAV | `POST /ask` (`api/ask.py:87`); live answer 2026-11-05 |
| A-02 | Streaming answer with passages first | IAV | `POST /ask/stream` (`api/ask.py:204`); lived in UI; `tests/test_streaming.py` |
| A-03 | Three-layer citation verification | IAV | `rag/citations.py`; citation tags rendered in UI; `tests/test_citations.py` |
| A-04 | Refusal and partial-answer detection | IAV | `rag/prompt.py` refusal logic; `tests/test_safety.py` |
| A-05 | Multi-hop query decomposition and fusion | IAV | `rag/multihop.py`; `tests/test_multihop.py` |
| A-06 | Date-aware retrieval (`as_of`) | IAV | `rag/retriever.py:47-62`; `tests/test_date_retrieval.py` |
| A-07 | Hybrid FTS + vector + RRF (opt-in) | IAV | `rag/retriever.py:112-164`; default remains vector (ADR 0005) |
| A-08 | Cross-encoder reranking | IAV | `rag/rerank.py`; `tests/test_rerank_units.py` |
| A-09 | Glossary query expansion | IAV | `rag/glossary.py`; `tests/test_glossary_units.py` |
| A-10 | Whole-section context expansion | IAV | `rag/expand.py`; `tests/test_expand_units.py` |
| A-11 | Ask logging and thumbs feedback | IAV | `ask_logs` table; `POST /feedback` (`api/feedback.py:25`); `tests/test_rag_units.py` |
| A-12 | Usage/observability report | IAV | `python -m gst_copilot.observe`; `observe/report.py` |
| A-13 | Golden-set evaluation CLI + gates | IAV | `python -m gst_copilot.evals`; `evals/gates.py`; `tests/test_eval_gates.py` |
| A-14 | LLM-as-judge evaluation | INV | `evals/judge.py`; `tests/test_judge_units.py` exercises units, not a live judge run |
| A-15 | Conversation history / saved research / citation explorer UI | NI | No persistence or screens; `ask_logs` is operational telemetry, not a user workspace |
| A-16 | Retrieval inspection UI | NI | CLI/eval only (`BEO`) |
| A-17 | Corpus management UI / ingestion API | NI | Ingest is CLI-only (`python -m gst_copilot.ingest`) and arq `ingest` job |
| A-18 | Legal version comparison and superseded-document view | NI | `documents` stores `effective_from/to`; no version lineage or UI |

### 4.2 Deterministic financial intelligence

| ID | Capability | Status | Evidence / gap |
|---|---|---|---|
| B-01 | Purchase register / GSTR-2B CSV parsing | IAV | `recon/csvio.py`; live `POST /reconcile` 2026-11-05 |
| B-02 | In-memory processing and size/row caps | PI | `api/reconcile.py:97-117`; ≤1 MB RAM, 1–5 MB spools to OS temp (`SpooledTemporaryFile`), so "zero disk" depends on deployment tmpfs |
| B-03 | Ten-category reconciliation labels | IAV | `recon/models.py:12-35`; UI breakdown live |
| B-04 | Five-pass deterministic matcher | IAV | `recon/matcher.py:90-170`; `tests/test_recon_matcher.py` |
| B-05 | Duplicate detection | PI | Within one upload only (`duplicate_in_books`); no cross-batch dedupe |
| B-06 | GSTIN format + mod-36 check character | IAV | `recon/gstin.py`; `tests/test_gstin_provenance.py` |
| B-07 | Mismatch explanations with citations | IAV | `recon/explain.py`; rendered in UI |
| B-08 | Draft GSTR-3B Table 4 (4(A)(5), 4(B)(1), 4(B)(2), 4(C), 4(D)(1), 4(D)(2)) | IAV | `recon/gstr3b.py:82`; live UI output; `tests/test_gstr3b_draft.py`, `tests/test_gstr3b_scenarios.py` |
| B-09 | Reconciliation CSV export | IAV | `format=csv` on `/reconcile`; `tests/test_reconcile_api.py` |
| B-10 | Single-invoice manual checker | IAV | `POST /check-invoice` (`api/check_invoice.py:55`); live |
| B-11 | Single PDF invoice text extraction + check | IAV | `POST /check-invoice/upload`; `invoice/extract.py`; live path exercised in tests |
| B-12 | OCR for scanned invoices | NI | PyPDF text layer only; no OCR dependency |
| B-13 | Bulk document upload and processing queue | NI | No storage, queue job, or screen |
| B-14 | Document classification and extraction review | NI | No document record model in code |
| B-15 | Field-level confidence routing | NI | No confidence model or thresholds in code; thresholds must come from approved config, never invented in UI |
| B-16 | Outward supplies / GSTR-3B Table 3.1–3.2 | NI | Explicitly outside current `/reconcile` scope (`api/reconcile.py:64-79`) |
| B-17 | Reverse-charge inward supplies (4(A)(3)) | NI | Same |
| B-18 | Interest / late fee (Table 5.1) | NI | Same; no arbitrary interest formula permitted |
| B-19 | Per-GSTIN / multi-entity support | NI | No entity model |
| B-20 | Persisted reconciliation runs, results and history | NI | Every request is ephemeral |
| B-21 | Background reconciliation jobs | PI | arq worker exists but only registers `ping` and `ingest` (`worker.py:47-55`) |
| B-22 | Customs / BoE / SWS intelligence (v3.5) | BLOCKED | Design only; G1 critical defects D-01, D-02, D-07; `LEGAL_VERIFICATION_PENDING` |
| B-23 | Return filing / GST portal integration | NI | Deliberately absent; filing requires verified integration + authorisation |

### 4.3 Governance, identity and platform

| ID | Capability | Status | Evidence / gap |
|---|---|---|---|
| G-01 | Request IDs and structured JSON logs | IAV | `api/main.py:112-146`; `tests/test_tenant_privacy.py` |
| G-02 | Security headers and CORS | PI | Headers set (`api/main.py:128-131`); default CORS `*` (`config.py:30`) must be tightened for production |
| G-03 | Health and readiness with dependency checks | IAV | `/health`, `/ready`; live 2026-11-05; `tests/test_health.py` |
| G-04 | Warm-up and model readiness | IAV | `api/warmup.py`; `tests/test_warmup.py` |
| G-05 | Authentication and sessions | NI | Every endpoint is unauthenticated |
| G-06 | User / role / permission model | NI | No tables or code |
| G-07 | Organisations, memberships and tenant context | NI | No tables or code |
| G-08 | Row-level security and tenant-safe foreign keys | PROP | v3.5 proposal; **G1 FAIL** D-01…D-04; not implemented |
| G-09 | Identity assertions (HMAC, nonce, window, request hash) | PROP | v3.5; G1 high defects D-05, D-06 |
| G-10 | Four-eyes sign-off and approval | PROP | v3.5; G1 critical D-04 makes the recovery path unreachable |
| G-11 | Duplicate-review freeze/transition workflow | PROP | v3.5; G1 D-04 / TEST-DB-74 inconsistency |
| G-12 | Field candidate verification and corrections | PROP | v3.5 tables; not implemented |
| G-13 | Immutable domain audit log | NI | Only `ask_logs` exists; no domain audit trail |
| G-14 | Notifications / approval inbox | NI | No model, queue or UI |
| G-15 | Data retention and deletion policy | NI | Not implemented; ask-log retention is described in ADR 0012 only |
| G-16 | Integrations (GSTN validation, ERP, email) | NI | None |
| G-17 | MFA / SSO | NI | None |
| G-18 | Multi-tenant persistence | NI | `documents`, `chunks`, `ask_logs` have no tenant column |

### 4.4 Current verified surface (baseline for all design work)

Endpoints actually served (`api/main.py:58-76`):

| Method | Path | Purpose | Auth today |
|---|---|---|---|
| GET | `/health` | Liveness | None |
| GET | `/ready` | Readiness (Postgres, Redis, models, corpus freshness) | None |
| POST | `/ask` | Statutory Q&A | None |
| POST | `/ask/stream` | SSE answer | None |
| POST | `/feedback` | Thumbs up/down on an ask | None |
| POST | `/reconcile` | Two CSV uploads → reconciliation + Table 4 draft | None |
| POST | `/check-invoice` | Manual invoice validation | None |
| POST | `/check-invoice/upload` | PDF invoice validation | None |
| GET | `/ui`, `/` | Static 4-tab UI | None |

Database tables actually migrated: `documents`, `chunks`, `ask_logs` (migrations `0001`–`0005`).

UI actually served: one static page with four tabs — Ask Law, Reconcile ITC, Check Invoice, Architecture & Audit (`ui/index.html:98-128`). No router, no login, no navigation shell.

---

## 5. Product scope

### In scope for the 2.0 design programme

1. Public site, registration, email verification, login, password reset, organisation onboarding.
2. Authenticated application shell: sidebar, navbar, global search, period selector, notifications, profile.
3. The ten navigation groups and every page named in `GST_COPILOT_PAGE_AND_NAVIGATION_MAP.md`, each with an honest implementation status.
4. Persisted document workspace, invoice management and review queue (backend prerequisites named).
5. Persisted reconciliation runs, exception management and history.
6. ITC eligibility, reversal analysis and GSTR-3B preparation (draft only).
7. Reports and exports derived from persisted runs.
8. Knowledge base administration and retrieval inspection.
9. Governance: approval centre, audit logs, evidence verification, AI decision trace.
10. Administration: organisation, GSTINs, users, roles, integrations, retention, security.
11. System intelligence: dual-engine monitoring, evaluation, model configuration, health.

### Out of scope (explicit)

| Item | Reason |
|---|---|
| Filing GSTR returns with GSTN/CBIC | No verified integration; prohibited by AX-3 |
| Income tax, TDS, customs operations | Separate statutory domains; only customs valuation is designed (PROP/BLOCKED) in v3.5 |
| Invented tax rates or legal interpretations | Rates remain `LEGAL_VERIFICATION_PENDING`; no rate table is shipped |
| OCR / scanned-document intelligence | Not implemented; proposed as a separate phase |
| AI-computed financial figures | Prohibited by AX-1 |
| Browser-side tenancy enforcement | Prohibited by AX-4 |
| Production-readiness or certification claims | v3.5 G1 FAIL; no runtime security proof |

---

## 6. Decisions log (design-level, awaiting approval)

| ID | Decision | Recommendation | Trade-off | Status |
|---|---|---|---|---|
| D-01 | Frontend stack | Keep the current vanilla static UI working; build the authenticated application as a Vite + React + TypeScript SPA served at `/app`, with `/ui` retained until parity | Two surfaces temporarily; build tooling and CI added | PROPOSED — needs approval |
| D-02 | Auth model | OIDC-compatible session auth (Argon2id, httpOnly SameSite cookies, CSRF, TOTP MFA, email verification), server-side sessions with rotation | More backend work than JWT-in-localStorage; safer | PROPOSED |
| D-03 | Tenancy | Shared schema with `tenant_id` everywhere, composite tenant-safe FKs, RLS + FORCE RLS, non-bypass app role, GUC context; replicate v3.5 identity assertions only after D-01…D-04 defects are corrected | Highest security; highest implementation cost | BLOCKED pending v3.5 corrections + re-audit |
| D-04 | Persistence of financial documents | Default remains ephemeral until retention policy, encryption, and tenancy are approved; persistence is opt-in per organisation | Limits document workspace in early phases | PROPOSED |
| D-05 | Approval model | Sequential four-eyes: preparer ≠ reviewer ≠ approver; immutable decision evidence; no self-approval | Slower close; required for auditability | PROPOSED |
| D-06 | Filing | Export-only; integrations labelled PROPOSED; no filing button | Users still file on the portal | ACCEPTED CONSTRAINT |
| D-07 | AI behaviour | Evidence-first, abstain on insufficient support, target/section citations verified, prompt version pinned, evaluation gates block release | Some questions return "insufficient evidence" | ACCEPTED CONSTRAINT |
| D-08 | Document extraction | Heuristic extraction only for digital PDFs; OCR and confidence routing are separate, later, labelled phases | No scanned-invoice support initially | PROPOSED |
| D-09 | Backend API style | Version proposed user-facing APIs under `/api/v1`; keep existing unversioned operational endpoints (`/ask`, `/reconcile`, `/check-invoice`, `/health`, `/ready`) for compatibility | Two surfaces during migration | PROPOSED |
| D-10 | Scope discipline | GST only; TDS/income tax stays in the future roadmap, not this release | Narrower product | ACCEPTED CONSTRAINT |

---

## 7. Success measures

Only measured values are stated as facts. Targets are programme targets, not achievements.

| Measure | Current measured value | Source | 2.0 target (proposed) |
|---|---|---|---|
| Retrieval section_hit@5 | 0.786 (golden v2, 33 questions) | README results table | ≥ 0.85 |
| Citation section accuracy | 0.74 with 3B model | README, ADR 0009 | ≥ 0.95 |
| Correct refusal on unanswerable | 1.00 | README | ≥ 0.90 |
| Time to first word (p95, streaming) | 2.5 s (historical) | README | ≤ 5 s |
| Full answer (p95) | 7.6 s (historical) | README | ≤ 5 s |
| Live run 2026-11-05 | `/ask` 11.59 s total (10.0 s generation, 1.4 s rerank) with 7B q3 on a local host | API logs | — |
| Non-integration tests | 339 passed, 8 deselected | 2026-11-05 run | Keep green; add contract/UI suites |
| User-visible fabricated values | 0 | Code and UI inspection | 0 |

No uptime, customer, accuracy, or performance figure may be displayed in the product unless it is computed from live data or carries an explicit "historical measurement" label.

---

## 8. Risks

| Risk | Impact | Mitigation |
|---|---|---|
| Building screens before backend/auth/tenancy exist | Attractive but non-functional product; false readiness | Phase gates in the implementation plan; "Unavailable" states; no mock financial data |
| v3.5 defects leaking into implementation | Security and approval bypass | Treat v3.5 as BLOCKED; correct D-01…D-04 and re-audit before any tenancy work |
| Vanilla → React migration breaking the working UI | Regression of live capabilities | Keep `/ui` until `/app` reaches parity; contract tests on existing endpoints |
| LLM output being read as legal advice | Regulatory and trust risk | Disclaimers, citations, abstention, no "verified" styling |
| Ephemeral demo mistaken for persisted workspace | Data-loss expectations | Explicit "not stored" messaging; persistence is a separate phase |
| PDF spooling beyond 1 MB | Privacy claim drift | Deployment tmpfs requirement and honest copy |

---

## 9. Deliverables and traceability

| # | Document | Purpose |
|---|---|---|
| 1 | `GST_COPILOT_PRODUCT_BLUEPRINT.md` | This document: vision, axioms, personas, inventory, scope, decisions |
| 2 | `GST_COPILOT_COMPLETE_UI_UX_SPECIFICATION.md` | Shell, templates, interaction, states, accessibility |
| 3 | `GST_COPILOT_USER_JOURNEY.md` | Public → onboarding → auth → application journeys |
| 4 | `GST_COPILOT_PAGE_AND_NAVIGATION_MAP.md` | Ten navigation groups, routes, page specs, role visibility |
| 5 | `GST_COPILOT_FEATURE_WORKFLOWS.md` | End-to-end workflows, state machines, approvals, retries |
| 6 | `GST_COPILOT_SYSTEM_ARCHITECTURE.md` | Nine layers, boundaries, security, observability |
| 7 | `GST_COPILOT_API_AND_DATA_MAPPING.md` | Existing and PROPOSED contracts, entities, authz, audit |
| 8 | `GST_COPILOT_DESIGN_SYSTEM.md` | Tokens and components |
| 9 | `GST_COPILOT_MERMAID_FLOWCHARTS.md` | Twenty validated diagrams |
| 10 | `GST_COPILOT_FRONTEND_IMPLEMENTATION_PLAN.md` | Gap analysis, phased sequence, test strategy, approval gate |

**No implementation stage may start from this blueprint alone.** Stage 9 begins only after the user reviews the page inventory and approves a phase in the implementation plan.

---

## 10. Document precedence

When documents disagree:

1. Runtime code and executed tests win over any document.
2. v3.4 is preserved and authoritative for the pre-2.0 design baseline.
3. v3.5 is a proposal with a failed G1; it may constrain design but may not be cited as implemented or verified.
4. The older root documents (`GST_COPILOT_2_0_ARCHITECTURE.md`, `GST_COPILOT_PRODUCT_ARCHITECTURE.md`, `GST_COPILOT_2_0_TECHNICAL_IMPLEMENTATION_BLUEPRINT.md`) contain stale claims (test counts 295/314/337, an outdated GSTIN algorithm claim, an "Approved for Implementation" status that conflicts with the repository HOLD). This blueprint supersedes their status claims; their proposed content is treated as input only.
