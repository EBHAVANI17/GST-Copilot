# GST Copilot 2.0 — Page and Navigation Map

| Field | Value |
|---|---|
| Document state | DESIGN DELIVERABLE — no route, component or API in this document is implemented |
| Prepared | 2026-11-05 |
| Scope | Public routes, onboarding, authenticated application shell, ten navigation groups, 57 destinations, role visibility, permission handling |
| Depends on | `GST_COPILOT_PRODUCT_BLUEPRINT.md` (axioms, inventory), `GST_COPILOT_USER_JOURNEY.md` (journey stages) |
| Current reality | One static page at `/ui` with four tabs. No router, no login, no session, no tenant context, no persistence beyond `ask_logs`. Every `/app/*` route is PROPOSED. |
| Authority | The server is authoritative for authorisation. A hidden navigation item is usability, never security. |

Status vocabulary for pages: **LIVE** (served today), **PARTIAL** (some real capability exists), **PROP** (design only), **BLOCKED** (cannot be built until a named dependency is resolved).

Backend readiness vocabulary: **L** = live endpoint exists; **L+** = live endpoint exists but is unauthenticated, so it cannot safely back a tenant page until auth and tenancy exist; **P** = proposed endpoint; **N** = no backend at all.

---

## 1. Route conventions

### 1.1 Public and transitional routes

| Route | Purpose | Auth |
|---|---|---|
| `/` | Landing for anonymous users; redirects authenticated users to `/app/overview` | Public |
| `/product` | Capability detail | Public |
| `/security` | Security and privacy statement | Public |
| `/architecture` | Public architecture overview | Public |
| `/login` | Sign in | Public |
| `/register` | Create account | Public |
| `/verify-email` | Verification result and resend | Public (token in query) |
| `/forgot-password` | Request reset | Public |
| `/reset-password` | Consume reset token | Public (token in query) |
| `/invite/:token` | Accept organisation invitation | Public (token) |
| `/no-access` | Authenticated without membership | Authenticated |
| `/legal/terms`, `/legal/privacy` | Versioned legal documents | Public |
| `/onboarding/:step` | Twelve-step onboarding | Authenticated, incomplete onboarding |
| `/ui` | Legacy static four-tab application, retained until `/app` parity | Public today |

### 1.2 Application routes

- Base: `/app`.
- Group segment: `/app/{group}/{page}`; group slugs are `overview`, `ai`, `documents`, `reconciliation`, `compliance`, `reports`, `analytics`, `knowledge`, `governance`, `admin`, `system`.
- Resource routes carry stable identifiers: `/app/documents/:documentId`, `/app/reconciliation/runs/:runId/exceptions/:exceptionId`, `/app/compliance/gstr3b/:draftId`, `/app/governance/approvals/:approvalId`, `/app/admin/users/:userId`, `/app/knowledge/sources/:sourceId`, `/app/system/evaluation/:runId`.
- Context selectors are query parameters, never path segments: `?period=2026-04&gstin=27AAPFU0939F1ZV&fy=2026-27`.
- Filter, sort, tab and pagination state is encoded in the URL so a view is shareable and refresh-safe.
- Identifiers in URLs are opaque UUIDs or surrogate keys. Invoice numbers, PANs, GSTINs and amounts must not appear in paths or query strings (they leak through referrers and logs).
- Trailing-slash policy: canonical no trailing slash, except group roots (`/app/documents/` is normalised to `/app/documents`).
- Unknown `/app/*` route renders the in-shell 404 state, not a redirect to Overview.

### 1.3 The authentication gate applies to every application page

Every page from OV-01 to SI-05 depends on an authenticated user, an active organisation membership and a permission decision. That backend does not exist (blueprint G-05…G-07, G-18). Consequences:

1. No `/app` page can enter production before the auth and tenancy gate passes. This is not a frontend scheduling preference; it is a security boundary (AX-4).
2. The UI may be built against a typed client and an in-process fixture server for development, but fixtures are never shipped and never reachable in a deployed build.
3. Live endpoints named in page specs (`/ask`, `/reconcile`, `/check-invoice`, `/ready`) remain unauthenticated today. Proxying them through `/api/v1` requires the auth gate first; until then the only honest home for them is the retained `/ui` demo.
4. Pages whose data model is entirely absent (documents, persisted runs, approvals, audit) are marked **P** or **N**, not "available".

---

## 2. Application shell

### 2.1 Structure

```text
┌──────────────────────────────────────────────────────────────────────────┐
│ Global navbar (64px)                                                     │
│ [Org switcher] [Breadcrumb]      [Search ⌘K] [Period] [GSTIN] [Bell] [Help] [Avatar] │
├───────────────┬──────────────────────────────────────────────────────────┤
│ Sidebar       │ Page header (title, description, status chips, actions)   │
│ (264/72px)    ├──────────────────────────────────────────────────────────┤
│               │ Context bar (period, GSTIN, environment, draft marker)    │
│ 10 groups     ├──────────────────────────────────────────────────────────┤
│               │ Page content                                             │
│               │                                                          │
│ [Collapse]    │                                                          │
│ [Build info]  │                                                          │
└───────────────┴──────────────────────────────────────────────────────────┘
```

- The shell is a single persistent layout. Navigation between pages replaces only the content region; the sidebar and navbar do not remount.
- The sidebar is grouped, collapsible and scrolls independently of content.
- The context bar is persistent across Reconciliation, Compliance and Reports because period and GSTIN change the meaning of every figure. It is hidden on Overview and Administration.
- A build-environment chip (`LOCAL`, `STAGING`, `PRODUCTION`) is always visible when the environment is not production.
- A global "DRAFT — NOT FILED" chip appears in the navbar whenever the current organisation has an approved-for-review but unfiled GSTR-3B draft open in the session, and always on GSTR-3B screens.

### 2.2 Sidebar groups

| # | Group | Icon (Lucide) | Visible roles | Items |
|---|---|---|---|---|
| 1 | Overview | `layout-dashboard` | All | Overview, My Tasks, Activity |
| 2 | AI Intelligence | `sparkles` | Owner, Admin, FM, GP, AC, RV, AP, Auditor | GST AI Assistant, Ask History, Saved Answers, Citation Explorer, Answer Quality |
| 3 | Documents | `files` | Owner, Admin, FM, AC, RV, Auditor (read) | Document Workspace, Upload Documents, Processing Queue, Review Queue |
| 4 | Reconciliation | `git-compare-arrows` | Owner, Admin, FM, AC, RV, AP, Auditor | Reconciliation Dashboard, New Reconciliation, Matching Results, ITC Position, Exception Management, Review and Sign-off |
| 5 | GST Compliance | `landmark` | Owner, Admin, FM, GP, RV, AP, Auditor | Compliance Dashboard, ITC Eligibility, Reversal Analysis, GSTR-3B Preparation, Compliance Calendar |
| 6 | Reports and Analytics | `chart-no-axes-combined` | Owner, Admin, FM, GP, AC, RV, AP, Auditor | Reports Library, Reconciliation Report, ITC Summary, Exception Aging, Vendor Analytics, Export Center |
| 7 | Knowledge Intelligence | `library` | Owner, Admin, GP, Auditor; Platform Operator (deployment) | Knowledge Overview, Source Library, Retrieval Inspector, Ingestion Jobs |
| 8 | Governance and Audit | `shield-check` | Owner, Admin, RV, AP, Auditor | Governance Overview, Approval Centre, Audit Log, Evidence Verification, AI Decision Trace |
| 9 | Administration | `settings` | Owner, Admin | Administration Overview, Organisation, GSTIN Registry, Users, Roles and Permissions, Integrations, Retention and Security |
| 10 | System Intelligence (Restricted) | `activity` | Owner (read), Platform Operator | System Overview, Health and Dependencies, Model Configuration, Evaluation, Jobs and Logs |

Item-level badges:

| Badge | Source | Rule |
|---|---|---|
| Count (neutral) | Server aggregate | Only rendered when a real count is returned; never a placeholder zero |
| Action required (amber) | Pending tasks/approvals assigned to the user | Cleared by the action, not by viewing |
| Processing (indigo pulse) | Active job count | Removed when jobs finish or fail |
| Degraded (red dot) | `/ready` failure or job failure | Only for System group and the navbar status chip |
| "Restricted" label | Static | On the System Intelligence group header |

Rules:

- A group with no visible items for the current role is not rendered.
- A user who lacks `knowledge.read` never sees Knowledge Intelligence, even if the group is otherwise harmless.
- The System Intelligence group is absent for every organisation role except Owner; Platform Operator visibility is evaluated at deployment level, not by tenant role.
- Counts and badges are fetched once per shell load and refreshed on route change, window focus and job completion; no polling faster than 60 seconds.

### 2.3 Global navbar

| Element | Position | Behaviour |
|---|---|---|
| Organisation switcher | Far left | Shows organisation name and active GSTIN count. Switching organisations flushes all cached query data, closes open drawers, and navigates to `/app/overview`. It never merges data across organisations. |
| Breadcrumb | Left, after switcher | Group > Page > Resource. Truncates the middle on narrow widths; the last item is not a link. |
| Global search | Centre | `⌘K` / `Ctrl+K`. Searches permitted entities only: pages, documents, reconciliation runs, drafts, sources, users (Admin only). Results are permission-filtered server-side. No amounts in result rows. |
| Period selector | Right cluster | Financial period (`2026-04`) plus comparison toggle. Changing it updates the URL and refetches the page; unsaved edits trigger a confirm. |
| GSTIN selector | Right cluster | "All GSTINs" only where an aggregate is meaningful; otherwise a single GSTIN is required and the page states which one is displayed. |
| Notifications | Right cluster | Bell with unread count; drawer lists assignment, approval, job and security events. Mark-all-read is explicit. |
| Help | Right cluster | Contextual help drawer; links to documentation and support. Never fabricates a support SLA. |
| Profile menu | Far right | Name, role, organisation; links to Profile, Security, Preferences, Sign out. |
| Environment chip | Before notifications | Visible only outside production. |

Global search behaviour when a backend search endpoint is absent: the input renders disabled with "Search is unavailable in this build" rather than a client-side naive filter over loaded rows, which would leak unauthorised records.

### 2.4 Breadcrumb map

| Route | Breadcrumb |
|---|---|
| `/app/overview` | Overview |
| `/app/ai/assistant` | AI Intelligence > GST AI Assistant |
| `/app/documents/:id` | Documents > Document Workspace > {document type} {short id} |
| `/app/reconciliation/runs/:runId` | Reconciliation > Runs > {period} run |
| `/app/reconciliation/runs/:runId/exceptions/:exceptionId` | Reconciliation > Runs > {period} > Exceptions > {category} |
| `/app/compliance/gstr3b/:draftId` | GST Compliance > GSTR-3B > Draft {period} |
| `/app/governance/approvals/:approvalId` | Governance and Audit > Approval Centre > {artefact} |
| `/app/admin/users/:userId` | Administration > Users > {display name} |
| `/app/knowledge/sources/:sourceId` | Knowledge Intelligence > Source Library > {title} |
| `/app/system/evaluation/:runId` | System Intelligence > Evaluation > {run id} |

---

## 3. Permission model and role visibility

### 3.1 Permission keys (PROP)

| Domain | Keys |
|---|---|
| AI | `ai.ask`, `ai.history.read`, `ai.history.read.all`, `ai.saved.write`, `ai.quality.read` |
| Documents | `documents.read`, `documents.upload`, `documents.review`, `documents.delete` |
| Reconciliation | `recon.run`, `recon.read`, `recon.review`, `recon.signoff`, `recon.export` |
| Compliance | `compliance.read`, `compliance.draft`, `compliance.validate`, `compliance.signoff`, `compliance.approve`, `compliance.export` |
| Reports | `reports.read`, `reports.export`, `reports.schedule` |
| Knowledge | `knowledge.read`, `knowledge.ingest`, `knowledge.admin` |
| Governance | `governance.read`, `governance.review`, `governance.approve`, `audit.read`, `evidence.read`, `trace.read` |
| Administration | `admin.org`, `admin.gstin`, `admin.users`, `admin.roles`, `admin.integrations`, `admin.retention`, `admin.security` |
| System | `system.read`, `system.admin` |

### 3.2 Role visibility matrix

Legend: F = full, R = read-only, A = action plus read, — = no access. "Own" means records the user created or is assigned to.

| Group / page family | Owner | Admin | Finance Manager | GST Practitioner | Accountant | Reviewer | Approver | Read-only Auditor |
|---|---|---|---|---|---|---|---|---|
| Overview | F | F | F | F | F | F | F | R |
| My Tasks | F | F | F | F | F | F | F | R (own only) |
| Activity | F | F | F | F | R | R | R | R |
| AI Assistant | F | F | F | F | F | R | R | R |
| Ask History | F all | F all | F own | F own | F own | R own | R own | R all |
| Saved Answers | F | F | F | F | F | R | R | R |
| Citation Explorer | F | F | F | F | R | R | R | R |
| Answer Quality | F | F | — | R | — | R | — | R |
| Document Workspace | F | F | F | R | F | F | R | R |
| Upload | F | F | F | — | F | — | — | — |
| Processing Queue | F | F | F | R | F | R | R | R |
| Review Queue | F | F | F | — | F | F | R | R |
| Reconciliation Dashboard | F | F | F | R | F | F | R | R |
| New Reconciliation | F | F | F | — | F | — | — | — |
| Matching Results | F | F | F | R | F | F | R | R |
| ITC Position | F | F | F | R | R | R | R | R |
| Exception Management | F | F | F | — | A | A | R | R |
| Review and Sign-off | F | F | F | — | — | F | R | R |
| Compliance Dashboard | F | F | F | R | R | R | R | R |
| ITC Eligibility | F | F | F | R | R | R | R | R |
| Reversal Analysis | F | F | F | R | R | R | R | R |
| GSTR-3B Preparation | F | F | F | R | R | R | R | R |
| GSTR-3B Sign-off | F | F | — | — | — | A | R | R |
| GSTR-3B Approval | F | F | — | — | — | — | A | R |
| Compliance Calendar | F | F | F | F | F | F | F | R |
| Reports | F | F | F | R | R | R | R | R |
| Export Center | F | F | F | R | R | R | R | R |
| Knowledge Overview / Sources | F | F | R | R | — | R | — | R |
| Retrieval Inspector | F | R | — | R | — | — | — | R |
| Ingestion Jobs | F | F | — | — | — | — | — | R |
| Governance Overview | F | F | F | R | — | F | F | R |
| Approval Centre | F | F | R | — | — | A | A | R |
| Audit Log | F | F | R | — | — | R | R | R |
| Evidence Verification | F | F | F | R | — | F | F | R |
| AI Decision Trace | F | F | R | R | — | R | R | R |
| Administration | F | F | — | — | — | — | — | — |
| System Intelligence | R | — | — | — | — | — | — | R (health + evaluation) |

Notes:

1. The Owner is not a super-user for financial approval. Where separation of duties applies, the Owner can configure but cannot approve a return they prepared.
2. Admin has user and configuration authority but not financial sign-off by default; both are configurable only within the constraint that preparer, reviewer and approver are distinct active members.
3. Auditor is always read-only and cannot trigger jobs, exports that contain raw invoice rows without an approved policy, or downloads of identity data.
4. The matrix is a design baseline. The server permission map is authoritative and must be tested against this table.

### 3.3 Permission-denied behaviour

- Route guard asks the server for the current permission set at shell load and after role changes. The client guard is a convenience; a stale client cache cannot grant access because every endpoint re-checks.
- Denied page: full in-shell state with the page name, the missing permission in human terms ("Requires the Reviewer role"), the current role, and a "Request access" action that opens a prefilled message to an Admin. No data is fetched and no counts are shown.
- Denied action inside a permitted page: inline banner near the action, disabled button with tooltip naming the required permission, never a silent failure.
- `403` from any call: toast with request ID, no retry, no partial rendering of the denied payload.
- Guessing a URL for another tenant's resource returns `404`, not `403`, to avoid confirming existence.

### 3.4 Responsive navigation

| Breakpoint | Sidebar | Navbar | Content |
|---|---|---|---|
| ≥ 1440 | Expanded 264 px, labels and badges | Full | Max content width 1440 px, 32 px gutters |
| 1280–1439 | Expanded 240 px | Full, search collapses to icon | Fluid, 24 px gutters |
| 1024–1279 | Rail 72 px, icons with tooltips | Period/GSTIN collapse into a context menu | Fluid |
| 768–1023 | Off-canvas drawer, overlay scrim | Search icon, avatar, context menu | Single column, tables become card lists |
| < 768 | Drawer via hamburger; group accordions | Compact; period/GSTIN in a sticky context bar | Single column; detail panels become full-screen routes |

