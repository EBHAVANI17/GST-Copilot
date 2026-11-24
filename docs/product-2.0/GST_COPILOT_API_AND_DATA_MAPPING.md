# GST Copilot 2.0 — API and Data Mapping

| Field | Value |
|---|---|
| Document state | DESIGN DELIVERABLE — the live surface is listed exactly; everything else is PROPOSED and unimplemented |
| Prepared | 2026-11-05 |
| Live API | `GET /health`, `GET /ready`, `POST /ask`, `POST /ask/stream`, `POST /feedback`, `POST /reconcile`, `POST /check-invoice`, `POST /check-invoice/upload`, static `GET /`, `GET /ui` |
| Live tables | `documents`, `chunks`, `ask_logs` (migrations 0001–0005) |
| Missing foundations | Users, organisations, memberships, sessions, roles, GSTIN registry, documents (customer), runs, exceptions, drafts, approvals, audit, exports, jobs history |
| Authority | v3.5 DDL is a blocked proposal; no table or column in this document may be created from the design alone |

Status codes: **LIVE**, **PARTIAL**, **PROP**, **BLOCKED**, **NONE**.

---

## 1. API surface

### 1.1 Verified live endpoints

| Method | Path | Request | Response | Auth | Notes |
|---|---|---|---|---|---|
| GET | `/health` | — | `{status, version}` | None | Liveness only; never touches dependencies |
| GET | `/ready` | — | `{status, corpus_date, corpus_freshness_days, checks{postgres,redis,models}}` | None | `503` when any check fails; checks run concurrently with timeout |
| POST | `/ask` | `{question, top_k?, as_of?}` | Answer object with passages, citations, flags, timings, disclaimer | None | 1,000-character question limit; refusal/partial possible |
| POST | `/ask/stream` | Same as `/ask` | SSE: passages, tokens, audit, done | None | Header ordering matters; stream ends with `done` |
| POST | `/feedback` | `{ask_id, rating: 1|-1, note?}` | `{ok: true}` or `404` | None | Attaches to a real `ask_logs` row |
| POST | `/reconcile` | multipart `purchase_register`, `gstr2b`; query `tolerance`, `format=json|csv` | Reconciliation result with `summary`, `tax_by_label`, `explanations`, `draft_3b`, optional `pending_review` | None | Ephemeral; 5 MB/file; 20,000 rows; no run id |
| POST | `/check-invoice` | Invoice fields as JSON | `{checks[], unverified_rules[], disclaimer}` | None | Format and arithmetic only; tax rates not checked |
| POST | `/check-invoice/upload` | multipart PDF | Same checks plus extracted fields | None | Text layer only; 5 MB; no OCR |
| GET | `/` | — | `307` to `/ui` | None | Becomes public landing in target |
| GET | `/ui` | — | Static HTML/CSS/JS | None | Retained until `/app` parity |

Observed response fields for `/ask` (from the live contract): `mode`, `answer`, `refused`, `partial`, `truncated`, `passages`, `invalid_citations`, `prompt_version`, `model`, `timings`, `disclaimer`, `as_of`, `sub_queries`, `citation_completeness`, `uncited_claims`, plus an ask identifier used by `/feedback`.

Observed `/reconcile` fields: `summary`, `tax_by_label` (ten labels), `explanations`, `draft_3b` with `a5_all_other_itc`, `b1_permanent_reversals`, `b2_temporary_reversals`, `c_net_itc`, `d1_reclaimed`, `d2_ineligible`, optional `pending_review`.

### 1.2 Live endpoint limitations that shape 2.0

| Limitation | Consequence | Required correction |
|---|---|---|
| No authentication | Every endpoint is open; no tenant claim is possible | L3 identity gate before any `/api/v1` exposure |
| No user/tenant on `ask_logs` | History and traces cannot be scoped | Add `tenant_id`/`user_id` via a new migration after tenancy approval |
| No run id | Results cannot be revisited or approved | Persist run, inputs and version |
| No document record | Extraction and review cannot be tracked | Add document model and object storage |
| No role model | Every action is available to every caller | RBAC dependency on each route |
| CORS `*` | Any origin can call the API | Restrict to approved origins |
| Upload spooling | Files > 1 MB may touch host temp | tmpfs requirement and honest copy |
| No filing | Drafts cannot be filed | Keep export-only; no button |

### 1.3 Proposed API conventions