- The drawer traps focus, closes on `Esc`, restores focus to the trigger, and marks the background `aria-hidden`.
- Tables never scroll horizontally below 768 px; they switch to a stacked definition list. Monetary columns stay right-aligned in both forms.
- The context bar (period, GSTIN) sticks below the navbar on mobile because every figure depends on it.

---

## 4. Page inventory

Fifty-seven application destinations. "Contextual" pages are reachable from a list but do not appear in the sidebar.

| ID | Route | Page | Purpose | Primary roles | Page | Backend |
|---|---|---|---|---|---|---|
| OV-01 | `/app/overview` | Overview | Daily triage: period position, exceptions, approvals, jobs, corpus freshness | All | PROP | P (aggregates over L+) |
| OV-02 | `/app/overview/tasks` | My Tasks | Assigned reviews, approvals, corrections and failed jobs | All | PROP | P |
| OV-03 | `/app/overview/activity` | Activity | Organisation-scoped event stream with permission filtering | All | PROP | P |
| AI-01 | `/app/ai/assistant` | GST AI Assistant | Cited statutory Q&A with streaming, abstention and feedback | All | PROP | L+ (`/ask`, `/ask/stream`, `/feedback`) |
| AI-02 | `/app/ai/history` | Ask History | Review past questions, answers, citations and feedback | All | PROP | P (`ask_logs` lacks user/tenant scope) |
| AI-03 | `/app/ai/saved` | Saved Answers | Curated research with folders and export | FM, GP, AC | PROP | P |
| AI-04 | `/app/ai/citations` | Citation Explorer | Browse verified citations and source sections across answers | GP, FM | PROP | P |
| AI-05 | `/app/ai/quality` | Answer Quality | Refusal rate, citation coverage, thumbs-down review | Owner, Admin, GP, RV, Auditor | PROP | P (`observe` is CLI-only) |
| DOC-01 | `/app/documents` | Document Workspace | All documents, filters, bulk status, duplicate surfacing | FM, AC, RV | PROP | P (`documents` table is corpus-only) |
| DOC-02 | `/app/documents/upload` | Upload Documents | Multi-file intake with type, size and duplicate checks | FM, AC | PROP | P (single PDF check exists: L+) |
| DOC-03 | `/app/documents/processing` | Processing Queue | Per-file extraction state and failures | FM, AC | PROP | P |
| DOC-04 | `/app/documents/review` | Review Queue | Field-level extraction review and correction | FM, AC, RV | PROP | P |
| DOC-05 | `/app/documents/:documentId` | Document Detail | Preview, extracted fields, evidence, history (contextual) | FM, AC, RV | PROP | P |
| REC-01 | `/app/reconciliation` | Reconciliation Dashboard | Open runs, match ratio trend, exceptions by category, period status | FM, AC, RV, AP | PROP | P (runs ephemeral: L+) |
| REC-02 | `/app/reconciliation/new` | New Reconciliation | Period, GSTIN, two-file import, validation, run | FM, AC | PROP | L+ (`/reconcile`) |
| REC-03 | `/app/reconciliation/runs/:runId` | Run Summary | Ratios, category breakdown, Table 4 preview, run metadata (contextual) | FM, AC, RV, AP | PROP | P |
| REC-04 | `/app/reconciliation/runs/:runId/matching` | Matching Results | Row-level matched and unmatched pairs with explanations | FM, AC, RV | PROP | P |
| REC-05 | `/app/reconciliation/runs/:runId/itc` | ITC Position | Eligible, blocked, reversed and reclaimed ITC by head | FM, RV, AP | PROP | P |
| REC-06 | `/app/reconciliation/runs/:runId/exceptions` | Exception Management | Ten-category queue with assignment and resolution | FM, AC, RV | PROP | P |
| REC-07 | `/app/reconciliation/runs/:runId/exceptions/:exceptionId` | Exception Detail | Books vs 2B evidence, difference trace, citation, decision (contextual) | FM, AC, RV | PROP | P |
| REC-08 | `/app/reconciliation/runs/:runId/review` | Review and Sign-off | Evidence completeness check and reviewer sign-off | RV, AP | PROP | P |
| GC-01 | `/app/compliance` | Compliance Dashboard | Period obligations, draft status, reversal exposure, calendar | Owner, FM, GP, RV, AP, Auditor | PROP | P |
| GC-02 | `/app/compliance/itc-eligibility` | ITC Eligibility | Eligible, blocked and conditional credit by invoice and section | FM, GP, RV | PROP | P |
| GC-03 | `/app/compliance/reversals` | Reversal Analysis | Rule 37, 42/43 and blocked-credit reversals with evidence | FM, GP, RV | PROP | P |
| GC-04 | `/app/compliance/gstr3b` | GSTR-3B Preparation | Compile, validate and submit a Table 4 draft for review | FM, RV | PROP | P |
| GC-05 | `/app/compliance/gstr3b/:draftId` | GSTR-3B Draft Detail | Lineage, validation, approval trail, watermarked export (contextual) | FM, RV, AP | PROP | P |
| GC-06 | `/app/compliance/calendar` | Compliance Calendar | Statutory dates, internal deadlines and status per GSTIN | All | PROP | P |
| RA-01 | `/app/reports` | Reports Library | Catalogue of reports with availability and provenance | FM, GP, RV, AP, Auditor | PROP | P |
| RA-02 | `/app/reports/reconciliation` | Reconciliation Report | Period report from a persisted run | FM, RV, AP | PROP | P |
| RA-03 | `/app/reports/itc-summary` | ITC Summary | ITC by head, category and eligibility, with reconciliation to Table 4 | FM, GP, RV | PROP | P |
| RA-04 | `/app/reports/exception-aging` | Exception Aging | Unresolved exceptions by age, owner and category | FM, RV | PROP | P |
| RA-05 | `/app/reports/vendor-analytics` | Vendor Analytics | Match quality, discrepancy rate and GSTIN issues by supplier | FM, GP | PROP | P |
| RA-06 | `/app/reports/exports` | Export Center | Queued, completed and failed exports with expiry | FM, AC, RV | PROP | P |
| KI-01 | `/app/knowledge` | Knowledge Overview | Corpus size, coverage, freshness and pending ingestion | Owner, Admin, GP | PROP | PARTIAL (`/ready` freshness: L+) |
| KI-02 | `/app/knowledge/sources` | Source Library | Indexed documents with type, effective dates and chunk counts | GP, Admin | PROP | P (`documents` exists but no API) |
| KI-03 | `/app/knowledge/sources/:sourceId` | Source Detail | Metadata, sections, chunk inspection, version history (contextual) | GP, Admin | PROP | P |
| KI-04 | `/app/knowledge/retrieval` | Retrieval Inspector | Run a query and inspect candidates, scores and rerank order | GP, Admin | PROP | P |
| KI-05 | `/app/knowledge/ingestion` | Ingestion Jobs | Manifest runs, outcomes and failures | Admin | PROP | P (`ingest` arq job: BEO) |
| GV-01 | `/app/governance` | Governance Overview | Approval load, overdue items, control status, audit coverage | Owner, Admin, RV, AP, Auditor | PROP | P |
| GV-02 | `/app/governance/approvals` | Approval Centre | Queue of artefacts awaiting review or approval | RV, AP, Owner | PROP | P |
| GV-03 | `/app/governance/approvals/:approvalId` | Approval Detail | Evidence, calculation trace, prior decisions, decision form (contextual) | RV, AP | PROP | P |
| GV-04 | `/app/governance/audit` | Audit Log | Immutable, filterable domain audit trail | Owner, Admin, Auditor | PROP | P |
| GV-05 | `/app/governance/evidence` | Evidence Verification | Candidate verification, corrections and source integrity | RV, AP, GP | PROP | P |
| GV-06 | `/app/governance/ai-traces` | AI Decision Trace | Ask record with retrieval, prompt version, citations and audit result | Owner, GP, RV, Auditor | PROP | P (`ask_logs` exists but no API) |
| AD-01 | `/app/admin` | Administration Overview | Organisation health, members, GSTINs, integration status | Owner, Admin | PROP | P |
| AD-02 | `/app/admin/organisation` | Organisation | Legal profile, financial year, preferences, danger zone | Owner, Admin | PROP | P |
| AD-03 | `/app/admin/gstins` | GSTIN Registry | Add, verify, deactivate registrations with honest verification state | Owner, Admin | PROP | P |
| AD-04 | `/app/admin/users` | Users | Members, invitations, roles, status | Owner, Admin | PROP | P |
| AD-05 | `/app/admin/users/:userId` | User Detail | Role, memberships, sessions, activity (contextual) | Owner, Admin | PROP | P |
| AD-06 | `/app/admin/roles` | Roles and Permissions | Role matrix and assignment constraints | Owner, Admin | PROP | P |
| AD-07 | `/app/admin/integrations` | Integrations | GSTN, ERP, email and storage connections with real status | Owner, Admin | PROP | N |
| AD-08 | `/app/admin/retention` | Retention and Security | Session policy, MFA, retention windows, export controls | Owner, Admin | PROP | P |
| SI-01 | `/app/system` | System Overview | Engine health, corpus, queue, evaluation state | Owner (read), Platform Operator | PROP | PARTIAL (`/ready`: L+) |
| SI-02 | `/app/system/health` | Health and Dependencies | Dependency latency, warm-up, readiness history | Platform Operator, Owner (read) | PROP | L+ (`/health`, `/ready`) |
| SI-03 | `/app/system/models` | Model Configuration | Active embedding, reranker, LLM, prompt version and thresholds (read-only) | Platform Operator | PROP | P (`config` exists, no API) |
| SI-04 | `/app/system/evaluation` | Evaluation | Latest golden-set and judge runs with gate results | Platform Operator, Auditor | PROP | P (CLI only) |
| SI-05 | `/app/system/jobs` | Jobs and Logs | Queue depth, job outcomes, structured log search | Platform Operator | PROP | P (arq: L+) |

---

## 5. Canonical page specification contract

Every destination below is specified against the same twenty fields. Where a field has no honest answer yet, it says so instead of inventing content.

| # | Field | Contract |
|---|---|---|
| 1 | Purpose | The single job the page does |
| 2 | Roles and permission | Who can open it; server-side key |
| 3 | Header | Title, subtitle, status chips |
| 4 | Primary action | Exactly one dominant action |
| 5 | Secondary actions | Supporting actions, ordered |
| 6 | Layout | Regions and their proportions |
| 7 | KPIs | Only metrics a real endpoint can return |
| 8 | Tables and lists | Columns and row behaviour |
| 9 | Search and filters | Scope, persistence, permission filtering |
| 10 | Charts | Type, encoding, empty behaviour |
| 11 | Detail panel | What opens beside the list |
| 12 | Drawers and modals | Trigger, content, confirmation rules |
| 13 | Empty state | Copy and next step |
| 14 | Loading state | Skeleton shape, no fake progress |
| 15 | Error state | Inline retry, request ID, data retention |
| 16 | Permission-denied state | Missing permission named, no data fetched |
| 17 | Success state | Confirmation and evidence |
| 18 | Responsive | Breakpoint transformations |
| 19 | Backend APIs | Live, proposed or absent, named explicitly |
| 20 | Post-action navigation | Where the user lands and what is preserved |

Common rules applied to every page: no fabricated values; every monetary value is `Decimal`-originated; every list is server-paginated; every destructive action confirms with the object named; every network failure preserves entered data; every page has a document title and a single `h1`.

---

## 6. Overview group

### OV-01 · Overview — `/app/overview`

| # | Specification |
|---|---|
| 1 | Daily triage: what needs attention this period, across reconciliation, documents, compliance and approvals. |
| 2 | All organisation roles with `overview.read`; Auditor read-only. |
| 3 | "Overview" / "{Organisation} · {Period} · {GSTIN or All GSTINs}" / chips: period status, draft-not-filed, degraded dependency, corpus freshness. |
| 4 | "Start reconciliation" (FM, Accountant) or "Review approvals" (Reviewer, Approver), chosen by the dominant open task; single button, never both. |
| 5 | Change period, switch GSTIN, view first-run checklist, open activity. |
| 6 | Header; 4 KPI cards; two-column body (primary work queue 2/3, secondary rail 1/3); first-run checklist when the organisation has no runs. |
| 7 | Open exceptions count, runs awaiting review, drafts awaiting approval, documents awaiting extraction review. Each card states its period and GSTIN. No card renders until its endpoint returns. |
| 8 | Work queue: item type, title, period, age, owner, status. Maximum 8 rows, "View all" to the owning page. |
| 9 | No page-level search. Period/GSTIN from the context bar; "assigned to me" toggle. |
| 10 | No chart on first load. A 6-period match-ratio sparkline appears only when at least two persisted runs exist. |
| 11 | Selecting a work item opens a right panel with evidence summary and a link to the full record. |
| 12 | First-run checklist drawer. "Mark all read" for activity is the only bulk action. |
| 13 | "No activity for {period}" with three instructional actions: import GSTR-2B, upload a purchase register, invite a reviewer. No zeros styled as results. |
| 14 | KPI skeletons with fixed height; work queue skeleton rows; rail skeleton. No spinner-only page. |
| 15 | Per-widget error: "Could not load exceptions" with retry and request ID; other widgets remain. |
| 16 | Not applicable beyond shell guard; a user without `overview.read` sees the group absent. |
| 17 | After resolving a task, its row is removed with an undo-free confirmation and the count decrements from the server response. |
| 18 | < 1024: KPIs 2×2, body single column; < 768: KPI carousel is forbidden, use a 2-column grid with compact numerals. |
| 19 | Proposed: `GET /api/v1/overview?period&gstin`. Requires runs, documents, approvals and audit tables (all P). |
| 20 | Task click navigates to the owning resource; back returns to Overview with period preserved. |

### OV-02 · My Tasks — `/app/overview/tasks`

| # | Specification |
|---|---|
| 1 | One list of everything assigned to the current user that requires a decision or correction. |
| 2 | All roles; records filtered to the user unless `governance.read` grants all. |
| 3 | "My Tasks" / "Assigned to {name} across all periods" / chips: overdue count, due today. |
| 4 | Open the highest-priority task. |
| 5 | Filter by type, sort by due date, export list (CSV of task metadata only, no financial rows). |
| 6 | Filter bar; grouped list by type (Approvals, Reviews, Corrections, Failed jobs); right detail panel. |
| 7 | Overdue, due today, total open, completed this week. |
| 8 | Task, type, artefact, period, requested by, due, status. Row click selects; double-click or Enter opens. |
| 9 | Type filter, status filter, period filter, text search over task titles only. |
| 10 | None. Task volume over time is not exposed until assignment history exists. |
| 11 | Selected task summary with "Open task" and "Reassign" (if permitted). |
| 12 | Reassign modal requires a new assignee and a reason; self-reassignment is allowed only when the user holds the target permission. |
| 13 | "Nothing assigned to you" with a link to the Approval Centre if the user can see it, otherwise to Overview. |
| 14 | Grouped skeleton rows preserving group headers. |
| 15 | Inline error per group; failed group offers retry. |
| 16 | A user without `tasks.read` sees no My Tasks item; direct URL shows permission-denied. |
| 17 | Completing a task removes it from the open list and shows the decision recorded. |
| 18 | Table becomes stacked cards; due date and status remain visible without expansion. |
| 19 | Proposed: `GET /api/v1/tasks`, `PATCH /api/v1/tasks/:id`. No assignment model exists. |
| 20 | Opening a task preserves the task list filters on return. |

### OV-03 · Activity — `/app/overview/activity`

| # | Specification |
|---|---|
| 1 | Organisation-scoped, permission-filtered stream of domain events for situational awareness. |
| 2 | All roles; Auditor read-only; events filtered by the viewer's permissions. |
| 3 | "Activity" / "Events across {Organisation}" / chips: live or paused, retention window. |
| 4 | Resume live updates when paused. |
| 5 | Filter by event family, export the visible page, copy request ID. |
| 6 | Filter bar; day-grouped timeline; right detail panel. |
| 7 | Events today, distinct actors, failed events (only if the viewer can see failures). |
| 8 | Time, actor, action, object, result, request ID. Rows never include amounts or invoice numbers. |
| 9 | Family filter (AI, Documents, Reconciliation, Compliance, Governance, Admin, Security), actor filter (Admin only), date range. |
| 10 | None; activity charts would imply completeness the event model does not yet guarantee. |
| 11 | Event detail: immutable fields, correlation ID, link to object when permitted. |
| 12 | No modals. |
| 13 | "No activity yet" with an explanation that events appear after real actions. |
| 14 | Timeline skeleton with day headers. |
| 15 | "Live updates paused" banner with retry; existing events remain. |
| 16 | Direct URL without `overview.read` renders permission-denied. |
| 17 | Not applicable; the stream is read-only. |
| 18 | Detail panel becomes a full-screen route below 768. |
| 19 | Proposed: `GET /api/v1/activity` (cursor paginated, SSE optional). Requires the audit event model (P). |
| 20 | Object links navigate to the owning page; back restores the timeline cursor. |

---

## 7. AI Intelligence group

### AI-01 · GST AI Assistant — `/app/ai/assistant`

| # | Specification |
|---|---|
| 1 | Ask a GST law question and receive an evidence-bound answer with verified citations or an explicit refusal. |
| 2 | `ai.ask`; all roles except Auditor (read-only history only). |
| 3 | "GST AI Assistant" / "Answers from indexed statutes, rules and notifications. Not tax advice." / chips: corpus date, model mode, effective-date selector. |
| 4 | "Ask" (submit). |
| 5 | New conversation, attach effective date (`as_of`), change response depth, export answer. |
| 6 | Two columns: conversation 60%, source panel 40%; composer pinned to bottom; collapse source panel on demand. |
| 7 | None; token counts and latency are diagnostics, not user KPIs. |
| 8 | Message list: user question, assistant answer blocks, citation chips, refusal banner, feedback row. Sources list ordered by rerank. |
| 9 | No search. Effective date picker, optional question scope (Act, Rules, Notifications, Circulars) only if the backend supports filtering. |
| 10 | None. |
| 11 | Source panel: document title, section, effective dates, in-force indicator, passage text, citation verification state, "open source" link. |
| 12 | "Clear conversation" confirmation; "View decision trace" drawer (permitted roles). |
| 13 | Suggested questions are derived from indexed section titles returned by the backend; if unavailable, show an empty composer with guidance, never invented legal topics. |
| 14 | Passages skeleton first, then streaming text; a "retrieving" stage label reflects real pipeline stages. |
| 15 | Inline assistant error bubble with retry; the question is preserved. `502` LLM unavailable is shown as "Language model unavailable" plus request ID, never as an answer. |
| 16 | Without `ai.ask`, the composer is replaced by a read-only notice and history remains available if permitted. |
| 17 | Answer complete: citations rendered, feedback enabled, decision trace recorded (P). |
| 18 | < 1024: source panel becomes a bottom sheet; < 768: source open replaces the conversation view with a back control. |
| 19 | Live: `POST /ask`, `POST /ask/stream` (SSE), `POST /feedback`. L+: unauthenticated and not user-scoped. Proposed wrapper: `POST /api/v1/ai/ask`. |
| 20 | Citation chip opens the source panel without leaving; "Open decision trace" navigates to GV-06 when the ask id is known. |

### AI-02 · Ask History — `/app/ai/history`

| # | Specification |
|---|---|
| 1 | Review past statutory questions, answers, citations and feedback for reuse and quality control. |
| 2 | `ai.history.read`; own history by default, all history with `ai.history.read.all`. Auditor reads all without actions. |
| 3 | "Ask History" / "Questions asked in {Organisation}" / chips: retention window, scope (mine/all). |
| 4 | Open the most recent unanswered or thumbs-down item when a quality filter is active; otherwise "Ask a question". |
| 5 | Filter by feedback, date range, refusal/partial state; export metadata. |
| 6 | Filter bar; table; right detail panel with full answer. |
| 7 | Questions this period, refusal rate, thumbs-down count. Only when the aggregate endpoint returns them. |
| 8 | Question, asked by, date, mode, citation coverage, refusal/partial flags, feedback. No full answer in the row. |
| 9 | Text search over question text (server-side), date range, feedback, flags, user (all-scope only). |
| 10 | Citation-coverage distribution only when ≥ 20 records; otherwise a count. |
| 11 | Detail: question, answer, passages, invalid citations, prompt version, model, timings, feedback. |
| 12 | "Delete my history" is not offered until retention policy is implemented; when it is, it requires confirmation and states what is retained in audit. |
| 13 | "No questions yet" with a link to the Assistant. |
| 14 | Table skeleton; detail panel skeleton on selection. |
| 15 | Inline error with retry; the selected record remains if already loaded. |
| 16 | Without the permission, group item absent and URL denied. |
| 17 | Feedback changes update the row and detail immediately from the server response. |
| 18 | Table becomes cards; detail is a full-screen route. |
| 19 | Proposed: `GET /api/v1/ai/history`, `GET /api/v1/ai/history/:askId`. `ask_logs` exists but has no user, tenant or role scope. |
| 20 | Back from detail restores filters and scroll position. |

### AI-03 · Saved Answers — `/app/ai/saved`

| # | Specification |
|---|---|
| 1 | Curate answers into folders for recurring research and share them within permitted roles. |
| 2 | `ai.saved.write`; FM, GP, AC; Reviewer and Auditor read-only. |
| 3 | "Saved Answers" / "Curated research for {Organisation}" / chips: shared/private count. |
| 4 | "New folder". |
| 5 | Save current answer, rename folder, share read-only link (internal). |
| 6 | Folder rail 240 px; saved-answer grid; detail panel. |
| 7 | Saved items, folders, shared with me. |
| 8 | Answer title, question excerpt, folder, saved by, saved date, citation count. |
| 9 | Folder filter, text search, saved-by filter (all-scope). |
| 10 | None. |
| 11 | Full answer with citations and a warning when the source has been superseded. |
| 12 | Folder create/rename modal; delete requires confirmation naming the answer. |
| 13 | "Nothing saved yet" with instructions to save from the Assistant. |
| 14 | Folder rail and grid skeletons. |
| 15 | Inline retry; unsaved changes in a folder modal are preserved on failure. |
| 16 | Read-only role sees no create/delete controls and the server rejects writes. |
| 17 | Save confirmation toast with a link to the folder. |
| 18 | Folder rail becomes a dropdown; grid becomes a list. |
| 19 | Proposed: `GET/POST/PATCH/DELETE /api/v1/ai/saved`, folders included. No storage model. |
| 20 | Saving from AI-01 navigates here only on explicit "View saved". |

### AI-04 · Citation Explorer — `/app/ai/citations`

| # | Specification |
|---|---|
| 1 | Inspect citation validity across answers and browse the underlying source sections. |
| 2 | `ai.ask` or `ai.history.read`; GP, FM; Auditor read-only. |
| 3 | "Citation Explorer" / "Verified references across answered questions" / chips: corpus date, verification layers. |
| 4 | Open a citation in the source library. |
| 5 | Filter by verification state, document type, date; copy citation. |
| 6 | Split view: citation list 45%, source reader 55%. |
| 7 | Valid, invalid and uncited-claim counts for the selected scope. |
| 8 | Citation label, target, document, section, verified state, last seen, ask references. |
| 9 | Text search over citation labels and section numbers; state filter; document type filter. |
| 10 | None. |
| 11 | Source reader with section text, effective dates, supersession notice and hash. |
| 12 | "Why was this invalid?" drawer explaining the failing verification layer. |
| 13 | "No citations in this scope" with a link to History. |
| 14 | Two-pane skeleton. |
| 15 | Pane-level retry; the other pane remains usable. |
| 16 | Permission-denied state; no citation text is fetched. |
| 17 | Copy confirmation only; no mutation. |
| 18 | < 1024: source reader becomes a route; list retains filters. |
| 19 | Proposed: `GET /api/v1/ai/citations`, `GET /api/v1/knowledge/sections/:id`. Citation audit data exists per answer only. |
| 20 | Source link goes to KI-03 when the corpus is exposed through an API (currently P). |

### AI-05 · Answer Quality — `/app/ai/quality`

| # | Specification |
|---|---|
| 1 | Monitor refusal, citation coverage and negative feedback to decide whether the assistant is safe to expose more widely. |
| 2 | `ai.quality.read`; Owner, Admin, GP, Reviewer, Auditor; Platform Operator. |
| 3 | "Answer Quality" / "Operational quality of statutory answers" / chips: measurement window, model and prompt version. |
| 4 | Review thumbs-down queue. |
| 5 | Change window, export aggregate CSV, open the evaluation run. |
| 6 | KPI row; trend chart; two tables (refusals, thumbs-down); detail panel. |
| 7 | Refusal rate, citation completeness, thumbs-down rate, unanswered count. Every value carries its sample size. |
| 8 | Refusal table: question, date, reason, nearest sections. Feedback table: question, rating, note, ask id. |
| 9 | Date range, mode, model, prompt version, flag filters. |
| 10 | Line chart of weekly refusal and thumbs-down rate with sample-size bands; suppressed below 20 samples per point. |
| 11 | Ask detail with full trace link. |
| 12 | "Mark reviewed" on a negative item records reviewer and note; it never deletes the record. |
| 13 | "No answers measured yet" with the required minimum sample explanation. |
| 14 | Chart and table skeletons. |
| 15 | Per-section retry; aggregates never partially render as if complete. |
| 16 | Permission-denied; no aggregate leaked. |
| 17 | Review recorded with actor and timestamp. |
| 18 | Charts stack; tables become cards. |
| 19 | Proposed: `GET /api/v1/quality/summary`, `/quality/refusals`, `/quality/feedback`. `observe/report.py` is CLI-only. |
| 20 | Trace link opens GV-06. |

---

## 8. Documents group

### DOC-01 · Document Workspace — `/app/documents`

| # | Specification |
|---|---|
| 1 | One inventory of every uploaded document with extraction, review and eligibility state. |
| 2 | `documents.read`; FM, Accountant, Reviewer; Auditor read-only; GP read-only. |
| 3 | "Documents" / "{Period} · {GSTIN}" / chips: storage mode (not retained / retained with retention window), processing count, duplicates count. |
| 4 | "Upload documents". |
| 5 | Export document index (metadata only), filter, open duplicates review. |
| 6 | Filter bar; table; right detail drawer. |
| 7 | Total documents, awaiting extraction, awaiting review, failed, duplicates. Zero is shown only when the endpoint confirms zero. |
| 8 | Document type, supplier, invoice number masked in list view (configurable for permitted roles), date, amount (only with financial permission), extraction state, review state, uploaded by, uploaded at. |
| 9 | Type, state, supplier, date range, uploaded by, duplicate flag; search by document id, supplier name and invoice suffix. Invoice numbers are partially masked by default. |
| 10 | None on first load; a state-distribution bar only when ≥ 1 document exists. |
| 11 | Detail drawer: metadata, extracted fields summary, source preview link, review state, audit link. |
| 12 | Bulk actions: assign reviewer, archive. Both require confirmation and report per-item results. |
| 13 | "No documents yet" with an upload action and a statement of the storage mode. |
| 14 | Table skeleton; header counts skeleton independently. |
| 15 | Table-level retry; bulk action failures preserve the selection and show per-item errors. |
| 16 | Without `documents.read`, item hidden and URL denied. |
| 17 | Upload success returns to this table with new rows highlighted and a processing chip. |
| 18 | Table becomes cards; detail drawer becomes full-screen. |
| 19 | Proposed: `GET /api/v1/documents`, `POST /api/v1/documents/import`. `documents` today stores corpus documents only, not invoices. |
| 20 | Row click opens DOC-05; upload goes to DOC-02. |

### DOC-02 · Upload Documents — `/app/documents/upload`

| # | Specification |
|---|---|
| 1 | Intake PDFs and structured files with validation before anything is queued. |
| 2 | `documents.upload`; FM, Accountant. |
| 3 | "Upload Documents" / "Accepted: PDF (digital text layer), CSV. Maximum 5 MB per file." / chips: storage mode, OCR unavailable. |
| 4 | "Upload and process" (enabled only when at least one valid file is staged). |
| 5 | Add files, remove file, choose document type, assign reviewer. |
| 6 | Drop zone; staged file list with per-file state; right summary panel; storage-consent notice. |
| 7 | Files staged, total size, invalid files, duplicates detected. |
| 8 | File name, size, detected type, validation result, duplicate match, action. |
| 9 | No search; filter staged files by validation state. |
| 10 | None. |
| 11 | File detail: detected metadata, first-page text preview when available, duplicate candidates. |
| 12 | Storage consent modal when persistence is enabled for the organisation; without consent, files process ephemerally and the modal states that results will not be retained. |
| 13 | Drop zone empty state with accepted formats and the honest OCR limitation. |
| 14 | Per-file progress reflects real upload bytes, then real extraction state; no simulated percentage. |
| 15 | Per-file error with reason (type, size, encryption, no text layer) and retry; other files continue. |
| 16 | Without upload permission, the page is read-only and the action absent. |
| 17 | On completion, summary shows accepted, rejected, duplicates and a link to the processing queue. |
| 18 | Drop zone full width; staged list becomes cards; summary moves above the list. |
| 19 | Live subset: `POST /check-invoice/upload` validates a single PDF and returns checks; it does not extract into a document record. Proposed: `POST /api/v1/documents` (multipart, chunked), `POST /api/v1/documents/:id/extract`. |
| 20 | Success navigates to DOC-03 with the created batch filter applied. |

### DOC-03 · Processing Queue — `/app/documents/processing`

| # | Specification |
|---|---|
| 1 | Show extraction and classification work per file, including failures, without implying completion that has not happened. |
| 2 | `documents.read`; FM, Accountant, Reviewer read-only, Auditor read-only. |
| 3 | "Processing Queue" / "Files currently being extracted" / chips: queue depth, worker status. |
| 4 | Retry failed files (permission `documents.upload`). |
| 5 | Pause intake (Admin), filter by state, open a file. |
| 6 | Status summary; queue table; live activity strip. |
| 7 | Queued, processing, needs review, failed, completed today. |
| 8 | File, type, submitted by, submitted at, stage (uploaded, extracting, classifying, needs review, failed), duration, error. |
| 9 | State, type, submitter, date. Auto-refresh every 5 s only while jobs are active. |
| 10 | Throughput is not charted until job history exists; a simple stacked state bar is permitted. |
| 11 | Failure detail: stage, error class, safe retry guidance, request ID. |
| 12 | Retry confirmation names the file; bulk retry groups results. |
| 13 | "Queue is empty" with a link to upload. |
| 14 | Live rows use subtle state transitions; skeleton only on first load. |
| 15 | "Live updates paused" banner with refresh; failed jobs remain listed. |
| 16 | Read-only role sees no retry controls. |
| 17 | A file moving to "needs review" shows a toast linking to DOC-04. |
| 18 | Table becomes cards; stage shown as a vertical stepper. |
| 19 | Proposed: `GET /api/v1/jobs?type=document_extract`, `POST /api/v1/jobs/:id/retry`. arq exists but registers only `ping` and `ingest`. |
| 20 | Row opens DOC-05 when extraction is complete; otherwise stays and shows state. |

### DOC-04 · Review Queue — `/app/documents/review`

| # | Specification |
|---|---|
| 1 | Review extracted fields, correct errors with reasons, and approve documents for reconciliation eligibility. |
| 2 | `documents.review`; FM, Accountant, Reviewer. |
| 3 | "Review Queue" / "{count} documents awaiting field verification" / chips: low-confidence count, SLA age. |
| 4 | "Start review" on the oldest or highest-risk document. |
| 5 | Filter by supplier, document type, confidence band; assign to me. |
| 6 | Queue list 320 px; review workspace (preview 50%, fields 50%); decision bar. |
| 7 | Awaiting review, corrected today, rejected, average age. |
| 8 | Queue: supplier, invoice, date, confidence summary, age. Fields: name, extracted value, confidence, source region, state. |
| 9 | Queue filters persist in URL. Field search within the current document only. |
| 10 | None. |
| 11 | Field evidence: page and bounding region when the backend provides coordinates; otherwise page number only, and the UI says so. |
| 12 | Correction modal requires a reason from a controlled list plus optional note. Rejection requires a reason. |
| 13 | "Nothing to review" with a link to the workspace. |
| 14 | Preview placeholder while the document loads; fields skeleton. |
| 15 | Save failure keeps edits locally and blocks advancing; the user can copy values before retry. |
| 16 | Read-only roles see values but no correction controls. |
| 17 | Approval records reviewer, timestamp and field snapshot; the document leaves the queue. |
| 18 | < 1024: two panes become tabs (Preview / Fields); decision bar stays sticky. |
| 19 | Proposed: `GET /api/v1/documents/review-queue`, `PATCH /api/v1/documents/:id/fields`, `POST /api/v1/documents/:id/approve`. Confidence thresholds come from server config only. |
| 20 | Approving advances to the next queued document; if none remain, return to DOC-01 with a completion summary. |