- Domain endpoints live under `/api/v1`; operational endpoints (`/health`, `/ready`) remain unversioned.
- Legacy endpoints remain during migration; they are not the contract for the new SPA.
- Auth: session cookie plus CSRF header; no bearer token in browser storage.
- Errors: `application/problem+json` with `request_id` and field-level `errors`.
- Pagination: cursor-based.
- Money: decimal strings.
- Mutations: `Idempotency-Key` required for upload, run, submit, approve and export.
- Concurrency: `If-Match` or an explicit `version` field on every mutable financial resource.
- Permission required is declared per route and enforced by a shared dependency.

### 1.4 Proposed endpoint catalogue by domain

#### Identity, session and onboarding

| Method | Path | Purpose | Permission | Status |
|---|---|---|---|---|
| POST | `/api/v1/auth/register` | Create account | Public | PROP |
| POST | `/api/v1/auth/login` | Authenticate | Public, rate-limited | PROP |
| POST | `/api/v1/auth/logout` | Revoke session | Authenticated | PROP |
| POST | `/api/v1/auth/mfa/challenge` | Complete MFA | Public challenge | PROP |
| POST | `/api/v1/auth/mfa/enrol` | Enrol TOTP | Authenticated | PROP |
| POST | `/api/v1/auth/password/forgot` | Request reset | Public, rate-limited | PROP |
| POST | `/api/v1/auth/password/reset` | Consume token | Public | PROP |
| GET | `/api/v1/auth/session` | Current identity and permissions | Authenticated | PROP |
| GET | `/api/v1/onboarding` | Onboarding state | Authenticated | PROP |
| PATCH | `/api/v1/onboarding/:step` | Save step | Authenticated | PROP |
| POST | `/api/v1/onboarding/complete` | Create organisation | Authenticated | PROP |
| GET/POST | `/api/v1/invitations` | List/create invitations | `admin.users` | PROP |
| POST | `/api/v1/invitations/:token/accept` | Accept invitation | Public token | PROP |

#### Overview, tasks and activity

| Method | Path | Purpose | Permission | Status |
|---|---|---|---|---|
| GET | `/api/v1/overview` | Aggregates for the period | `overview.read` | PROP |
| GET | `/api/v1/tasks` | Assigned work | `tasks.read` | PROP |
| PATCH | `/api/v1/tasks/:id` | Reassign/complete | `tasks.write` | PROP |
| GET | `/api/v1/activity` | Filtered event stream | `overview.read` | PROP |

#### AI

| Method | Path | Purpose | Permission | Status |
|---|---|---|---|---|
| POST | `/api/v1/ai/ask` | Non-streaming answer | `ai.ask` | PROP (wraps LIVE `/ask`) |
| POST | `/api/v1/ai/ask/stream` | SSE answer | `ai.ask` | PROP (wraps LIVE `/ask/stream`) |
| POST | `/api/v1/ai/feedback` | Feedback | `ai.ask` | PROP (wraps LIVE `/feedback`) |
| GET | `/api/v1/ai/history` | Scoped history | `ai.history.read` | PROP |
| GET | `/api/v1/ai/history/:askId` | One answer | `ai.history.read` | PROP |
| GET/POST | `/api/v1/ai/saved` | Saved answers | `ai.saved.write` | PROP |
| GET/POST/DELETE | `/api/v1/ai/folders` | Folders | `ai.saved.write` | PROP |
| GET | `/api/v1/ai/citations` | Citation explorer | `ai.history.read` | PROP |
| GET | `/api/v1/ai/traces/:askId` | Decision trace | `trace.read` | PROP |
| GET | `/api/v1/quality/summary` | Refusal/citation/feedback metrics | `ai.quality.read` | PROP |

#### Documents

| Method | Path | Purpose | Permission | Status |
|---|---|---|---|---|
| GET | `/api/v1/documents` | List/filter | `documents.read` | PROP |
| POST | `/api/v1/documents` | Upload (multipart, idempotent) | `documents.upload` | PROP |
| GET | `/api/v1/documents/:id` | Detail | `documents.read` | PROP |
| GET | `/api/v1/documents/:id/file` | Signed short-lived URL | `documents.read` | PROP |
| POST | `/api/v1/documents/:id/extract` | Queue extraction | `documents.upload` | PROP |
| PATCH | `/api/v1/documents/:id/fields` | Correct fields | `documents.review` | PROP |
| POST | `/api/v1/documents/:id/approve` | Approve snapshot | `documents.review` | PROP |
| POST | `/api/v1/documents/:id/reject` | Reject with reason | `documents.review` | PROP |
| GET | `/api/v1/documents/review-queue` | Review queue | `documents.review` | PROP |
| GET | `/api/v1/documents/processing` | Queue states | `documents.read` | PROP |

#### Reconciliation