### DOC-05 · Document Detail — `/app/documents/:documentId`

| # | Specification |
|---|---|
| 1 | Inspect one document end to end: source, extracted fields, correction history, review state and usage in reconciliation. |
| 2 | `documents.read`; correction controls require `documents.review`. |
| 3 | "{Document type} · {short id}" / supplier and date / chips: review state, retention state, duplicate flag. |
| 4 | "Review fields" when pending; otherwise "Open reconciliation run" when used. |
| 5 | Download original (permitted roles), copy document id, open audit trail. |
| 6 | Header; source preview left 55%; tabs right (Fields, Corrections, Usage, Metadata). |
| 7 | None. |
| 8 | Fields table: field, value, confidence, state, corrected by, corrected at. Corrections table: field, old, new, reason, actor, time. |
| 9 | Field text filter; corrections filter by actor and date. |
| 10 | None. |
| 11 | Source preview supports page navigation and text selection when a text layer exists; scanned pages show "No text layer — OCR unavailable". |
| 12 | Correct-field modal; download confirmation for restricted documents. |
| 13 | Not applicable when the record exists; a missing id renders the 404 state. |
| 14 | Preview and tab skeletons independently. |
| 15 | Preview failure does not block fields; each region has its own retry. |
| 16 | Without permission, the route returns 404 for other tenants and a permission state for same-tenant records. |
| 17 | Correction success appends to history and updates the field state; original extraction remains visible. |
| 18 | Tabs persist in the URL; preview becomes a collapsible top section. |
| 19 | Proposed: `GET /api/v1/documents/:id`, `/fields`, `/corrections`, `/usage`, `GET /api/v1/documents/:id/file` (short-lived signed URL). |
| 20 | Usage links to the reconciliation run and exception that reference the document. |

---

## 9. Reconciliation group

Shared context for all eight pages: period and GSTIN are mandatory and are shown in the context bar; every figure carries the run id and a calculation timestamp; no page displays a match ratio before a run exists; and no run is described as "filed".

### REC-01 · Reconciliation Dashboard — `/app/reconciliation`

| # | Specification |
|---|---|
| 1 | Period-level view of reconciliation health: open runs, match quality, exception load and review status. |
| 2 | `recon.read`; FM, Accountant, Reviewer, Approver, Auditor read-only. |
| 3 | "Reconciliation" / "{Period} · {GSTIN}" / chips: run state, is-stale, draft-not-filed. |
| 4 | "New reconciliation". |
| 5 | Change period/GSTIN, filter by state, export run index. |
| 6 | KPI row; trend chart; run table; right detail panel. |
| 7 | Matched value ratio, matched count ratio, open exceptions, runs awaiting review, last run time. Ratios show numerator and denominator. |
| 8 | Run: created at, created by, period, GSTIN, books rows, 2B rows, matched, exceptions, state (draft, in review, signed off, superseded), reviewer. |
| 9 | State filter, creator filter, date range; text search disabled unless run labels exist. |
| 10 | Six-period matched-value ratio line with exception count bars; both axes labelled; missing periods are gaps, not zeros. |
| 11 | Run summary: category breakdown with counts and values, unresolved count, next action. |
| 12 | "Supersede run" confirmation (FM, Reviewer) requires a reason and explains that the old run becomes read-only. |
| 13 | "No reconciliations for {period}" with import guidance and a link to REC-02. |
| 14 | KPI and table skeletons; chart skeleton with axes only. |
| 15 | Per-widget retry; a failed trend does not block the run table. |
| 16 | Without `recon.read`, group hidden and URL denied. |
| 17 | A completed run navigates to REC-03 with a summary toast. |
| 18 | KPIs 2×2; table becomes cards; detail panel becomes a route. |
| 19 | Proposed: `GET /api/v1/reconciliation/runs`. Runs do not persist today; `POST /reconcile` is ephemeral and returns no run id. |
| 20 | Row opens REC-03; "New" opens REC-02 with period and GSTIN prefilled. |

### REC-02 · New Reconciliation — `/app/reconciliation/new`

| # | Specification |
|---|---|
| 1 | Validate two files and execute a deterministic reconciliation for a stated period and GSTIN. |
| 2 | `recon.run`; FM, Accountant. |
| 3 | "New Reconciliation" / "Books and GSTR-2B for {Period} · {GSTIN}" / chips: processing mode (ephemeral or retained), tolerance from server config. |
| 4 | "Run reconciliation". |
| 5 | Save draft configuration (P), validate files without running, download CSV template. |
| 6 | Stepper (Period, Books, GSTR-2B, Review); file panes side by side; validation summary; run summary. |
| 7 | Staged file sizes, parsed row counts (after validation), detected columns, blocking issues. |
| 8 | Books pane and 2B pane: file, rows, required columns present, period coverage, issues. Validation issue list: file, row, column, message. |
| 9 | No search; filter issues by severity. |
| 10 | None. |
| 11 | Column mapping review when headers are recognisable but not exact; the user confirms, nothing is guessed silently. |
| 12 | "Run" confirmation restates period, GSTIN, row counts and tolerance, and states whether results will be retained. |
| 13 | Empty stepper with template downloads and column requirements. |
| 14 | Upload and parse progress is byte/row based; the run stage lists real pipeline steps (parse, match, classify, compile). |
| 15 | Per-file validation errors with row and column; the run cannot start while blocking issues exist. |
| 16 | Without `recon.run`, the page is read-only and explains the required permission. |
| 17 | On success, navigate to REC-03; the run id is required for persisted mode. In ephemeral mode the result is shown once and the UI states it will not be retrievable after leaving. |
| 18 | Stepper becomes vertical; file panes stack; sticky run bar. |
| 19 | Live: `POST /reconcile` (multipart `purchase_register`, `gstr2b`, `tolerance`, `format`). L+ unauthenticated. Proposed: `POST /api/v1/reconciliation/runs`, `POST /api/v1/reconciliation/validate`. |
| 20 | Success goes to REC-03 in retained mode, or an unsaved-result view with an explicit export prompt in ephemeral mode. |

### REC-03 · Run Summary — `/app/reconciliation/runs/:runId`

| # | Specification |
|---|---|
| 1 | Explain the outcome of one run: what matched, what did not, and what the deterministic engine concluded. |
| 2 | `recon.read`; FM, Accountant, Reviewer, Approver, Auditor. |
| 3 | "Reconciliation · {Period}" / "Run {short id} · {GSTIN} · created {time}" / chips: run state, tolerance, engine version. |
| 4 | Context-dependent: "Review exceptions" while open; "Review and sign off" when zero blockers remain; "Open draft" after sign-off. |
| 5 | Export CSV, supersede run, compare with previous run. |
| 6 | Header; summary ratios; stacked ratio bar; category table; Table 4 preview; run metadata rail. |
| 7 | Books value, 2B value, matched value, matched count, exception count, unresolved count. Each shows the exact denominator. |
| 8 | Ten category rows: label, count, books value, 2B value, difference, open items, recommended action. |
| 9 | Category filter; severity filter; text search over supplier name only. |
| 10 | Horizontal stacked bar of matched vs exception value; no pie charts. Category composition bar with direct labels. |
| 11 | Category row opens a preview of the first five exceptions with "Open all". |
| 12 | Export confirmation states whether raw invoice rows are included and who may open the file. |
| 13 | Not applicable for a valid run id; an invalid id renders 404. |
| 14 | Ratio and category skeletons; Table 4 skeleton. |
| 15 | Region-level retry; export failure is reported without invalidating the run. |
| 16 | Cross-tenant run ids return 404; same-tenant insufficient permission returns the permission state. |
| 17 | Sign-off state changes are reflected immediately with actor and time. |
| 18 | Ratio bar remains horizontal and full width; category table becomes cards with the difference prominent. |
| 19 | Proposed: `GET /api/v1/reconciliation/runs/:id`, `/summary`, `/export`. Live `POST /reconcile` returns equivalent JSON but no persistent id. |
| 20 | "Review exceptions" → REC-06; "Table 4" → GC-04 with the run preselected. |

### REC-04 · Matching Results — `/app/reconciliation/runs/:runId/matching`

| # | Specification |
|---|---|
| 1 | Inspect matched pairs and the evidence used to match them, including normalisation and typo tolerance. |
| 2 | `recon.read`; FM, Accountant, Reviewer. |
| 3 | "Matching Results" / "Run {short id} · {matched} matched of {total}" / chips: engine version, tolerance. |
| 4 | Open the first unmatched pair. |
| 5 | Toggle matched/unmatched, download the filtered view, copy pair reference. |
| 6 | Filter bar; virtualised table; right pair detail; keyboard row navigation. |
| 7 | Matched, unmatched books, unmatched 2B, matched by pass (exact, normalised, typo, manual). |
| 8 | Pair, supplier GSTIN, invoice, date, books value, 2B value, difference, match pass, confidence, state. |
| 9 | Match pass, difference range, supplier, GSTIN state, date range, free text on invoice suffix. |
| 10 | None; a distribution would be decorative without drill-down value. |
| 11 | Pair detail: both source rows, normalised keys, pass explanation, difference trace, exception link when applicable. |
| 12 | "Mark as unmatched" is not offered as a manual override until a governed manual-match workflow exists (PROP); no hidden mutation. |
| 13 | "No matches in this filter" with a clear-filters action; distinguishes zero matches from zero rows. |
| 14 | Virtualised skeleton rows matching the viewport count. |
| 15 | Table retry preserves filters; pair detail retry independent. |
| 16 | Permission state; no rows fetched. |
| 17 | Read-only in this phase; selection state is not persisted. |
| 18 | Columns reduce to pair, values, difference; detail becomes a full-screen route. |
| 19 | Proposed: `GET /api/v1/reconciliation/runs/:id/pairs`, `/pairs/:pairId`. Live JSON includes row-level labels but is ephemeral. |
| 20 | Exception links go to REC-07; back restores the table scroll and filter. |

### REC-05 · ITC Position — `/app/reconciliation/runs/:runId/itc`

| # | Specification |
|---|---|
| 1 | Present eligible, blocked, reversed and reclaimed ITC by tax head with the invoices behind each figure. |
| 2 | `recon.read`; FM, Reviewer, Approver, Auditor; Accountant read-only. |
| 3 | "ITC Position" / "Run {short id} · {Period}" / chips: draft, tolerance, not filed. |
| 4 | "Open GSTR-3B draft" when the run is signed off; otherwise "Review exceptions". |
| 5 | Switch value basis (books, 2B, difference), export ITC summary, open reconciliation report. |
| 6 | Headline totals; head-by-head table; composition chart; category drill-down; evidence rail. |
| 7 | Net ITC, IGST, CGST, SGST/UTGST, CESS, ineligible, reversed. Always show the arithmetic sign and the basis. |
| 8 | Head, eligible, blocked, reversed, reclaimed, net, source categories. Row click filters the evidence list. |
| 9 | Tax head, category, eligibility state, value basis. |
| 10 | Grouped bar by tax head (eligible, blocked, reversed); values labelled; zero-height bars are labelled zero. |
| 11 | Evidence list for the selected head: invoice, supplier, date, amount, category, reason. |
| 12 | "View calculation trace" drawer showing the deterministic steps and inputs; no editable numbers. |
| 13 | "No ITC in this run" only when the run genuinely contains none; otherwise the page is not reachable before a run exists. |
| 14 | Total and table skeletons; chart axes render before data. |
| 15 | Head-level retry; totals are not shown if the underlying rows failed. |
| 16 | Permission state with no monetary values. |
| 17 | Read-only; the only action is navigation to the draft. |
| 18 | Table becomes head cards; chart scrolls horizontally with direct labels retained. |
| 19 | Proposed: `GET /api/v1/reconciliation/runs/:id/itc`. Live `POST /reconcile` returns `tax_by_label` and `draft_3b`, not a per-head ITC endpoint. |
| 20 | "Open GSTR-3B draft" creates or opens the draft from this run (GC-04) and preserves the head filter as a query parameter. |

### REC-06 · Exception Management — `/app/reconciliation/runs/:runId/exceptions`

| # | Specification |
|---|---|
| 1 | Resolve, assign or escalate the ten reconciliation exception categories with evidence and reasons. |
| 2 | `recon.review` to act; `recon.read` to view; FM, Accountant, Reviewer; Approver read-only. |
| 3 | "Exception Management" / "{open} open · {period} · {GSTIN}" / chips: blocking count, aging threshold. |
| 4 | "Assign to me" for the selected exceptions. |
| 5 | Bulk assign, bulk resolve (only where a category permits), export filtered list. |
| 6 | Category rail with counts; filter bar; table; right detail panel; bulk action bar appears on selection. |
| 7 | Open, resolved, held, disputed, overdue, total value at risk. |
| 8 | Category, supplier, invoice, books value, 2B value, difference, age, assignee, state, blocking flag. |
| 9 | All ten categories, state, assignee, age, value range, supplier search, blocking only. |
| 10 | Category distribution bar; no trend until exception history exists. |
| 11 | Detail: both rows, explanation, statutory reference, recommended action, decision history. |
| 12 | Resolve modal: resolution type (corrected in books, accepted 2B, held for evidence, disputed), reason required, evidence attachment when available. |
| 13 | "No exceptions in this category" with a link back to the summary; zero is a real outcome. |
| 14 | Category counts skeleton; table skeleton. |
| 15 | Bulk operations return per-item results; partial success is never reported as complete. |
| 16 | Without `recon.review`, checkboxes and action bar are absent. |
| 17 | Resolution updates the row, decrements counts and writes an audit event with actor and reason. |
| 18 | Category rail becomes a horizontal scroller; table becomes cards; decision modal becomes a full-screen sheet. |
| 19 | Proposed: `GET /api/v1/reconciliation/runs/:id/exceptions`, `PATCH /api/v1/exceptions/:id`, `POST /api/v1/exceptions/bulk`. No persistent exceptions exist. |
| 20 | Row opens REC-07; resolving advances to the next open exception in the filtered list when the user chose "Save and next". |

### REC-07 · Exception Detail — `/app/reconciliation/runs/:runId/exceptions/:exceptionId`

| # | Specification |
|---|---|
| 1 | Decide one exception with complete evidence and an auditable reason. |
| 2 | `recon.read` to view; `recon.review` to decide. |
| 3 | "{Category label} · {supplier}" / invoice and period / chips: blocking, age, state, run id. |
| 4 | "Record decision". |
| 5 | Assign, add comment, open source document, copy reference. |
| 6 | Header; two-row comparison (books, 2B); difference trace; explanation and statutory reference; decision form; history timeline. |
| 7 | Books value, 2B value, absolute difference, tolerance, days open. |
| 8 | Comparison table with field-level differences highlighted; only differing fields are emphasised, not coloured as errors. |
| 9 | No search. |
| 10 | None. |
| 11 | Source document preview when a document record is linked; otherwise an honest "Source document not retained" notice. |
| 12 | Decision modal: resolution type, reason, evidence reference, optional note; confirmation restates the financial effect. |
| 13 | Not applicable for a valid id; invalid ids render 404. |
| 14 | Comparison skeleton; explanation skeleton. |
| 15 | Decision failure keeps the form values and blocks navigation. |
| 16 | Read-only role sees the full evidence but no decision controls. |
| 17 | Decision recorded: state chip changes, history appends, counts update on return. |
| 18 | Comparison stacks with field labels repeated; decision form becomes a sticky bottom sheet. |
| 19 | Proposed: `GET /api/v1/exceptions/:id`, `POST /api/v1/exceptions/:id/decisions`. |
| 20 | After saving, return to REC-06 with filters preserved, or advance per the user's "Save and next" choice. |

### REC-08 · Review and Sign-off — `/app/reconciliation/runs/:runId/review`

| # | Specification |
|---|---|
| 1 | Confirm exceptional items are resolved and sign the run off as the reviewer, enabling GSTR-3B preparation. |
| 2 | `recon.signoff`; Reviewer; Approver read-only; preparer cannot sign off their own run. |
| 3 | "Review and Sign-off" / "Run {short id} · {Period}" / chips: blockers, preparer, separation-of-duties check. |
| 4 | "Sign off run" (disabled until blockers are zero). |
| 5 | Return for correction, download the review pack, view decision history. |
| 6 | Readiness checklist; unresolved exception summary; sign-off attestation; audit preview. |
| 7 | Resolved percentage, unresolved blockers, exceptions without evidence, reviewer independence. |
| 8 | Blocker list: exception, category, value, reason unresolved, link. Completed decisions list: exception, decision, actor, time. |
| 9 | Blocker type and category filters. |
| 10 | None. |
| 11 | Decision evidence for the selected blocker. |
| 12 | Attestation modal: statement text, scope, consequence ("the run becomes read-only; a correction requires a superseding run"), reason and confirmation. |
| 13 | "No run selected" is unreachable through navigation; a missing run renders 404. |
| 14 | Checklist skeleton. |
| 15 | Sign-off failure preserves the attestation and shows the server reason (for example a concurrent decision). |
| 16 | Preparer viewing their own run sees the page read-only with an explicit separation-of-duties notice. |
| 17 | Sign-off shows the recorded reviewer, timestamp and immutable run state. |
| 18 | Checklist and lists stack; attestation becomes a full-screen sheet. |
| 19 | Proposed: `GET /api/v1/reconciliation/runs/:id/readiness`, `POST /api/v1/reconciliation/runs/:id/signoff`. The four-eyes model is BLOCKED by v3.5 G1 critical defect D-04. |
| 20 | After sign-off, navigate to GC-04 with the run preselected; the run page becomes read-only. |

---

## 10. GST Compliance group

All compliance pages carry the "DRAFT — NOT FILED" marker whenever a draft is open. Outward supplies, reverse charge (4(A)(3)), interest and late fee are not computed by the current engine and are shown as unavailable, never as zero.

### GC-01 · Compliance Dashboard — `/app/compliance`

| # | Specification |
|---|---|
| 1 | One period view of return readiness: draft state, ITC position, reversals, blockers and upcoming dates. |
| 2 | `compliance.read`; Owner, FM, GP, Reviewer, Approver, Auditor. |
| 3 | "GST Compliance" / "{Period} · {GSTIN} · {FY}" / chips: draft-not-filed, blocking validation errors, filing integration absent. |
| 4 | "Prepare GSTR-3B" when no draft exists; "Continue draft" when one does. |
| 5 | Open ITC eligibility, open reversal analysis, view calendar, export status summary. |
| 6 | Status banner; KPI row; readiness checklist; Table 4 summary; deadlines rail. |
| 7 | Net ITC payable, eligible ITC, reversals, draft completeness, days to due date. Due date comes from the compliance calendar configuration, not a hardcoded statutory claim. |
| 8 | Readiness list: obligation, status, owner, blocker, last updated. Table 4 rows with labels and amounts. |
| 9 | GSTIN and period from context; obligation filter. |
| 10 | Table 4 composition bar (eligible, reversal, net); no projection or forecast chart. |
| 11 | Row detail with lineage to the reconciliation run or input. |
| 12 | "Create draft" confirmation states the source run and that only Table 4 is compiled. |
| 13 | "No draft for {period}" with a prerequisite checklist: signed-off run, ITC review, reversal review. |
| 14 | KPI and checklist skeletons. |
| 15 | Per-section retry; draft creation failure leaves the dashboard intact. |
| 16 | Without `compliance.read`, group hidden and URL denied. |
| 17 | Draft creation navigates to GC-04 and shows the draft marker immediately. |
| 18 | KPIs 2×2; readiness becomes a checklist; Table 4 becomes stacked cards. |
| 19 | Proposed: `GET /api/v1/compliance/status`. Depends on persisted runs, drafts and calendar config (all P). |
| 20 | "Prepare" → GC-04; draft id in URL afterwards. |

### GC-02 · ITC Eligibility — `/app/compliance/itc-eligibility`

| # | Specification |
|---|---|
| 1 | Show which input tax credit is eligible, blocked or conditional, with the invoice and reason for each determination. |
| 2 | `compliance.read`; FM, GP, Reviewer; Accountant read-only. |
| 3 | "ITC Eligibility" / "{Period} · {GSTIN}" / chips: basis (books/2B), rule set version, pending legal verification where applicable. |
| 4 | "Open reversal analysis" for blocked items requiring reversal. |
| 5 | Switch basis, export eligibility list, filter to blocked. |
| 6 | Summary by head; eligibility table; evidence panel; rule reference rail. |
| 7 | Eligible, blocked, conditional, unclassified. Unclassified is shown explicitly because silently treating it as eligible would be a financial error. |
| 8 | Invoice, supplier, GSTIN, date, head, amount, eligibility, reason code, rule reference, source. |
| 9 | Eligibility state, tax head, supplier, reason code, date range, amount range. |
| 10 | Stacked bar by head and eligibility state. |
| 11 | Invoice evidence with both source rows and the applied rule. |
| 12 | "Why blocked?" drawer listing the rule, the evidence used and the legal verification state. |
| 13 | "No ITC records" with a link to reconciliation, not an empty zero table. |
| 14 | Summary and table skeletons. |
| 15 | Inline retry; a failed rule-reference lookup marks references unavailable rather than dropping them. |
| 16 | No monetary values are fetched without permission. |
| 17 | Read-only; navigation to reversals is the only state change. |
| 18 | Table becomes cards with eligibility chip first. |
| 19 | Proposed: `GET /api/v1/compliance/itc-eligibility`. Deterministic classification exists in `recon/gstr3b.py` but is not exposed per invoice. |
| 20 | "Open reversal analysis" carries the blocked filter to GC-03. |

### GC-03 · Reversal Analysis — `/app/compliance/reversals`

| # | Specification |
|---|---|
| 1 | Quantify reversals and re-claims with the evidence that triggered them, without inventing statutory interest. |
| 2 | `compliance.read`; FM, GP, Reviewer. |
| 3 | "Reversal Analysis" / "{Period} · {GSTIN}" / chips: rules applied, interest not computed, legal verification pending. |
| 4 | "Add to draft" when the draft is open and the reviewer permits. |
| 5 | Filter by rule, export reversal list, open the related exception. |
| 6 | Rule summary cards; reversal table; calculation trace panel; interest notice. |
| 7 | Reversal amount by rule, reclaimed amount, net reversal, items without evidence. |
| 8 | Rule (for example Rule 37, blocked credit, duplicate), invoice, head, amount, trigger, evidence state, status. |
| 9 | Rule, status, supplier, date range, head. |
| 10 | Reversal by rule bar with direct labels. |
| 11 | Trace: inputs, dates, arithmetic, rule reference; all values read-only. |
| 12 | "Add to draft" confirmation restates the amount and the draft it affects; no silent mutation. |
| 13 | "No reversals identified" with an explanation of which conditions were checked. |
| 14 | Cards and table skeletons. |
| 15 | Per-rule retry; trace failure disables "Add to draft" for that row. |
| 16 | Read-only role sees amounts only if `compliance.read` includes financial values; otherwise masked. |
| 17 | Addition to draft records the source and updates the draft; a toast links to GC-05. |
| 18 | Rule cards stack; table becomes cards; trace becomes full-screen. |
| 19 | Proposed: `GET /api/v1/compliance/reversals`, `POST /api/v1/compliance/drafts/:id/reversals`. `compile_table4` produces 4(B)(1)/(2) but no reversal record exists. |
| 20 | After adding, stay on the page with a link; navigating to the draft is explicit. |

### GC-04 · GSTR-3B Preparation — `/app/compliance/gstr3b`

| # | Specification |
|---|---|
| 1 | Compile Table 4 from deterministic results, resolve validation blockers and submit the draft for review. |
| 2 | `compliance.draft`; FM; Reviewer can open but not prepare when separation of duties applies. |
| 3 | "GSTR-3B Preparation" / "{Period} · {GSTIN}" / chips: DRAFT — NOT FILED, source run, validation state. |
| 4 | "Submit for review" (disabled while blocking errors exist). |
| 5 | Save draft, validate, export watermarked PDF/CSV, compare with previous period (when data exists). |
| 6 | Source banner; Table 4 editable structure (amounts read-only); validation panel; lineage rail; actions. |
| 7 | Net ITC payable, total reversals, draft version, blocking errors, warnings. |
| 8 | Table 4 rows with statutory labels: 4(A)(5), 4(B)(1), 4(B)(2), 4(C), 4(D)(1), 4(D)(2). Columns: label, description, IGST, CGST, SGST/UTGST, CESS, source. |
| 9 | No search; validation filter by severity; source filter by run. |
| 10 | Table 4 composition bar only; no forecast. |
| 11 | Row lineage: which exceptions and invoices contributed, with a trace link. |
| 12 | Submit confirmation lists blockers resolved, warnings accepted and the reviewer who will receive it. Export modal states the watermark and that filing is not supported. |
| 13 | "Cannot prepare yet" when no signed-off run exists, naming the prerequisite. |
| 14 | Table skeleton with labels; validation skeleton. |
| 15 | Validation failure keeps the draft and shows the server's error codes; submission failure keeps the page state. |
| 16 | Without `compliance.draft`, the page is read-only and the submit action is absent. |
| 17 | Submission moves the draft to `PENDING_REVIEW`, shows the assigned reviewer and locks amounts. |
| 18 | Table scrolls horizontally with a frozen label column; validation becomes a bottom sheet. |
| 19 | Live arithmetic subset: `POST /reconcile` returns `draft_3b`. No draft persistence, validation endpoint or submit endpoint exists. Proposed: `POST /api/v1/compliance/gstr3b/drafts`, `POST /:id/validate`, `POST /:id/submit`. |
| 20 | After submission, navigate to GC-05; the draft remains accessible from the dashboard. |

### GC-05 · GSTR-3B Draft Detail — `/app/compliance/gstr3b/:draftId`

| # | Specification |
|---|---|
| 1 | A permanent, auditable record of one draft: lineage, validation, decisions, approvals and exports. |
| 2 | `compliance.read`; FM, Reviewer, Approver, Auditor. |
| 3 | "GSTR-3B Draft · {Period}" / "{GSTIN} · version {n}" / chips: DRAFT — NOT FILED, state, age. |
| 4 | Contextual: "Review" for Reviewer, "Approve" for Approver, "Export" when approved. |
| 5 | View lineage, download watermarked copy, open audit record, compare versions. |
| 6 | Header; Table 4 read-only; validation summary; approval timeline; evidence appendix; metadata rail. |
| 7 | Net ITC, reversals, draft version, approvals completed, days since submission. |
| 8 | Amount rows as in GC-04; decision table: actor, role, action, timestamp, reason, evidence version. |
| 9 | Decision filter; version selector. |
| 10 | None. |
| 11 | Audit event detail with request ID and immutable hash where available. |
| 12 | Export modal; approval actions occur on GV-03, not here, to keep one decision surface. |
| 13 | Not applicable for a valid id. |
| 14 | Table and timeline skeletons. |
| 15 | Region retry; a failed timeline does not hide amounts. |
| 16 | Cross-tenant id returns 404. |
| 17 | State changes appear with actor and timestamp; the draft becomes read-only after approval. |
| 18 | Timeline collapses to a summary; table scrolls. |
| 19 | Proposed: `GET /api/v1/compliance/gstr3b/drafts/:id`, `/versions`, `/export`. |
| 20 | "Review/Approve" opens the linked GV-03 approval; back returns to the draft. |

### GC-06 · Compliance Calendar — `/app/compliance/calendar`

| # | Specification |
|---|---|
| 1 | Show configured statutory and internal dates per GSTIN with the status of each obligation. |
| 2 | All roles with `compliance.read`; Auditor read-only. |
| 3 | "Compliance Calendar" / "{FY} · {GSTIN or All GSTINs}" / chips: calendar source, timezone (IST). |
| 4 | "Add internal deadline" (Admin, FM). |
| 5 | Month/quarter toggle, export calendar (ICS), filter by GSTIN. |
| 6 | Month grid plus list; selected-day detail; obligation status legend. |
| 7 | Upcoming 30 days, overdue, drafts unfiled, internal deadlines this week. |
| 8 | Date, obligation, GSTIN, due date, status, owner, linked draft. |
| 9 | GSTIN, obligation type, status, date range. |
| 10 | None; a calendar is the visualisation. |
| 11 | Day detail listing obligations and actions. |
| 12 | Internal-deadline modal; deletion requires confirmation and does not affect statutory dates. |
| 13 | "No dates configured" with an Admin link and an explanation that statutory dates are configuration, not generated claims. |
| 14 | Grid skeleton with weekday headers. |
| 15 | Inline retry; the list remains if the grid fails. |
| 16 | Without `compliance.read`, hidden. |
| 17 | New internal deadline appears immediately with its owner. |
| 18 | Grid becomes an agenda list below 768; day detail becomes a sheet. |
| 19 | Proposed: `GET /api/v1/compliance/calendar`. No calendar configuration exists. Statutory due dates must come from an approved configuration source, never hardcoded in the frontend. |
| 20 | Obligation click opens the linked draft or run. |

---

## 11. Reports and Analytics group

Reports are derived artefacts. Every report names its source run, generation time, period and GSTIN, and states whether the underlying run is signed off. A report generated from an unsigned run is watermarked "UNREVIEWED".

### RA-01 · Reports Library — `/app/reports`

| # | Specification |
|---|---|
| 1 | Catalogue every available report with its source, availability and last generation. |
| 2 | `reports.read`; FM, GP, Reviewer, Approver, Auditor. |
| 3 | "Reports" / "Reports for {Organisation}" / chips: data-as-of time. |
| 4 | Open the most recently used report. |
| 5 | Search the catalogue, filter by category, mark favourites. |
| 6 | Category tabs; report cards grouped by family; recent reports rail. |
| 7 | Available reports, generated this period, reports blocked by missing data. |
| 8 | Report name, description, source data, required state, last generated, availability. |
| 9 | Text search over names and descriptions; category filter; availability filter. |
| 10 | None. |
| 11 | Report detail: inputs, required permissions, output formats, provenance statement. |
| 12 | None. |
| 13 | "No reports available" only if the catalogue is empty, which would indicate a deployment fault; normal empty state names the missing source data. |
| 14 | Card skeletons. |
| 15 | Catalogue retry. |
| 16 | Permission state; no catalogue rows. |
| 17 | Not applicable. |
| 18 | Cards 2-up then 1-up. |
| 19 | Proposed: `GET /api/v1/reports/catalogue` (server-driven so availability is honest). |
| 20 | Card opens the specific report route. |

### RA-02 · Reconciliation Report — `/app/reports/reconciliation`

| # | Specification |
|---|---|
| 1 | Produce a period reconciliation report from a signed-off run, suitable for internal review and audit. |
| 2 | `reports.read`; `reports.export` for downloads; FM, Reviewer, Approver, Auditor. |
| 3 | "Reconciliation Report" / "{Period} · {GSTIN} · run {short id}" / chips: run state, watermark state. |
| 4 | "Generate report" when not yet generated; "Download" when current. |
| 5 | Change run, include/exclude raw rows (permitted roles), view provenance. |
| 6 | Configuration bar; preview 70%; provenance rail 30%. |
| 7 | Totals: books, 2B, matched, exceptions, unresolved value. |
| 8 | Preview sections: summary, category breakdown, exception appendix, methodology. |
| 9 | Run selector limited to runs the user may read. |
| 10 | Category bar duplicated from the run summary; no new computation. |
| 11 | Provenance: engine version, tolerance, input hashes, generator, time. |
| 12 | Download modal selects format (CSV, PDF) and states inclusions and retention. |
| 13 | "Select a run" with a list of eligible runs; no report can be generated without one. |
| 14 | Preview skeleton preserving section headings. |
| 15 | Generation failure reports the failing stage and leaves configuration intact. |
| 16 | No raw-row download without `reports.export` plus the raw-data permission. |
| 17 | Generated report appears with a timestamp and a link to the export record. |
| 18 | Preview and rail stack. |
| 19 | Proposed: `POST /api/v1/reports/reconciliation`, `GET /api/v1/reports/:id`. No report generation exists. |
| 20 | Download records appear in RA-06. |

### RA-03 · ITC Summary — `/app/reports/itc-summary`