| Method | Path | Purpose | Permission | Status |
|---|---|---|---|---|
| GET | `/api/v1/reconciliation/runs` | Run list | `recon.read` | PROP |
| POST | `/api/v1/reconciliation/runs` | Start run | `recon.run` | PROP |
| GET | `/api/v1/reconciliation/runs/:id` | Summary | `recon.read` | PROP |
| GET | `/api/v1/reconciliation/runs/:id/pairs` | Matching results | `recon.read` | PROP |
| GET | `/api/v1/reconciliation/runs/:id/itc` | ITC position | `recon.read` | PROP |
| GET | `/api/v1/reconciliation/runs/:id/exceptions` | Exception list | `recon.read` | PROP |
| GET | `/api/v1/exceptions/:id` | Exception detail | `recon.read` | PROP |
| POST | `/api/v1/exceptions/:id/decisions` | Resolve/hold/dispute | `recon.review` | PROP |
| POST | `/api/v1/exceptions/bulk` | Bulk assign/resolve | `recon.review` | PROP |
| GET | `/api/v1/reconciliation/runs/:id/readiness` | Sign-off readiness | `recon.read` | PROP |
| POST | `/api/v1/reconciliation/runs/:id/signoff` | Reviewer sign-off | `recon.signoff` | PROP, BLOCKED by four-eyes correction |
| POST | `/api/v1/reconciliation/runs/:id/supersede` | New version | `recon.signoff` | PROP |
| POST | `/api/v1/reconciliation/validate` | Validate files without running | `recon.run` | PROP |

#### Compliance

| Method | Path | Purpose | Permission | Status |
|---|---|---|---|---|
| GET | `/api/v1/compliance/status` | Period status | `compliance.read` | PROP |
| GET | `/api/v1/compliance/itc-eligibility` | Eligibility list | `compliance.read` | PROP |
| GET | `/api/v1/compliance/reversals` | Reversal analysis | `compliance.read` | PROP |
| GET/POST | `/api/v1/compliance/gstr3b/drafts` | List/create draft | `compliance.draft` | PROP |
| GET | `/api/v1/compliance/gstr3b/drafts/:id` | Draft detail | `compliance.read` | PROP |
| POST | `/api/v1/compliance/gstr3b/drafts/:id/validate` | Validate | `compliance.validate` | PROP |
| POST | `/api/v1/compliance/gstr3b/drafts/:id/submit` | Submit for review | `compliance.draft` | PROP |
| POST | `/api/v1/compliance/gstr3b/drafts/:id/signoff` | Reviewer sign-off | `compliance.signoff` | PROP, BLOCKED |
| POST | `/api/v1/compliance/gstr3b/drafts/:id/approve` | Approver decision | `compliance.approve` | PROP, BLOCKED |
| POST | `/api/v1/compliance/gstr3b/drafts/:id/export` | Watermarked export | `compliance.export` | PROP |
| GET | `/api/v1/compliance/calendar` | Calendar | `compliance.read` | PROP |

#### Reports and exports

| Method | Path | Purpose | Permission | Status |
|---|---|---|---|---|
| GET | `/api/v1/reports/catalogue` | Honest availability | `reports.read` | PROP |
| POST | `/api/v1/reports/reconciliation` | Generate report | `reports.read` | PROP |
| GET | `/api/v1/reports/itc-summary` | ITC summary | `reports.read` | PROP |
| GET | `/api/v1/reports/exception-aging` | Aging | `reports.read` | PROP |
| GET | `/api/v1/reports/vendors` | Vendor analytics | `reports.read` | PROP |
| GET | `/api/v1/exports` | Export list | `reports.export` | PROP |
| POST | `/api/v1/exports/:id/rerun` | Re-run | `reports.export` | PROP |
| DELETE | `/api/v1/exports/:id/link` | Revoke link | `reports.export` | PROP |

#### Knowledge and system

| Method | Path | Purpose | Permission | Status |
|---|---|---|---|---|
| GET | `/api/v1/knowledge/overview` | Corpus aggregation | `knowledge.read` | PROP |
| GET | `/api/v1/knowledge/sources` | Source list | `knowledge.read` | PROP |
| GET | `/api/v1/knowledge/sources/:id` | Source detail | `knowledge.read` | PROP |
| POST | `/api/v1/knowledge/inspect` | Retrieval inspection | `knowledge.read` + `system.read` | PROP |
| GET/POST | `/api/v1/knowledge/ingestions` | Ingestion history/run | `knowledge.ingest` | PROP |
| GET | `/api/v1/system/summary` | Operational summary | `system.read` | PROP |
| GET | `/api/v1/system/health` | Authenticated health view | `system.read` | PROP |
| GET | `/api/v1/system/config` | Effective config (secrets redacted) | `system.read` | PROP |
| GET/POST | `/api/v1/system/evaluations` | Eval runs | `system.read` | PROP |
| GET | `/api/v1/system/jobs` | Jobs | `system.admin` | PROP |
| GET | `/api/v1/system/logs` | Logs | `system.admin` | PROP |