| # | Specification |
|---|---|
| 1 | Summarise ITC by head, category and eligibility for a period, reconciling to the GSTR-3B Table 4 totals. |
| 2 | `reports.read`; FM, GP, Reviewer, Auditor. |
| 3 | "ITC Summary" / "{Period} · {GSTIN}" / chips: source run, draft linkage, unreviewed watermark if applicable. |
| 4 | Export summary. |
| 5 | Switch basis, compare with previous period, open the draft. |
| 6 | Head totals; matrix table (category × head); reconciliation-to-Table-4 panel; provenance. |
| 7 | Eligible, blocked, reversed, reclaimed, net; variance to draft (must be zero or explained). |
| 8 | Category rows × tax-head columns with totals; variance row. |
| 9 | Category and head filters. |
| 10 | Grouped bar by head; variance waterfall only when a draft exists. |
| 11 | Cell detail listing contributing invoices. |
| 12 | Export modal. |
| 13 | "No data for this period" with prerequisite links. |
| 14 | Matrix skeleton. |
| 15 | Retry per panel; variance is hidden if either side failed, never shown as zero. |
| 16 | Financial values masked without permission. |
| 17 | Export recorded. |
| 18 | Matrix scrolls horizontally with frozen first column; cell detail becomes a sheet. |
| 19 | Proposed: `GET /api/v1/reports/itc-summary`. Derived from `compile_table4` output, which is live only per request. |
| 20 | Variance cell links to the draft row that differs. |

### RA-04 · Exception Aging — `/app/reports/exception-aging`

| # | Specification |
|---|---|
| 1 | Show unresolved exceptions by age, owner and category to drive closure before period end. |
| 2 | `reports.read`; FM, Reviewer. |
| 3 | "Exception Aging" / "{Period range} · {GSTIN}" / chips: aging buckets, data-as-of. |
| 4 | Export aging report. |
| 5 | Change bucket boundaries (within server-allowed options), filter by owner. |
| 6 | Bucket summary; stacked aging chart; table by category and owner; detail panel. |
| 7 | 0–7, 8–14, 15–30, 31+ days; overdue count; unassigned count. |
| 8 | Category, owner, bucket counts, total value, oldest item, blocking count. |
| 9 | Category, owner, bucket, blocking, period range. |
| 10 | Stacked horizontal bars by category, buckets as segments with direct labels. |
| 11 | Bucket drill-down list. |
| 12 | Export modal. |
| 13 | "No open exceptions" with the aging definition shown. |
| 14 | Chart and table skeletons. |
| 15 | Retry; chart hidden if the table dataset failed. |
| 16 | Permission state. |
| 17 | Export recorded. |
| 18 | Chart becomes a table below 768. |
| 19 | Proposed: `GET /api/v1/reports/exception-aging`. Requires persistent exceptions with decision timestamps (P). |
| 20 | Drill-down opens REC-06 prefiltered. |

### RA-05 · Vendor Analytics — `/app/reports/vendor-analytics`

| # | Specification |
|---|---|
| 1 | Identify suppliers with recurring mismatches, GSTIN problems or ITC risk. |
| 2 | `reports.read`; FM, GP. |
| 3 | "Vendor Analytics" / "{Period range} · {GSTIN}" / chips: minimum sample size, data-as-of. |
| 4 | Export vendor report. |
| 5 | Sort by risk, filter by category, open supplier detail. |
| 6 | KPI row; ranked table; trend panel; supplier detail drawer. |
| 7 | Suppliers analysed, suppliers with open exceptions, mismatch rate, GSTIN-issue count. Percentages always show the denominator. |
| 8 | Supplier, GSTIN, invoices, matched rate, top category, open exceptions, value at risk, last activity. |
| 9 | Category, GSTIN state, minimum invoices, search by supplier name. |
| 10 | Scatter of invoice volume vs mismatch rate only when ≥ 20 suppliers; otherwise ranked bars. |
| 11 | Supplier detail: category history, GSTIN checks, linked exceptions. |
| 12 | None. |
| 13 | "Not enough data" with the minimum sample explanation, not an empty ranking. |
| 14 | Table and KPI skeletons. |
| 15 | Retry; supplier drawer retries independently. |
| 16 | Permission state; supplier names are themselves sensitive, so no rows are fetched. |
| 17 | Read-only. |
| 18 | Scatter is replaced by the ranked table; drawer becomes a route. |
| 19 | Proposed: `GET /api/v1/reports/vendors`. No supplier aggregate exists. |
| 20 | Supplier opens a prefiltered Exception Management or Document Workspace view. |

### RA-06 · Export Center — `/app/reports/exports`

| # | Specification |
|---|---|
| 1 | Track every generated export: what it contains, who requested it, when it expires and whether it succeeded. |
| 2 | `reports.export`; FM, Accountant, Reviewer; Auditor read-only. |
| 3 | "Export Center" / "Generated files for {Organisation}" / chips: retention window, encryption state. |
| 4 | Download the most recent completed export. |
| 5 | Filter by type and requester, revoke a link, re-run a failed export. |
| 6 | Filter bar; export table; detail rail; retention notice. |
| 7 | Completed, processing, failed, expiring in 24 hours. |
| 8 | File name, type, period, GSTIN, requested by, requested at, size, status, expires at. |
| 9 | Type, status, requester, date range. |
| 10 | None. |
| 11 | Export detail: contents summary, row count, hash, audit event. |
| 12 | Download confirmation for files containing raw invoice rows; revoke confirmation. |
| 13 | "No exports yet" with links to reports. |
| 14 | Table skeleton. |
| 15 | Per-row retry for failed exports; download failure shows an expired-link state with a re-run action. |
| 16 | Without export permission, the page is absent from the group. |
| 17 | Re-run creates a new export record; it never overwrites the old one. |
| 18 | Table becomes cards; detail becomes a sheet. |
| 19 | Proposed: `GET /api/v1/exports`, `POST /api/v1/exports/:id/rerun`, `DELETE /api/v1/exports/:id/link`. No export service exists. |
| 20 | Download stays on the page and records access in the audit log. |

---

## 12. Knowledge Intelligence group

Knowledge pages expose the statutory corpus. They never display a document as "current law" without effective dates, and they never show a rate table: rates remain `LEGAL_VERIFICATION_PENDING` in the source design.

### KI-01 · Knowledge Overview — `/app/knowledge`

| # | Specification |
|---|---|
| 1 | State what the assistant knows: corpus size, coverage, freshness and ingestion health. |
| 2 | `knowledge.read`; Owner, Admin, GP; Auditor read-only. |
| 3 | "Knowledge Intelligence" / "Indexed statutory sources" / chips: corpus date, freshness in days, embedding model. |
| 4 | "Run ingestion" for Admin; "Inspect retrieval" for GP and Admin. |
| 5 | Open source library, view freshness history, download coverage summary. |
| 6 | Freshness banner; KPI row; coverage by document type; recent ingestion table; gaps panel. |
| 7 | Documents, sections, chunks, corpus date, days since newest source. Freshness comes from `ingest/freshness.py` when wired; the current value is only available through `/ready`. |
| 8 | Recent ingestion: manifest, started, finished, documents added/updated/removed, result. |
| 9 | Document type and date filters. |
| 10 | Coverage bar by document type with counts; no "completeness percentage" unless a defined denominator exists. |
| 11 | Gap detail: topics with no indexed source, derived from real coverage queries, never invented. |
| 12 | Ingestion confirmation restates the manifest and that removed documents leave the index. |
| 13 | "No corpus indexed" with ingestion instructions and a warning that the assistant will refuse questions. |
| 14 | KPI skeletons; freshness banner skeleton. |
| 15 | `/ready` unavailable shows "Corpus status unavailable", never a guessed date. |
| 16 | Without `knowledge.read`, group hidden. |
| 17 | Ingestion completion shows counts and links to the job. |
| 18 | KPI 2×2; tables become cards. |
| 19 | Live subset: `/ready` returns `corpus_date` and `corpus_freshness_days`. Proposed: `GET /api/v1/knowledge/overview`, `/ingestions`. `documents`/`chunks` exist but no API. |
| 20 | "Run ingestion" goes to KI-05; source library goes to KI-02. |

### KI-02 · Source Library — `/app/knowledge/sources`

| # | Specification |
|---|---|
| 1 | Browse every indexed document with type, dates, hash and chunk count. |
| 2 | `knowledge.read`; GP, Admin, Owner; FM read-only. |
| 3 | "Source Library" / "{count} indexed documents" / chips: corpus date, source types. |
| 4 | Open the newest source. |
| 5 | Filter by type and in-force state, copy document hash, open source URL. |
| 6 | Filter bar; table; detail rail with metadata and section list. |
| 7 | In force, superseded, not yet effective, missing effective date. |
| 8 | Title, type, issuer, effective from, effective to, chunks, hash (truncated), indexed at. |
| 9 | Type, in-force state, issuer, effective date range, title search. |
| 10 | None. |
| 11 | Section list with chunk counts; selecting a section previews its text. |
| 12 | "Copy citation" and "Open source" only; no editing of statutory text. |
| 13 | "No sources indexed" with a link to ingestion for Admin. |
| 14 | Table skeleton. |
| 15 | Retry; source URL failure does not block metadata. |
| 16 | Permission state; titles are not fetched without permission. |
| 17 | Copy confirmation. |
| 18 | Table becomes cards; section list becomes a route. |
| 19 | Proposed: `GET /api/v1/knowledge/sources`, `GET /api/v1/knowledge/sources/:id`. Tables exist; no endpoint. |
| 20 | Row opens KI-03. |

### KI-03 · Source Detail — `/app/knowledge/sources/:sourceId`

| # | Specification |
|---|---|
| 1 | Inspect one source's metadata, sections, chunk boundaries and version lineage. |
| 2 | `knowledge.read`; GP, Admin, Owner. |
| 3 | "{Title}" / "{type} · effective {date}" / chips: in force, superseded by, hash verified. |
| 4 | "Open citation in Assistant" when the source can seed a question reference. |
| 5 | Copy hash, open original URL, view version history. |
| 6 | Header; metadata grid; section tree 35%; reader 65%. |
| 7 | Sections, chunks, effective window, supersession state. |
| 8 | Section tree: number, heading, chunks. Chunk table: index, characters, section, vector present, indexed at. |
| 9 | Section number/heading search; chunk index jump. |
| 10 | None. |
| 11 | Reader shows exact chunk text with boundaries visible; no paraphrase. |
| 12 | "View supersession lineage" drawer listing predecessors and successors from `effective_from/to`; if lineage is unavailable, the drawer says so. |
| 13 | Invalid id renders 404. |
| 14 | Tree and reader skeletons. |
| 15 | Region retry; the reader can load while the tree fails. |
| 16 | Cross-tenant or unauthorised source returns 404. |
| 17 | Read-only. |
| 18 | Tree becomes a dropdown above the reader. |
| 19 | Proposed: `GET /api/v1/knowledge/sources/:id`, `/sections`, `/chunks`. |
| 20 | "Open in Assistant" prefills a citation-scoped question only when the backend supports section scoping; otherwise it copies the citation. |

### KI-04 · Retrieval Inspector — `/app/knowledge/retrieval`

| # | Specification |
|---|---|
| 1 | Diagnose retrieval quality: candidates, scores, rerank order, expansion and final context. |
| 2 | `knowledge.read` plus `system.read` for full diagnostics; GP, Admin, Auditor read-only. |
| 3 | "Retrieval Inspector" / "Inspect how a query is retrieved" / chips: retriever mode, embedding model, reranker. |
| 4 | "Run inspection" with a query. |
| 5 | Adjust top-k within server limits, toggle hybrid retrieval when enabled, export inspection. |
| 6 | Query bar; stage pipeline (embed, retrieve, fuse, rerank, expand); candidate table; final context preview. |
| 7 | Candidates retrieved, reranked, context tokens, latency per stage. |
| 8 | Stage, rank, chunk id, document, section, vector score, FTS score, RRF score, rerank score, selected. |
| 9 | Stage filter, selected-only toggle, document filter. |
| 10 | Score comparison bars for the top 10 only; no chart when fewer than 3 candidates. |
| 11 | Chunk preview with neighbours; "why selected" explanation from pipeline flags. |
| 12 | "Export inspection" creates a diagnostic file; it contains no user question history other than the current query. |
| 13 | Empty inspector with example-shaped guidance derived from indexed section titles. |
| 14 | Per-stage skeleton with stage names. |
| 15 | Stage failure names the failing component and preserves earlier stage output. |
| 16 | Without diagnostics permission, only the final context is shown, not internal scores. |
| 17 | Inspection recorded with query hash and pipeline version for reproducibility. |
| 18 | Pipeline becomes vertical; candidate table shows the first five with expansion. |
| 19 | Proposed: `POST /api/v1/knowledge/inspect`. Retrieval exists in `rag/retriever.py` but is not exposed as an API. |
| 20 | Chunk link opens KI-03 at the section. |

### KI-05 · Ingestion Jobs — `/app/knowledge/ingestion`

| # | Specification |
|---|---|
| 1 | Track manifest ingestion runs, their document outcomes and failures. |
| 2 | `knowledge.ingest`; Admin, Owner; Auditor read-only. |
| 3 | "Ingestion Jobs" / "Corpus update history" / chips: worker status, active jobs. |
| 4 | "Run ingestion" with a manifest selection. |
| 5 | Retry failed job, download job report, compare with previous run. |
| 6 | Job table; job detail with per-document outcomes; manifest summary. |
| 7 | Added, updated, unchanged, removed, failed in the selected run. |
| 8 | Job id, manifest, started, duration, added, updated, removed, failed, status. Detail: document, action, chunks, error. |
| 9 | Status, date range, manifest search. |
| 10 | None. |
| 11 | Failure detail with the extraction stage and safe remediation. |
| 12 | Run confirmation states that removed documents will be deleted from the index in the same transaction. |
| 13 | "No ingestion runs yet" with a manifest format link. |
| 14 | Job table skeleton. |
| 15 | Job-level retry; per-document failures never mark the job successful. |
| 16 | Read-only role sees history but no run control. |
| 17 | Completion summary with counts and a link to KI-02. |
| 18 | Table becomes cards; per-document detail becomes a route. |
| 19 | Partial: arq `ingest` job and `ingest_manifest` exist (`worker.py`, `ingest/pipeline.py`); no API, no job history table. Proposed: `GET/POST /api/v1/knowledge/ingestions`. |
| 20 | Completed run links to the source library filtered to changed documents. |

---

## 13. Governance and Audit group

Governance surfaces are the product's evidence layer. They must never display an approval that was not recorded, and must never allow a user to approve their own prepared artefact. The four-eyes workflow is BLOCKED by v3.5 G1 defect D-04; these pages are specified but cannot be built on the current proposal without correction and re-audit.

### GV-01 · Governance Overview — `/app/governance`

| # | Specification |
|---|---|
| 1 | One view of approval load, control status and audit coverage. |
| 2 | `governance.read`; Owner, Admin, FM, Reviewer, Approver, Auditor. |
| 3 | "Governance and Audit" / "{Organisation} · {Period}" / chips: overdue approvals, controls failing, audit retention. |
| 4 | "Open Approval Centre" when items are waiting. |
| 5 | Open audit log, view control register, export governance summary. |
| 6 | KPI row; approval queue summary; control status table; recent decisions; audit coverage rail. |
| 7 | Pending approvals, overdue, decisions this period, artefacts lacking evidence. |
| 8 | Control: control name, state (passing, failing, not evaluated), last evaluated, owner. Recent decision: artefact, actor, action, time. |
| 9 | Control state, period, decision type. |
| 10 | Approval turnaround trend only when ≥ 5 decisions exist; otherwise counts. |
| 11 | Decision detail with evidence link. |
| 12 | None. |
| 13 | "No governance activity" with an explanation of which controls require decisions. |
| 14 | KPI and table skeletons. |
| 15 | Per-widget retry. |
| 16 | Without `governance.read`, group hidden except for roles listed. |
| 17 | Read-only. |
| 18 | KPIs 2×2; controls become cards. |
| 19 | Proposed: `GET /api/v1/governance/summary`. No approval or audit model exists. |
| 20 | Queue summary opens GV-02; decision opens GV-03. |

### GV-02 · Approval Centre — `/app/governance/approvals`