#### Governance and administration

| Method | Path | Purpose | Permission | Status |
|---|---|---|---|---|
| GET | `/api/v1/governance/summary` | Governance overview | `governance.read` | PROP |
| GET | `/api/v1/approvals` | Approval queue | `governance.review` | PROP, BLOCKED |
| GET | `/api/v1/approvals/:id` | Approval detail | `governance.read` | PROP, BLOCKED |
| POST | `/api/v1/approvals/:id/decide` | Approve/reject | `governance.approve` | PROP, BLOCKED |
| POST | `/api/v1/approvals/:id/return` | Return for correction | `governance.review` | PROP, BLOCKED |
| GET | `/api/v1/audit/events` | Audit log | `audit.read` | PROP |
| GET | `/api/v1/evidence/candidates` | Candidate queue | `evidence.read` | PROP, BLOCKED |
| POST | `/api/v1/evidence/candidates/:id/decide` | Verify candidate | `evidence.read` | PROP, BLOCKED |
| GET | `/api/v1/admin/summary` | Admin overview | `admin.org` | PROP |
| GET/PATCH | `/api/v1/admin/organisation` | Organisation profile | `admin.org` | PROP |
| GET/POST/PATCH | `/api/v1/admin/gstins` | GSTIN registry | `admin.gstin` | PROP |
| GET/POST/PATCH | `/api/v1/admin/users` | Users | `admin.users` | PROP |
| GET/PUT | `/api/v1/admin/roles` | Role matrix | `admin.roles` | PROP |
| GET/POST | `/api/v1/admin/integrations` | Integration state | `admin.integrations` | PROP |
| GET/PATCH | `/api/v1/admin/security-policy` | Retention and security | `admin.security` | PROP |

---

## 2. Page-to-API mapping

Every page from the navigation map, with its data dependencies. Where a page has no endpoint, the column says PROP rather than implying availability.