| # | Specification |
|---|---|
| 1 | The queue of artefacts awaiting review or approval, prioritised by deadline and risk. |
| 2 | `governance.review` or `governance.approve`; Reviewer, Approver, Owner; FM read-only. |
| 3 | "Approval Centre" / "{count} awaiting your decision" / chips: overdue, role (reviewer/approver). |
| 4 | Open the highest-priority item. |
| 5 | Filter by type and age, view all decisions, export queue metadata. |
| 6 | Filter bar; queue table; detail rail with evidence summary and prior decisions. |
| 7 | Awaiting review, awaiting approval, overdue, returned for correction. |
| 8 | Artefact, type, period, prepared by, submitted at, due, state, your required action. |
| 9 | Type (reconciliation, GSTR-3B, reversal set), state, period, preparer, age. |
| 10 | None. |
| 11 | Evidence summary with blockers, unresolved exceptions and calculation trace link. |
| 12 | "Return for correction" requires a reason; it moves the item back to the preparer and is audited. |
| 13 | "Nothing awaiting your decision" with a link to recent decisions. |
| 14 | Table skeleton. |
| 15 | Retry; queue never partially renders as complete. |
| 16 | A preparer sees their own item but cannot decide it; the action is replaced by a separation-of-duties notice. |
| 17 | A decision removes the item from the queue and shows the next one. |
| 18 | Table becomes cards; detail becomes GV-03. |
| 19 | Proposed: `GET /api/v1/approvals?assignee=me`, `POST /api/v1/approvals/:id/return`. BLOCKED on the corrected four-eyes state machine. |
| 20 | Row opens GV-03; return moves to the preparer's task list. |

### GV-03 · Approval Detail — `/app/governance/approvals/:approvalId`

| # | Specification |
|---|---|
| 1 | Decide one artefact with complete evidence, calculation trace and prior decisions. |
| 2 | `governance.review` for sign-off, `governance.approve` for approval; distinct steps and roles. |
| 3 | "{Artefact type} · {Period}" / "{GSTIN} · submitted by {name}" / chips: your stage, separation-of-duties state, due date. |
| 4 | Contextual decision: "Sign off" (Reviewer) or "Approve" (Approver), disabled when evidence is incomplete. |
| 5 | Request correction, add comment, download evidence pack. |
| 6 | Header; artefact summary; evidence checklist; calculation trace; decision history; decision panel. |
| 7 | Amounts under decision, blockers, evidence completeness, prior decision count. |
| 8 | Evidence items: name, state (verified, missing, stale), source link. Decision history: actor, role, action, time, reason. |
| 9 | Evidence filter; no free-text search inside evidence. |
| 10 | None. |
| 11 | Trace step detail with inputs and outputs, read-only. |
| 12 | Decision modal: action, attestation text, reason (required for correction/rejection), confirmation naming the financial effect and irreversibility. |
| 13 | Invalid id renders 404. |
| 14 | Evidence and trace skeletons. |
| 15 | Decision failure preserves the form and explains the server reason (stale evidence, concurrent decision, self-approval). |
| 16 | If the user prepared the artefact, the page is read-only with an explicit separation-of-duties explanation. |
| 17 | Decision records actor, role, time, request id, evidence version; the artefact state changes atomically. |
| 18 | Decision panel becomes a sticky bottom sheet; trace becomes full-screen. |
| 19 | Proposed: `GET /api/v1/approvals/:id`, `POST /api/v1/approvals/:id/decide`. BLOCKED by v3.5 D-04 (unreachable recovery path) until corrected. |
| 20 | After a decision, navigate to GV-02 with the next item selected or the queue empty state. |

### GV-04 · Audit Log — `/app/governance/audit`

| # | Specification |
|---|---|
| 1 | Provide an immutable, filterable record of domain decisions and security-relevant actions. |
| 2 | `audit.read`; Owner, Admin, Auditor; Reviewer and Approver read limited scopes. |
| 3 | "Audit Log" / "{Organisation} · retention {window}" / chips: immutable, export controlled. |
| 4 | Export the filtered audit extract (permission `audit.read` plus export policy). |
| 5 | Filter by actor, action, object and date; copy event id; verify hash chain when available. |
| 6 | Filter bar; virtualised event table; event detail drawer. |
| 7 | Events in range, distinct actors, failed actions, security events. |
| 8 | Time, actor, role, action, object type, object id, result, request id, hash. No invoice amounts or document contents. |
| 9 | Date range (bounded by retention), actor, action family, result, request id. |
| 10 | Event volume by day only when the audit store exposes counts; no decorative chart. |
| 11 | Event detail: before/after state where permitted, reason, correlation id, hash verification. |
| 12 | Export modal states exactly what fields are included and that the export itself is audited. |
| 13 | "No events in this range" with the retention boundary shown. |
| 14 | Table skeleton. |
| 15 | Retry; the last successful page remains visible on pagination failure. |
| 16 | Without permission the page is absent; guessed URLs denied. |
| 17 | Export creates an audit event and an export record. |
| 18 | Table becomes cards; detail becomes a route. |
| 19 | Proposed: `GET /api/v1/audit/events`. `ask_logs` is telemetry, not a domain audit log. No audit table exists. |
| 20 | Object link navigates to the artefact only if the user still has permission; otherwise the link is inert with a tooltip. |

### GV-05 · Evidence Verification — `/app/governance/evidence`

| # | Specification |
|---|---|
| 1 | Verify extracted fields and statutory rules before they influence a decision. |
| 2 | `evidence.read`; Reviewer, Approver, GP; Owner and Admin read. |
| 3 | "Evidence Verification" / "Candidates and rules awaiting verification" / chips: pending count, legal-state warnings. |
| 4 | "Review next candidate". |
| 5 | Filter by type (field candidate, rule, source), open source, view verification history. |
| 6 | Queue 40%; evidence workspace 60%; decision bar. |
| 7 | Pending candidates, accepted, rejected, superseded; rules with `LEGAL_VERIFICATION_PENDING`. |
| 8 | Candidate: field, document, proposed value, confidence, source region, state. Rule: rule id, description, legal state, evidence link. |
| 9 | Type, state, document, date. |
| 10 | None. |
| 11 | Source evidence with hash and effective dates; for rules, the statutory reference and its verification state. |
| 12 | Accept/reject modal requires a reason; acceptance records the verifier and freezes the candidate. |
| 13 | "Nothing to verify" with a definition of what creates a candidate. |
| 14 | Queue and evidence skeletons. |
| 15 | Decision failure preserves the selection and shows the conflict reason. |
| 16 | Candidates that the user authored cannot be self-accepted where the policy forbids it. |
| 17 | Acceptance moves the candidate to `ACCEPTED` and appends history; rejection requires a reason. |
| 18 | Two panes become tabs; decision bar sticky. |
| 19 | Proposed: candidate tables are specified in v3.5 (`document_field_candidates`, corrections) but BLOCKED by G1 defects and not implemented. No endpoint exists. |
| 20 | After decision, advance to the next candidate; if none, return to GV-01. |

### GV-06 · AI Decision Trace — `/app/governance/ai-traces`

| # | Specification |
|---|---|
| 1 | Reconstruct how an answer was produced: retrieval, prompt version, model, citations and audit result. |
| 2 | `trace.read`; Owner, GP, Reviewer, Auditor; Admin read. |
| 3 | "AI Decision Trace" / "Answer {ask id}" / chips: prompt version, model, refusal state. |
| 4 | "Open source" for the top citation. |
| 5 | Copy trace id, export trace (redacted), open the original answer. |
| 6 | Header; question and answer; pipeline timeline; retrieved passages table; citation audit; metadata rail. |
| 7 | Passages retrieved, valid citations, invalid citations, completeness score, latency. |
| 8 | Passages: rank, section, score, selected, cited. Citations: label, target, valid, failing layer. |
| 9 | Passage filter; citation state filter. |
| 10 | Pipeline latency breakdown bar; no quality score that is not computed by the audit. |
| 11 | Passage preview and citation mapping. |
| 12 | Export modal with redaction notice. |
| 13 | Missing trace renders "Trace not retained" with the retention window, not an invented trace. |
| 14 | Timeline and table skeletons. |
| 15 | Retry; failed citation audit is shown as "audit unavailable", never as passing. |
| 16 | Without permission the page is absent; ask ids from other tenants return 404. |
| 17 | Read-only. |
| 18 | Timeline horizontal scroll becomes vertical; table becomes cards. |
| 19 | Partial data exists in `ask_logs` (question, answer, cited, retrieved, timings, model, prompt version); no API. Proposed: `GET /api/v1/ai/traces/:askId`. |
| 20 | "Open original answer" returns to AI-01 or AI-02 with the answer loaded read-only. |

---

## 14. Administration group

Administration configures authority; it does not exercise it. No admin screen can approve a return, edit a calculated amount or mark a GSTIN verified without an integration response.

### AD-01 · Administration Overview — `/app/admin`

| # | Specification |
|---|---|
| 1 | One view of organisation configuration health: members, GSTINs, integrations, security posture. |
| 2 | `admin.org`; Owner, Admin. |
| 3 | "Administration" / "{Organisation}" / chips: plan (if implemented), member count, verification gaps. |
| 4 | Contextual: "Invite user" when the team is incomplete; "Add GSTIN" when none exists. |
| 5 | Open organisation profile, review security posture, view integration status. |
| 6 | KPI row; configuration checklist; member summary; integration status; security posture. |
| 7 | Active members, pending invitations, active GSTINs, integrations connected, MFA coverage. |
| 8 | Checklist: item, state, owner, action. |
| 9 | No search. |
| 10 | None. |
| 11 | Checklist item detail with the consequence of leaving it unresolved. |
| 12 | None. |
| 13 | "Setup incomplete" with the checklist, never a zero-state dashboard. |
| 14 | KPI and checklist skeletons. |
| 15 | Per-section retry. |
| 16 | Without `admin.org`, group hidden. |
| 17 | Configuration changes appear immediately with an audit reference. |
| 18 | KPIs 2×2; checklist stacks. |
| 19 | Proposed: `GET /api/v1/admin/summary`. No user, membership or GSTIN model exists. |
| 20 | Checklist actions open the owning admin page. |

### AD-02 · Organisation — `/app/admin/organisation`

| # | Specification |
|---|---|
| 1 | Maintain the legal organisation profile, financial year and reporting preferences. |
| 2 | `admin.org`; Owner, Admin. |
| 3 | "Organisation" / "Legal and reporting profile" / chips: profile completeness, last change. |
| 4 | "Save changes". |
| 5 | Discard changes, view change history, transfer ownership (Owner only). |
| 6 | Sectioned form: identity, business details, financial year, preferences, danger zone. |
| 7 | None. |
| 8 | Change history: field, old, new, actor, time. |
| 9 | Section navigation; no search. |
| 10 | None. |
| 11 | Field help explains why each value is required (exports, place of supply, period selectors). |
| 12 | Financial-year change confirmation explains that it does not alter existing periods or filed data. Transfer-ownership modal requires the new owner and password re-authentication. |
| 13 | Not applicable; a missing organisation is a provisioning error, not an empty state. |
| 14 | Form skeleton with labels. |
| 15 | Field-level errors plus summary; unsaved changes are preserved. |
| 16 | Admin without `admin.org` sees read-only; ownership transfer hidden. |
| 17 | Save confirmation with the changed fields and audit id. |
| 18 | Two-column form becomes one; danger zone stays at the bottom. |
| 19 | Proposed: `GET/PATCH /api/v1/admin/organisation`. No organisation table exists. |
| 20 | Stays on the page; ownership transfer redirects to AD-04. |

### AD-03 · GSTIN Registry — `/app/admin/gstins`

| # | Specification |
|---|---|
| 1 | Register and maintain GSTINs with an honest verification state. |
| 2 | `admin.gstin`; Owner, Admin. |
| 3 | "GSTIN Registry" / "{count} registrations" / chips: verified active, format only, integration unavailable. |
| 4 | "Add GSTIN". |
| 5 | Verify (when integration exists), deactivate, view history. |
| 6 | Table; detail drawer; verification notice banner. |
| 7 | Active, inactive, format-only, verification pending. |
| 8 | GSTIN (masked in list for non-admin roles), legal name, state, registration type, verification state, added by, added at, active. |
| 9 | State, verification state, active; search by last four characters only. |
| 10 | None. |
| 11 | Detail: checksum result, state/address match, verification attempts, documents. |
| 12 | Add modal performs local format and mod-36 check, then saves as `FORMAT_ONLY` unless an integration confirms active status. Deactivate confirmation explains the effect on period selectors and future runs; historical data remains readable. |
| 13 | "No GSTIN registered" with an add action and an explanation that reconciliation requires one. |
| 14 | Table skeleton. |
| 15 | Checksum error is field-level and precise (length, characters, check digit); integration timeout saves nothing and says so. |
| 16 | Read-only for roles without `admin.gstin`. |
| 17 | Add success shows `FORMAT_ONLY` explicitly, never "verified". |
| 18 | Table becomes cards; detail becomes a route. |
| 19 | Partial logic: GSTIN mod-36 check lives in `recon/gstin.py` and can validate format, but there is no registry table or endpoint. Proposed: `GET/POST/PATCH /api/v1/admin/gstins`. Verification integration: N. |
| 20 | After add, stay with the new row highlighted; period selector refreshes from the server. |

### AD-04 · Users — `/app/admin/users`

| # | Specification |
|---|---|
| 1 | Manage members, invitations, roles and account status. |
| 2 | `admin.users`; Owner, Admin. |
| 3 | "Users" / "{active} active · {pending} invited" / chips: MFA coverage, last owner count. |
| 4 | "Invite user". |
| 5 | Change role, suspend, resend invitation, export member list. |
| 6 | Filter bar; table; detail drawer; role legend. |
| 7 | Active, invited, suspended, MFA enabled, owners. |
| 8 | Name, email (masked for non-owner admins if policy requires), role, GSTIN access, status, MFA, last active. |
| 9 | Role, status, MFA, text search by name and email. |
| 10 | None. |
| 11 | Member detail: memberships, sessions, recent actions, invitation state. |
| 12 | Invite modal: email, role, GSTIN scope, message; warns that the invitation expires in 7 days. Suspend confirmation names the user and the immediate access loss. |
| 13 | "No users besides you" with an invite action and an explanation of four-eyes needing at least two members. |
| 14 | Table skeleton. |
| 15 | Invite failure (duplicate, domain restriction) is field-level; the form is preserved. |
| 16 | Without `admin.users`, hidden; self-demotion of the last Owner is blocked server-side and explained. |
| 17 | Invitation appears as pending with resend and revoke actions. |
| 18 | Table becomes cards; drawer becomes a route. |
| 19 | Proposed: `GET /api/v1/admin/users`, `POST /api/v1/admin/invitations`, `PATCH /api/v1/admin/users/:id`. No auth or user model exists. |
| 20 | Invite stays on the list; row opens AD-05. |

### AD-05 · User Detail — `/app/admin/users/:userId`

| # | Specification |
|---|---|
| 1 | Inspect and manage one member's role, access and security state. |
| 2 | `admin.users`; Owner, Admin; a user may view their own profile through this route only if permitted. |
| 3 | "{Name}" / "{email} · joined {date}" / chips: role, status, MFA. |
| 4 | "Edit access". |
| 5 | Reset MFA, revoke sessions, suspend, resend invitation. |
| 6 | Header; access form; sessions table; recent activity; danger zone. |
| 7 | Sessions active, last active, failed sign-ins (if available), MFA state. |
| 8 | Sessions: device, location (coarse), started, last seen, current. Activity: action, object, time, result. |
| 9 | Session and activity filters. |
| 10 | None. |
| 11 | Activity detail with request id. |
| 12 | Role change confirmation explains immediate permission changes; last-Owner protection prevents removal. Session revocation requires confirmation. |
| 13 | Invalid id renders 404. |
| 14 | Sections skeleton. |
| 15 | Save failure keeps edits; concurrent role change is reported as a conflict. |
| 16 | An Admin cannot escalate their own role to Owner unless they already are Owner; this is enforced server-side. |
| 17 | Changes appear with actor and time and write an audit event. |
| 18 | Sections stack; danger zone last. |
| 19 | Proposed: `GET/PATCH /api/v1/admin/users/:id`, `POST /:id/revoke-sessions`. |
| 20 | Back returns to AD-04 with filters preserved. |

### AD-06 · Roles and Permissions — `/app/admin/roles`

| # | Specification |
|---|---|
| 1 | Explain and, where allowed, configure which roles hold which permissions. |
| 2 | `admin.roles`; Owner, Admin. |
| 3 | "Roles and Permissions" / "Eight organisation roles" / chips: custom roles not supported. |
| 4 | "Save role changes" when editable. |
| 5 | Compare roles, reset to default, view members per role. |
| 6 | Role list; permission matrix; impact panel; constraint notices. |
| 7 | Members per role, permissions granted, separation-of-duties conflicts. |
| 8 | Matrix: permission rows × role columns; each cell is a checkbox with a text label, not colour alone. |
| 9 | Permission domain filter; role search. |
| 10 | None. |
| 11 | Permission detail: description, endpoints affected, risk note. |
| 12 | Save confirmation restates the members affected and that changes apply on their next request. |
| 13 | Not applicable; roles are fixed in this release. |
| 14 | Matrix skeleton. |
| 15 | Save failure preserves selections and shows conflicts. |
| 16 | Read-only for Admins when custom roles are not enabled; Owner sees the editable matrix if the decision allows it. |
| 17 | Save updates the matrix and records an audit event with a diff. |
| 18 | Matrix scrolls horizontally with a frozen permission column; on mobile it becomes per-role accordions. |
| 19 | Proposed: `GET/PUT /api/v1/admin/roles`. No role or permission table exists. Fixed roles are recommended for the first release. |
| 20 | Stays on the page with a saved state. |