| Page | Read endpoint | Write endpoint | Tables (target) | Status |
|---|---|---|---|---|
| OV-01 Overview | `GET /api/v1/overview` | — | runs, tasks, approvals, documents | PROP |
| OV-02 My Tasks | `GET /api/v1/tasks` | `PATCH /tasks/:id` | tasks | PROP |
| OV-03 Activity | `GET /api/v1/activity` | — | audit_events | PROP |
| AI-01 Assistant | `POST /ai/ask[/stream]` | `POST /ai/feedback` | ask_logs (+ user/tenant) | LIVE subset |
| AI-02 Ask History | `GET /ai/history` | — | ask_logs | PROP (scoping missing) |
| AI-03 Saved Answers | `GET /ai/saved` | `POST/PATCH/DELETE /ai/saved` | saved_answers, folders | PROP |
| AI-04 Citation Explorer | `GET /ai/citations` | — | ask_logs.cited, chunks | PROP |
| AI-05 Answer Quality | `GET /quality/summary` | — | ask_logs, feedback | PROP |
| DOC-01 Workspace | `GET /documents` | bulk assign/archive | customer_documents | PROP |
| DOC-02 Upload | — | `POST /documents` | customer_documents, storage | PROP |
| DOC-03 Processing | `GET /documents/processing` | retry job | jobs, documents | PROP |
| DOC-04 Review Queue | `GET /documents/review-queue` | `PATCH fields`, approve/reject | field_candidates, corrections | PROP |
| DOC-05 Detail | `GET /documents/:id` | corrections | document_versions, corrections | PROP |
| REC-01 Dashboard | `GET /reconciliation/runs` | — | recon_runs | PROP |
| REC-02 New Run | validate/run | `POST /reconciliation/runs` | inputs, runs | PROP |
| REC-03 Summary | `GET /runs/:id` | supersede | runs, categories | PROP |
| REC-04 Matching | `GET /runs/:id/pairs` | — | pairs | PROP |
| REC-05 ITC Position | `GET /runs/:id/itc` | — | itc_lines | PROP |
| REC-06 Exceptions | `GET /runs/:id/exceptions` | decisions, bulk | exceptions, decisions | PROP |
| REC-07 Exception | `GET /exceptions/:id` | decisions | exceptions, decisions | PROP |
| REC-08 Review | `GET /runs/:id/readiness` | signoff | runs, approvals | PROP/BLOCKED |
| GC-01 Compliance | `GET /compliance/status` | create draft | drafts | PROP |
| GC-02 ITC Eligibility | `GET /compliance/itc-eligibility` | — | itc_lines | PROP |
| GC-03 Reversals | `GET /compliance/reversals` | add to draft | reversals | PROP |
| GC-04 GSTR-3B Prep | `GET /drafts/:id` | validate, submit | drafts, versions | PROP |
| GC-05 Draft Detail | `GET /drafts/:id` | export | drafts, decisions | PROP |
| GC-06 Calendar | `GET /compliance/calendar` | add internal deadline | calendar_entries | PROP |
| RA-01 Library | `GET /reports/catalogue` | — | report_definitions | PROP |
| RA-02 Reconciliation Report | `POST /reports/reconciliation` | — | reports | PROP |
| RA-03 ITC Summary | `GET /reports/itc-summary` | — | runs, drafts | PROP |
| RA-04 Aging | `GET /reports/exception-aging` | — | exceptions | PROP |
| RA-05 Vendor Analytics | `GET /reports/vendors` | — | exceptions, invoices | PROP |
| RA-06 Export Center | `GET /exports` | rerun/revoke | exports | PROP |
| KI-01 Knowledge | `GET /knowledge/overview` | — | documents, chunks | PROP |
| KI-02 Sources | `GET /knowledge/sources` | — | documents | PROP |
| KI-03 Source Detail | `GET /sources/:id` | — | documents, chunks | PROP |
| KI-04 Inspector | `POST /knowledge/inspect` | — | chunks, index | PROP |
| KI-05 Ingestion | `GET /knowledge/ingestions` | `POST` | ingestion_runs | PROP |
| GV-01 Governance | `GET /governance/summary` | — | approvals, audit | PROP |
| GV-02 Approval Centre | `GET /approvals` | return | approvals | PROP/BLOCKED |
| GV-03 Approval Detail | `GET /approvals/:id` | decide | approvals, decisions | PROP/BLOCKED |
| GV-04 Audit Log | `GET /audit/events` | — | audit_events | PROP |
| GV-05 Evidence | `GET /evidence/candidates` | decide | candidates, corrections | PROP/BLOCKED |
| GV-06 AI Trace | `GET /ai/traces/:id` | — | ask_logs, audit | PROP |
| AD-01 Admin | `GET /admin/summary` | — | users, gstins | PROP |
| AD-02 Organisation | `GET/PATCH /admin/organisation` | PATCH | organisations | PROP |
| AD-03 GSTINs | `GET /admin/gstins` | POST/PATCH | gstin_registrations | PROP |
| AD-04 Users | `GET /admin/users` | invite | users, memberships | PROP |
| AD-05 User Detail | `GET /admin/users/:id` | PATCH | users, sessions | PROP |
| AD-06 Roles | `GET /admin/roles` | PUT | roles, permissions | PROP |
| AD-07 Integrations | `GET /admin/integrations` | connect/test | integrations | PROP |
| AD-08 Retention/Security | `GET /admin/security-policy` | PATCH | policy | PROP |
| SI-01 System | `GET /system/summary` | — | metrics | PROP |
| SI-02 Health | `GET /health`, `/ready` | — | — | LIVE |
| SI-03 Models | `GET /system/config` | change request | config | PROP |
| SI-04 Evaluation | `GET /system/evaluations` | run | eval_runs | PROP |
| SI-05 Jobs/Logs | `GET /system/jobs` | retry | jobs, logs | PROP |

---

## 3. Data model

### 3.1 Existing tables (LIVE, migrations 0001–0005; must not be modified)

| Table | Purpose | Key columns | Gap for 2.0 |
|---|---|---|---|
| `documents` | Statutory corpus metadata | doc id, doc_type, title, source_url, issued_on, effective_from, effective_to, sha256, chunker | No tenant (correct: corpus is global); no version lineage; no API |
| `chunks` | Section chunks + embedding | document_id FK, chunk_index, text, section, tsv, vector(384) | HNSW index; no API; no citation endpoint |
| `ask_logs` | QA telemetry | question, search_query, mode, answer, flags, cited/invalid/retrieved refs, timings, model, prompt_version, tokens, config, feedback | No user or tenant; not a workspace; no retention automation |

### 3.2 Proposed entities

These are conceptual contracts. Exact DDL names and constraints must come from a corrected v3.5 and a new migration series (0006+), not from this document. The v3.5 tenant design is BLOCKED.