### AD-07 · Integrations — `/app/admin/integrations`

| # | Specification |
|---|---|
| 1 | Show the real state of external connections and never simulate them. |
| 2 | `admin.integrations`; Owner, Admin; Auditor read-only. |
| 3 | "Integrations" / "External connections" / chips: none connected (when true), last checked. |
| 4 | "Connect" for an available integration; otherwise "Request integration" opens a contact form. |
| 5 | Test connection, view logs, disconnect. |
| 6 | Grouped cards by category: GSTN validation, ERP/accounting, email delivery, storage, identity provider. Card states: connected, unavailable in this build, error. |
| 7 | Connected, configured but failing, unavailable, not configured. |
| 8 | Integration, category, state, last check, owner, capabilities. |
| 9 | Category and state filters. |
| 10 | None. |
| 11 | Integration detail: capabilities, data shared, credential age (never the secret), recent errors. |
| 12 | Disconnect confirmation names dependent features and states that history remains readable. |
| 13 | Honest default: "No integrations are available in this build", listing each planned category with a Planned chip. |
| 14 | Card skeleton. |
| 15 | Test failure shows the error class, timestamp and request id; no retry storm. |
| 16 | Without `admin.integrations`, page hidden. |
| 17 | Successful connection records who connected and when. |
| 18 | Cards stack; detail becomes a route. |
| 19 | None implemented. Proposed: `GET /api/v1/admin/integrations`, `POST /:id/test`. Email delivery, GSTIN verification, ERP and storage: N. |
| 20 | Stays on the page; logs open SI-05 only for Platform Operator. |

### AD-08 · Retention and Security — `/app/admin/retention`

| # | Specification |
|---|---|
| 1 | Configure session, MFA, retention and export controls within policy bounds. |
| 2 | `admin.security` or `admin.retention`; Owner, Admin. |
| 3 | "Retention and Security" / "Organisation policy" / chips: policy source (system bounds), last change. |
| 4 | "Save policy". |
| 5 | Reset to recommended defaults, view effective policy, download policy summary. |
| 6 | Sections: sessions, MFA, data retention, exports, IP/domain restrictions. Each control shows the server bound and the current value. |
| 7 | MFA coverage, session idle minutes, ask-log retention days, document retention state. |
| 8 | Change history: setting, old, new, actor, time. |
| 9 | Section navigation. |
| 10 | None. |
| 11 | Setting detail explains the security consequence and the minimum enforced by the platform. |
| 12 | Tightening confirmation is immediate; loosening requires re-authentication and a reason and is audited. |
| 13 | Not applicable. |
| 14 | Section skeletons. |
| 15 | Save failure names the violated bound and preserves edits. |
| 16 | Read-only roles see effective policy without controls. |
| 17 | Save confirmation with the diff; sessions may be revoked per policy. |
| 18 | Sections stack. |
| 19 | Proposed: `GET/PATCH /api/v1/admin/security-policy`. No policy store exists. System-enforced floors are required so an Admin cannot disable MFA or extend retention beyond policy. |
| 20 | Stays on the page; a session-policy change may force re-authentication. |

---

## 15. System Intelligence group (Restricted)

System pages are deployment-level, not organisation-level. They are visible to the organisation Owner in read-only form and to a Platform Operator identity that is not a tenant role. They never expose secrets, connection strings, API keys or raw customer content.

### SI-01 · System Overview — `/app/system`

| # | Specification |
|---|---|
| 1 | Summarise the operational state of both engines, the corpus and the queue. |
| 2 | `system.read`; Owner read-only, Platform Operator. |
| 3 | "System Intelligence" / "Deployment {environment} · build {version}" / chips: environment, readiness, corpus freshness. |
| 4 | Contextual: "Open health" when degraded; "Open evaluation" when the last gate failed. |
| 5 | View jobs, view model configuration, copy build metadata. |
| 6 | KPI row; engine health cards; evaluation summary; queue summary; incident list. |
| 7 | Readiness state, corpus age, queue depth, last evaluation gate result, failed jobs 24 h. |
| 8 | Engine card: engine, state, last successful call, p95 latency when measured. Incident: severity, component, started, state. |
| 9 | Component and severity filters. |
| 10 | Latency trend only from stored measurements; otherwise no chart. |
| 11 | Component detail with dependency checks. |
| 12 | None. |
| 13 | "No operational data" with the reason (metrics store not configured), never fabricated green status. |
| 14 | KPI and card skeletons. |
| 15 | `/ready` failure shows degraded state and the failing dependency name. |
| 16 | Organisation roles other than Owner never see the group. |
| 17 | Read-only. |
| 18 | Cards stack; KPIs 2×2. |
| 19 | Live subset: `/health`, `/ready` (Postgres, Redis, models, corpus freshness). L+ unauthenticated. Proposed: `GET /api/v1/system/summary`. |
| 20 | Cards link to SI-02, SI-04 and SI-05. |

### SI-02 · Health and Dependencies — `/app/system/health`

| # | Specification |
|---|---|
| 1 | Show liveness, readiness and per-dependency latency with the same semantics orchestrators use. |
| 2 | `system.read`; Platform Operator, Owner read-only, Auditor read-only. |
| 3 | "Health and Dependencies" / "{environment} · checked {time}" / chips: live, ready/degraded, version. |
| 4 | "Re-check now". |
| 5 | Copy diagnostics, view readiness history, open logs. |
| 6 | Liveness card; dependency table; readiness history timeline; model warm-up status. |
| 7 | Uptime is not claimed. Checks passing, failing, latency per dependency, last transition. |
| 8 | Dependency, state, latency, error class, last checked. History: time, state, failing dependency. |
| 9 | Dependency filter. |
| 10 | Dependency latency bars with a fixed scale; no invented SLO line. |
| 11 | Dependency detail with error class and remediation hint. |
| 12 | "Copy diagnostics" includes version, request id and failing checks only. |
| 13 | Not applicable if the API is unreachable; the client shows a connection error page. |
| 14 | Dependency skeleton rows. |
| 15 | A dead API is reported as unreachable; partial dependency failure is reported per row. |
| 16 | Without system permission, the route is denied. |
| 17 | Re-check refreshes all checks and records the observation time. |
| 18 | Table becomes cards; latency bars remain horizontal. |
| 19 | Live: `GET /health`, `GET /ready`; readiness runs Postgres, Redis and model checks concurrently with a configured timeout. Proposed authenticated wrapper: `GET /api/v1/system/health`. |
| 20 | Logs link opens SI-05 with the dependency filter. |

### SI-03 · Model Configuration — `/app/system/models`

| # | Specification |
|---|---|
| 1 | Show the active embedding, reranker, LLM, prompt version and retrieval thresholds, read-only. |
| 2 | `system.admin` to change; `system.read` to view. |
| 3 | "Model Configuration" / "{environment}" / chips: config source, last reload, read-only. |
| 4 | "Request change" for Platform Operator; no direct edit. |
| 5 | Copy effective config, compare with previous version, view evaluation impact. |
| 6 | Grouped definition lists by engine; provenance rail; change history. |
| 7 | None; configuration values are not KPIs. |
| 8 | Setting, value, source (env/config), default, last changed. |
| 9 | Setting search; group filter. |
| 10 | None. |
| 11 | Setting detail explains effect and whether a restart is required. |
| 12 | Change-request modal captures the proposed value and reason; it does not apply the change. |
| 13 | Not applicable; configuration always exists. |
| 14 | Section skeletons. |
| 15 | Config fetch failure states that the effective configuration is unknown; it never falls back to defaults as if active. |
| 16 | Secrets are never rendered; secret keys show "configured" or "not configured". |
| 17 | Change request recorded as a task, not applied. |
| 18 | Sections stack. |
| 19 | Partial: settings exist in `config.py` and are exposed through behaviour, not an API. Live values from a running process: N. Proposed: `GET /api/v1/system/config`. |
| 20 | "View evaluation impact" opens SI-04 filtered by the current prompt version. |

### SI-04 · Evaluation — `/app/system/evaluation`

| # | Specification |
|---|---|
| 1 | Report golden-set and judge evaluation results against release gates, with failures traceable to question ids. |
| 2 | `system.read`; Platform Operator, Auditor read-only. |
| 3 | "Evaluation" / "Quality gates for the statutory engine" / chips: last run, gate result, dataset version. |
| 4 | "Run evaluation" for Platform Operator; disabled when a run is active. |
| 5 | Select dataset, compare runs, export results, open failing question. |
| 6 | Gate summary; metric table with thresholds; trend chart; failure table; run history. |
| 7 | Hit@k, MRR, section hit, context recall, citation accuracy, judge faithfulness, correctness. Every value shows the threshold and pass/fail. |
| 8 | Metric, value, threshold, result, sample size. Failure: question id, metric, expected, observed. Run history: run id, dataset, started, duration, result. |
| 9 | Dataset, date range, result, metric. |
| 10 | Metric trend across runs with threshold lines; no trend when fewer than two runs. |
| 11 | Failure detail with the question, retrieved sections and citation audit. |
| 12 | Run confirmation states the dataset, model and prompt version and that the run may take minutes. |
| 13 | "No evaluation runs" with the CLI equivalent and an explanation that the gates are not yet proven in this environment. |
| 14 | Gate summary skeleton; running state shows real progress events only. |
| 15 | Run failure reports the failing stage; previous results remain visible and are clearly dated. |
| 16 | Without permission, the route is denied; aggregate metrics are not leaked. |
| 17 | Completed run updates the gate summary and records the run in history. |
| 18 | Tables become cards; trend chart stacks. |
| 19 | Partial: evaluation CLI and gates exist (`python -m gst_copilot.evals`, `evals/gates.py`); no stored runs or API. Proposed: `GET/POST /api/v1/system/evaluations`. |
| 20 | Failure row opens the question in a read-only trace view; back restores the run. |

### SI-05 · Jobs and Logs — `/app/system/jobs`

| # | Specification |
|---|---|
| 1 | Inspect queue depth, job outcomes and structured logs for operational diagnosis. |
| 2 | `system.admin`; Platform Operator; Owner read-only summary. |
| 3 | "Jobs and Logs" / "{environment} · queue {name}" / chips: worker count, queue state. |
| 4 | "Retry selected" for eligible failed jobs. |
| 5 | Filter logs, download diagnostics, purge completed jobs (policy-bound). |
| 6 | Queue summary; job table; log viewer with structured fields; detail panel. |
| 7 | Queued, active, completed 24 h, failed 24 h, oldest queued. |
| 8 | Job id, function, enqueued, started, duration, attempts, state, error class. Logs: time, level, event, request id, job id. |
| 9 | Function, state, date range, request id, level. Log search excludes customer content by policy. |
| 10 | Queue depth over time only when metrics are stored; otherwise counts. |
| 11 | Job detail: arguments summary with secrets redacted, attempts, traceback class (not raw stack to non-operators), related logs. |
| 12 | Retry confirmation names the job; purge requires typed confirmation and is limited to terminal states. |
| 13 | "No jobs" with an explanation that the worker may not be running (and the worker status chip). |
| 14 | Table and log skeletons. |
| 15 | Log stream failure shows "Live logs unavailable" and keeps historical results. |
| 16 | Without permission, route denied; no log content is fetched. |
| 17 | Retry creates a new job and links it to the original. |
| 18 | Log viewer becomes a full-screen route; job table becomes cards. |
| 19 | Partial: arq worker with `ping` and `ingest`; structured JSON logs; no job history API. Proposed: `GET /api/v1/system/jobs`, `/logs`. |
| 20 | Job links to the owning domain page (for example an ingestion job to KI-05) when the user has permission. |

---

## 16. Navigation behaviour and cross-page rules

### 16.1 Route guards

| Guard | Trigger | Behaviour |
|---|---|---|
| Anonymous | No valid session | `302 /login?next={encoded path}`; `next` accepted only for allow-listed internal paths |
| Unverified email | Session exists, email unverified | Redirect to `/verify-email`; verification pages only |
| Onboarding incomplete | Session valid, no completed organisation | Redirect to `/onboarding/{currentStep}` |
| Membership missing | Session valid, no active membership | `/no-access` |
| Suspended membership | Membership suspended | `/no-access` with reason; session may remain for support contact |
| Permission missing | Permission set lacks the route key | In-shell permission-denied; no data request |
| Tenant mismatch | Resource belongs to another tenant | `404`; indistinguishable from a missing resource |
| Feature unavailable | Capability flag off | In-shell "Unavailable in this build" with the capability named |

### 16.2 Cross-page state preservation

| State | Survives navigation | Reset on |
|---|---|---|
| Period and GSTIN | Yes, via context bar and URL | Organisation switch, explicit change |
| List filters, sort, page | Yes, in URL | Group change, explicit reset |
| Unsaved form edits | Yes, within the page only; warned on leave | Successful save, explicit discard |
| Open detail panel | No; the panel is encoded as a route where it matters | Back navigation |
| AI conversation | Yes, for the session, in memory and server-side when persistence exists | Explicit clear, sign out |
| Selected table rows | No | Page change |
| Scroll position | Yes on back from a detail route | Refresh |

### 16.3 Deep links and sharing

- Every page and every filter combination is linkable.
- Share links never contain amounts, invoice numbers, PANs or raw GSTINs in the path.
- A shared link to a resource the recipient cannot access returns the permission-denied state without revealing the resource name.
- A shared link to an ephemeral reconciliation result is invalid after the session ends; the page states this instead of showing a broken result.

### 16.4 Page-to-workflow traceability

| Workflow (see `GST_COPILOT_FEATURE_WORKFLOWS.md`) | Entry pages | Completion page |
|---|---|---|
| A. AI legal research | AI-01 | AI-01 (answer), AI-03 (saved), GV-06 (trace) |
| B. Document intake and extraction | DOC-02 | DOC-05, DOC-04 |
| C. ITC reconciliation | REC-02 | REC-03, REC-06, REC-08 |
| D. GSTR-3B preparation and approval | GC-04 | GV-03, GC-05 |
| E. Governance review and audit | GV-02 | GV-03, GV-04 |
| F. Knowledge ingestion and evaluation | KI-05, SI-04 | KI-01, SI-04 |

### 16.5 Validation rules for this map

1. Every sidebar item maps to exactly one page id.
2. Every page id maps to exactly one route; resource routes are marked contextual.
3. Every route that displays money names a deterministic backend source; no page invents a value.
4. Every page has an explicit permission-denied behaviour.
5. Every "Unavailable" state names the missing capability and does not offer a disabled action that pretends capability.
6. Public routes contain no tenant data.
7. No route path contains a financial identifier.

### 16.6 Open design questions (do not resolve by assumption)

| ID | Question | Why it matters | Owner decision needed |
|---|---|---|---|
| Q-01 | Are custom roles allowed in 2.0, or fixed eight roles? | Affects AD-06 and the permission matrix complexity | Product owner |
| Q-02 | Is document persistence opt-in per organisation or global once approved? | Affects DOC-01/02 copy, retention, and security review | Product owner + security |
| Q-03 | Does the Auditor see raw invoice rows or only aggregates? | Audit usefulness versus privacy exposure | Product owner + legal |
| Q-04 | Is the reconciliation result retained by default in 2.0? | Determines whether REC-01/03/history exist in the first release | Product owner |
| Q-05 | Which statutory calendar source is authoritative? | GC-06 must not hardcode due dates | Statutory reviewer |
| Q-06 | Is System Intelligence a tenant page or a separate operator console? | Affects tenancy boundaries and hosting | Architecture owner |
| Q-07 | What is the retention window for ask logs? | AI-02, GV-06 and privacy copy | Legal + security |
| Q-08 | Are exports watermarked per user or per organisation? | Traceability of leaked files | Security owner |

None of these questions may be answered silently in code. Each one changes either a security boundary or a statutory presentation.

---

*End of page and navigation map. No route, component or API described here is implemented; all application routes remain PROPOSED and gated by authentication, tenancy and the v3.5 corrections recorded in the product blueprint.*