| Entity | Purpose | Key fields | Relationships | Status |
|---|---|---|---|---|
| Organisation (tenant) | Customer boundary | id, name, legal_name, entity_type, state, fy_start, status | 1:n memberships, GSTINs, documents, runs | PROP |
| User | Identity | id, email, name, password_hash, mfa_secret_ref, email_verified_at, status | n:m organisations via membership | PROP |
| Membership | Role in tenant | id, tenant_id, user_id, role, status, invited_by, joined_at | unique active (tenant,user) | PROP |
| Session | Server-side session | id, user_id, tenant_id, created, last_seen, expires, revoked | n:1 user | PROP |
| Invitation | Pending membership | token_hash, email, role, expires, accepted_at | n:1 tenant | PROP |
| GSTIN registration | Entity registration | id, tenant_id, gstin, legal_name, state, verification_state, verified_at | n:1 tenant | PROP |
| Customer document | Uploaded invoice/document | id, tenant_id, sha256, mime, size, storage_key, state, retention | 1:n versions, candidates | PROP |
| Document version | Immutable version | id, document_id, version, extracted_json, source_hash, created_by | n:1 document | PROP |
| Field candidate | Extracted field + confidence | id, document_version_id, field, value, confidence, region, state | n:1 version | PROP |
| Field correction | Append-only correction | id, candidate_id, old_value, new_value, reason, actor, created | n:1 candidate | PROP |
| Recon run | Deterministic run | id, tenant_id, gstin, period, tolerance, engine_version, state, input hashes | 1:n pairs, exceptions | PROP |
| Recon pair | Matched/unmatched pair | id, run_id, books_ref, twob_ref, pass, difference | n:1 run | PROP |
| Exception | Classified mismatch | id, run_id, category, state, severity, assignee, value, opened_at | 1:n decisions | PROP |
| Exception decision | Human decision | id, exception_id, action, reason, actor, evidence_version, created | n:1 exception | PROP |
| ITC line | Eligibility classification | id, run_id, invoice_ref, head, amount, eligibility, rule_ref | n:1 run | PROP |
| Reversal | Reversal/reclaim | id, run_id, rule, amount, evidence_ref, status | n:1 run | PROP |
| Draft | GSTR-3B draft | id, tenant_id, gstin, period, version, state, run_id, totals | 1:n validations, decisions | PROP |
| Draft version | Immutable snapshot | id, draft_id, version, table4_json, hash, created_by | n:1 draft | PROP |
| Validation finding | Blocking/warning | id, draft_version_id, code, severity, message, row_ref | n:1 version | PROP |
| Approval | Governance decision | id, tenant_id, artefact_type, artefact_id, stage, assignee, state, evidence_version | 1:n decisions | PROP/BLOCKED |
| Approval decision | Immutable decision | id, approval_id, actor, role, action, reason, created | n:1 approval | PROP/BLOCKED |
| Audit event | Domain audit | id, tenant_id, actor, action, object_type, object_id, result, request_id, hash, created | append-only | PROP |
| Export | Generated file | id, tenant_id, type, format, requester, storage_key, status, expires, hash | n:1 tenant | PROP |
| Saved answer | Curated AI answer | id, tenant_id, user_id, folder_id, ask_id, title, visibility | n:1 user | PROP |
| Folder | Saved-answer folder | id, tenant_id, user_id, name | 1:n saved | PROP |
| Ingestion run | Corpus update | id, manifest, started, finished, counts, status | 1:n outcomes | PROP |
| Ingestion outcome | Per-document result | id, run_id, document_id, action, error_class | n:1 run | PROP |
| Evaluation run | Gate result | id, dataset, model, prompt_version, metrics, result, created | 1:n metrics | PROP |
| Job record | Queue history | id, function, args_hash, attempts, state, error_class, timings | — | PROP |
| Notification | User notice | id, tenant_id, user_id, type, read_at, payload_ref | n:1 user | PROP |
| Integration | External connection | id, tenant_id, type, state, config_ref, last_checked | n:1 tenant | PROP |
| Security policy | Retention/session controls | id, tenant_id, idle_minutes, absolute_hours, mfa_required, retention | n:1 tenant | PROP |
| Calendar entry | Obligation/deadline | id, tenant_id, gstin, type, due_date, source, status | n:1 tenant | PROP |

### 3.3 Entity rules

1. Every customer-owned table has a non-null `tenant_id` and a composite foreign key that includes it.
2. Statutory tables (`documents`, `chunks`) are global and carry no `tenant_id`.
3. Financial decision tables are append-only; the application role has no `UPDATE`/`DELETE` grant on them.
4. `ask_logs` gains `tenant_id` and `user_id` only through a new migration after the tenancy decision is approved; existing migrations are not edited.
5. `sha256` is unique per tenant for uploads to make duplicate detection deterministic.
6. All timestamps are `timestamptz` in UTC.
7. All money columns are `numeric(18,2)` or larger; no floating point.
8. Status columns are constrained by enum or check constraint; unknown values are rejected, not coerced.
9. Soft deletion is allowed for documents and users; financial records are never soft-deleted without an audit event.
10. Object storage keys are tenant-prefixed and never derived from user input.

### 3.4 Enumerations

| Enum | Values |
|---|---|
| Membership role | `OWNER`, `ADMIN`, `FINANCE_MANAGER`, `GST_PRACTITIONER`, `ACCOUNTANT`, `REVIEWER`, `APPROVER`, `AUDITOR` |
| Membership status | `INVITED`, `ACTIVE`, `SUSPENDED`, `REMOVED` |
| GSTIN verification | `VERIFIED_ACTIVE`, `FORMAT_ONLY`, `INTEGRATION_UNAVAILABLE`, `VERIFICATION_FAILED` |
| Document state | `UPLOADED`, `VALIDATED`, `QUEUED`, `EXTRACTING`, `NEEDS_REVIEW`, `APPROVED`, `REJECTED`, `FAILED`, `SUPERSEDED` |
| Candidate state | `PENDING`, `ACCEPTED`, `REJECTED`, `SUPERSEDED` |
| Run state | `CONFIGURED`, `VALIDATING`, `READY`, `RUNNING`, `COMPLETED`, `IN_REVIEW`, `SIGNED_OFF`, `SUPERSEDED`, `FAILED`, `INVALID` |
| Exception state | `OPEN`, `ASSIGNED`, `RESOLVED`, `HELD`, `DISPUTED` |
| Exception category | `matched`, `amount_diff`, `invoice_no_format`, `missing_in_2b`, `missing_in_books`, `period_diff`, `gstin_typo`, `tax_type`, `itc_unavailable`, `duplicate_in_books` |
| Draft state | `DRAFT`, `VALIDATED`, `PENDING_REVIEW`, `SIGNED_OFF`, `PENDING_APPROVAL`, `APPROVED`, `EXPORTED`, `CORRECTION_REQUESTED`, `DISCARDED` |
| Approval state | `PENDING`, `IN_REVIEW`, `SIGNED_OFF`, `PENDING_APPROVAL`, `APPROVED`, `REJECTED`, `CORRECTION_REQUESTED`, `WITHDRAWN` |
| Export state | `QUEUED`, `RUNNING`, `COMPLETED`, `FAILED`, `EXPIRED`, `REVOKED` |
| Job state | `QUEUED`, `ACTIVE`, `COMPLETED`, `FAILED`, `CANCELLED` |
| Legal state (statutory rule) | `VERIFIED`, `LEGAL_VERIFICATION_PENDING`, `SUPERSEDED` |

The ten exception categories match the implemented `LABELS` in `recon/models.py:12-35`; renaming them in the UI must not rename the contract.

### 3.5 Data classification

| Entity | Classification | Access |
|---|---|---|
| Statutory corpus | Public | All authenticated; public read-only via assistant |
| Organisations, users | Confidential | Admin; self for own profile |
| GSTINs | Confidential | Admin; masked elsewhere |
| Customer documents | Restricted | Documents roles; auditor read per policy |
| Reconciliation results | Restricted | Reconciliation and governance roles |
| Drafts and approvals | Restricted | Compliance and governance roles |
| Ask logs | Confidential | Own history; all for quality roles; redacted |
| Audit events | Restricted | Governance and auditor |
| Exports | Restricted | Requester and governance; expiring |

---

## 4. Authorisation mapping

### 4.1 Route permission table (excerpt)

| Route family | Required permission | Tenant check | Extra rule |
|---|---|---|---|
| `/ai/ask` | `ai.ask` | Session tenant | Rate limit per user |
| `/ai/history` | `ai.history.read` | Session tenant; own rows unless `.all` | Auditor sees all read-only |
| `/documents` | `documents.read` | Row tenant | File URL scoped and expiring |
| `/documents` write | `documents.upload` | Session tenant | Idempotency by hash |
| `/documents/:id/approve` | `documents.review` | Row tenant | Not the uploader where policy requires |
| `/reconciliation/runs` write | `recon.run` | Session tenant | GSTIN must belong to tenant |
| `/exceptions/:id/decisions` | `recon.review` | Row tenant via run | Reason required |
| `/runs/:id/signoff` | `recon.signoff` | Row tenant | Preparer != reviewer |
| `/drafts/:id/submit` | `compliance.draft` | Row tenant | Source run signed off |
| `/drafts/:id/approve` | `compliance.approve` | Row tenant | Approver distinct from preparer/reviewer |
| `/audit/events` | `audit.read` | Session tenant | Export audited |
| `/admin/*` | `admin.*` | Session tenant | Last-Owner protection |
| `/system/*` | `system.read` or `system.admin` | Deployment, not tenant | Owner sees read-only subset |

### 4.2 Object-level rules

- Access is checked both at route level and at object level. A route permission never implies access to every object.
- Membership status is checked on every request; suspension takes effect immediately.
- GSTIN-scoped access is checked when a user is restricted to specific GSTINs (for example an outsourced accountant); the default is organisation-wide.
- Auditor role can read but cannot mutate; the server rejects writes even if a client constructs them.

---

## 5. Audit and event contracts

### 5.1 Audit event

```json
{
  "id": "uuid",
  "tenant_id": "uuid",
  "occurred_at": "2026-11-05T10:00:00Z",
  "actor": {"user_id": "uuid", "role": "reviewer"},
  "action": "reconciliation.run.signed_off",
  "object": {"type": "recon_run", "id": "uuid"},
  "result": "SUCCESS",
  "reason": null,
  "request_id": "string",
  "evidence_version": "v3",
  "before_state": "IN_REVIEW",
  "after_state": "SIGNED_OFF",
  "ip_hash": "hex",
  "hash": "hex"
}
```

Rules:

- `action` uses a stable dotted vocabulary: `{domain}.{object}.{verb}`.
- `before_state` and `after_state` are required for state transitions.
- Audit writes occur in the same transaction as the transition.
- Audit records are never updated or deleted by the application role.
- `ip_hash` is salted and not reversible; the raw IP is not stored.
- Exports of audit events are themselves audited.

### 5.2 Domain events (internal, optional)

| Event | Producer | Consumers |
|---|---|---|
| `document.extraction.completed` | Worker | Notifications, Overview |
| `reconciliation.run.completed` | Worker | Overview, Compliance |
| `exception.opened` | Engine | Tasks, Notifications |
| `draft.submitted` | API | Approvals, Notifications |
| `approval.decided` | API | Notifications, Audit, Overview |
| `ingestion.completed` | Worker | Knowledge overview, System |
| `evaluation.failed` | Worker | System, Notifications |

Events are at-least-once. Consumers deduplicate by event id. Events never carry amounts or document content; they carry ids and counts.

---

## 6. Contract gaps and their blockers

| Gap | Blocks | Blocker | Resolution |
|---|---|---|---|
| No identity context | Every `/api/v1` endpoint | No auth implementation | L3 build (D-02) |
| No tenancy DDL | Documents, runs, drafts, approvals | v3.5 G1 FAIL D-01…D-04 | Correct v3.5, re-audit, then migrate |
| No user-scoped ask history | AI-02, AI-05, GV-06 | `ask_logs` lacks user/tenant | New migration after tenancy approval |
| No run persistence | REC-01…08, GC-04, reports | No run tables | Recon persistence phase |
| No document store | DOC-01…05 | No model/object storage | Document phase |
| No approval model | F, GV-02/03, GC-04 | Four-eyes blocked | Correct state machine first |
| No audit table | GV-04, compliance evidence | No audit model | Audit phase, transactional with decisions |
| No export service | RA-06, draft export | No storage/queue | Reporting phase |
| No stored evaluation | SI-04 | CLI only | Evaluation persistence phase |
| No ingestion API | KI-05 | CLI/arq only | Knowledge phase |
| No job history | SI-05, DOC-03 | No table | Platform phase |

No UI work may simulate any of these endpoints. The frontend must render the unavailable state until the endpoint exists.

---

## 7. API acceptance criteria

1. Every `/api/v1` route returns `401` without a valid session and `403` without the declared permission.
2. A cross-tenant object id returns `404` consistently for reads and writes.
3. No endpoint accepts a tenant or role from a client header.
4. Money fields are decimal strings; a float is a contract failure.
5. Every mutation supports an idempotency key and a version check.
6. Every state transition appears in the audit log in the same transaction.
7. Error responses contain a request id and no stack trace or internal path.
8. `/health` never depends on a database; `/ready` fails when a dependency fails.
9. The legacy endpoints remain functional while `/api/v1` is introduced.
10. No endpoint logs raw invoice numbers, amounts, question text or answer text.

---

*End of API and data mapping. Only the endpoints and three tables in section 1.1 and 3.1 exist today; every other contract is proposed and most are blocked by identity, tenancy or the v3.5 corrections.*
