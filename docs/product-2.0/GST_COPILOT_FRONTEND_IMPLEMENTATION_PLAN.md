# GST Copilot 2.0 — Frontend Implementation Plan and Gap Analysis

| Field | Value |
|---|---|
| Document state | PLANNING DELIVERABLE — no implementation is authorised by this document |
| Prepared | 2026-11-05 |
| Baseline | `5e1e0e6` plus uncommitted working-tree changes; 339 non-integration tests passed on 2026-11-05; 8 DB integration tests deselected under the no-SQL constraint |
| Current frontend | One static four-tab page at `/ui`: Ask Law, Reconcile ITC, Check Invoice, Architecture and Audit |
| Target frontend | Public site, onboarding, authenticated SPA at `/app` with 57 destinations across ten navigation groups |
| Hard gate | No `/app` implementation starts until the identity and tenancy decision is approved and the v3.5 corrections are re-audited; no frontend phase starts without explicit approval |

This plan separates what can be built safely now from what must wait for backend foundations. It does not estimate calendar time, because no team size or availability has been agreed; it uses relative size (S, M, L, XL) and dependency order instead.

---

## 1. Gap analysis

### 1.1 Summary

| Area | Current state | Target | Gap |
|---|---|---|---|
| Public site | None; `/` redirects to `/ui` | Landing, product, security, architecture, legal, auth screens | Complete build |
| Design system | Bespoke CSS for four tabs | Tokens, 30+ components, visual regression | Complete build |
| App shell | None | Navbar, sidebar, context bar, breadcrumbs, command search | Complete build |
| Routing | None | Public, onboarding, 57 app routes, guards | Complete build |
| Authentication | None; every endpoint open | Sessions, MFA, verification, reset, invites | Backend + frontend, blocking |
| Tenancy | None; three global tables | Organisation-scoped data with RLS | Backend, BLOCKED by v3.5 G1 |
| AI surfaces | Ask tab using `/ask/stream`, feedback | Assistant, history, saved, citations, quality, traces | Backend APIs + UI |
| Documents | Single PDF check | Workspace, upload, queue, review, corrections, detail | Model + storage + UI |
| Reconciliation | One-shot upload and result | Persisted runs, matching, exceptions, ITC, review, history | Persistence + UI |
| Compliance | In-memory `draft_3b` | ITC eligibility, reversals, GSTR-3B drafts, validation, calendar | Model + workflow + UI |
| Reports | None | Library, five reports, export center | Report service + UI |
| Knowledge | CLI ingestion; `/ready` freshness | Overview, sources, inspector, ingestion jobs | APIs + UI |
| Governance | None | Approval centre, audit log, evidence, AI traces | Model + UI, BLOCKED |
| Administration | None | Organisation, GSTINs, users, roles, integrations, policy | Model + UI |
| System | `/health`, `/ready` | Health, models, evaluation, jobs, logs | APIs + UI |
| Testing | 339 backend tests; no frontend tests | Unit, contract, E2E, a11y, visual, performance | Complete harness |
| Observability | Request ids and JSON logs | Frontend error reporting, Web Vitals, route timing | Instrumentation |

### 1.2 What actually exists today

| Capability | Evidence | Usable by the target SPA? |
|---|---|---|
| Statutory Q&A | `POST /ask`, `POST /ask/stream`, citation audit, refusal | Data yes; auth and user scope no |
| Feedback | `POST /feedback` with `ask_id` | Yes, once ask ids are scoped |
| Reconciliation | `POST /reconcile`, ten labels, explanations, Table 4 | Arithmetic yes; persistence no |
| Invoice check | `POST /check-invoice`, `POST /check-invoice/upload` | Single-file check only |
| Health | `/health`, `/ready` | Yes, operational |
| Corpus | `documents`, `chunks`, ingestion CLI | Read model exists; no API |
| Ask telemetry | `ask_logs` | Exists; no user or tenant |
| Legacy UI | `/ui` four tabs | Yes, unauthenticated demo |

Nothing else exists. In particular, there is no user table, no organisation table, no session, no role, no audit event, no persisted invoice, no persisted run, no draft, no approval and no report.

### 1.3 What can be built before authentication

| Item | Safe now? | Reason |
|---|---|---|
| Design tokens and component library | Yes | No data, no tenant |
| Component harness (development only) | Yes | Must not ship or be routable in production |
| Public landing, product, security, architecture pages | Yes | Static, no tenant data |
| Public legal pages | Yes, with approved legal text | Needs content approval, not code |
| Public capability manifest | Yes | Server-driven status; no financial data |
| Auth screens (login, register, reset) | UI only | Cannot function without backend; must not simulate success |
| Onboarding UI | UI only | Depends on auth and persistence |
| App shell with routes | Skeleton only | No page may enter the authenticated area before the gate |
| Any `/app` data page | No | Requires identity and tenant context |
| AI assistant inside `/app` | No | Live endpoint lacks auth and user scope |
| Reconciliation inside `/app` | No | No persisted run or tenant ownership |
| Documents, compliance, governance, admin, system | No | No models or endpoints |

The safe first delivery is therefore the public site plus the design system and a non-shipping component harness. That is a deliberate consequence of the security boundary, not a scheduling choice.

### 1.4 Preservation constraints

| Existing asset | Constraint |
|---|---|
| v3.4 architecture document | Byte-for-byte preserved; never edited |
| v3.5 proposed document | Preserved; not approved, not implemented |
| Existing migrations 0001–0005 | Never modified; new changes require 0006+ after approval |
| `POST /ask`, `/ask/stream`, `/feedback` | Must remain working; no breaking changes |
| `POST /reconcile`, `/check-invoice*` | Must remain working; response fields remain compatible |
| `/health`, `/ready` | Contract unchanged |
| `/ui` | Retained until `/app` parity; not deleted or overwritten |
| `/` redirect to `/ui` | Retained until the public launch gate; changing it breaks `tests/test_ui.py` and requires a deliberate test update |
| Backend financial calculations | Not modified by frontend work |
| Authentication logic | Not changed without explicit authorisation |
| Statutory content | No new values or interpretations introduced by the frontend |
| Commits and pushes | Not performed without explicit instruction |

### 1.5 Existing test surface

| Suite | Count | State | Relevance |
|---|---|---|---|
| Backend non-integration | 339 passed | Verified 2026-11-05 | Must stay green |
| DB integration | 8 deselected | Not executed under no-SQL constraint | Must not be claimed as passing |
| UI | Included in 339 | Verifies redirect, static assets, no emojis | Extend for the SPA |
| Frontend unit | 0 | None | Build in Phase 1 |
| Contract | 0 | None | Build in Phase 3 |
| E2E | 0 | None | Build in Phase 2 |
| Accessibility | 0 | None | Build in Phase 1 |
| Visual regression | 0 | None | Build in Phase 1 |

---

## 2. Target frontend architecture

### 2.1 Stack decision (PROPOSED)

| Concern | Choice | Reason |
|---|---|---|
| Build | Vite | Fast, simple, static output |
| Framework | React + TypeScript strict | Team familiarity, ecosystem, accessibility tooling |
| Routing | React Router with data routes | Route-level guards and loaders |
| Server state | TanStack Query | Cache, retries, invalidation, request cancellation |
| Forms | React Hook Form + Zod | Field-level validation and typed schemas |
| Primitives | Radix UI | Accessible dialogs, menus, tabs, comboboxes |
| Styling | CSS variables + CSS Modules or Tailwind consuming tokens | Token discipline, no raw hex |
| Charts | Recharts or visx | Accessible bar/line, no pie requirement |
| Icons | Lucide | Consistent, tree-shakeable |
| Unit tests | Vitest + Testing Library | Fast, jsdom |
| E2E | Playwright | Cross-browser, trace viewer |
| Accessibility | axe-core in unit and E2E | Automated baseline plus manual checks |
| Visual | Playwright screenshots or Chromatic | Token and layout regression |
| API types | Generated from OpenAPI | Prevent contract drift |
| Error reporting | Sentry-compatible, redacted | Request id correlation, no financial content |
| Storybook | Optional component workshop | Must not be deployed publicly |

No decision here authorises installation. Dependency additions require the same approval as code.

### 2.2 Application structure

```text
web/
  index.html
  vite.config.ts
  src/
    app/
      router.tsx
      providers.tsx
      guards/
      layout/
    design/
      tokens.css
      tokens.ts
      theme.css
    components/
      ui/            buttons, inputs, chips, tables, dialogs
      domain/        money, citation, draft watermark, trace
      charts/
    features/
      auth/
      onboarding/
      overview/
      ai/
      documents/
      reconciliation/
      compliance/
      reports/
      knowledge/
      governance/
      admin/
      system/
    lib/
      api/           generated client, problem parsing
      permissions/
      format/        money, dates, periods
      telemetry/
    routes/
    styles/
  tests/
    unit/
    e2e/
    a11y/
    visual/
```

Rules:

- Feature folders own their routes, components, queries and tests.
- Cross-feature imports go through `components/` or `lib/`, never feature-to-feature.
- The API client is generated; hand-written fetch calls fail review.
- Permission checks call a single hook backed by server-provided permissions; they never infer from role names.
- Money formatting lives in `lib/format` and accepts decimal strings only.

### 2.3 Serving model

| Path | Owner | Behaviour |
|---|---|---|
| `/` | FastAPI or CDN | Public landing after the launch gate; until then `307 /ui` |
| `/app/*` | Static SPA | History fallback to `index.html`; no-store for the entry document, immutable hashed assets |
| `/ui` | FastAPI static | Retained demo |
| `/api/v1/*` | FastAPI | Authenticated domain API (PROP) |
| `/ask`, `/reconcile`, `/check-invoice`, `/health`, `/ready` | FastAPI | Legacy and operational; unchanged |

The SPA build output is an artefact; it is not committed to the Python package unless a deliberate packaging decision is made. Today, `ui/` required package-data changes to ship; the new SPA must define its own delivery path before Phase 1 ends.

### 2.4 Security rules for the frontend

- Session cookie only; no access token in `localStorage` or `sessionStorage`.
- CSP with no `unsafe-inline` in production; hashed assets only.
- Model output rendered as text with a restricted markdown subset; no raw HTML.
- Citation chips are structured data, not HTML from the model.
- No financial values in URLs, analytics, error reports or logs.
- Route guards are advisory; every API call is authorised server-side.
- Unsaved sensitive data is not persisted in browser storage.
- File uploads use the API's limits; the client may pre-check but never bypasses server validation.
- Error reporting scrubs query strings and response bodies.

---

## 3. Phase plan

### Phase 0 — Design approval and decision closure

**Size:** S. **Type:** review. **Code:** none.

| Item | Output | Exit criterion |
|---|---|---|
| Approve the ten design documents | Signed-off baseline | Explicit user approval |
| Resolve Q-01…Q-08 from the page map | Decision record | Each question has an owner decision |
| Confirm auth model D-02 | Architecture decision | Written approval |
| Confirm tenancy approach and v3.5 correction path | Architecture decision | G1 defects assigned, re-audit scheduled |
| Confirm persistence policy D-04 | Product decision | Ephemeral default or opt-in defined |
| Confirm SPA delivery path | Architecture decision | Build artefact and hosting agreed |
| Confirm brand assets and legal copy | Content approval | Real copy, no placeholders |

**Gate G0:** design baseline approved. Without G0, Phase 1 does not start.

### Phase 1 — Frontend foundation (no tenant data)

**Size:** M. **Depends on:** G0. **Can run in parallel with:** backend auth work.

| Workstream | Deliverables | Exit criteria |
|---|---|---|
| Repository setup | `web/` workspace, TypeScript strict, lint, formatting, CI job | Build passes from a clean checkout |
| Design system | Tokens, theme, primitives, 20 core components | Component harness covers all states |
| Testing harness | Vitest, Testing Library, Playwright, axe, visual snapshots | One passing test of each kind in CI |
| API client | OpenAPI generation pipeline; problem+json parser; mock server for tests only | Client compiles; no hand-written fetch |
| Formatting library | Decimal money, IST dates, period labels, GSTIN masking | Unit tests cover edge cases |
| Capability manifest | Server-driven availability contract and UI component | Disabled capability renders a named reason |
| Telemetry | Error boundary, request id propagation, Web Vitals | No PII in a test payload |
| Component harness | Development-only route, excluded from production build | Production build contains no harness route |

**Gate G1:** foundation review. No authenticated page may be built on an unapproved component baseline.

### Phase 2 — Public site

**Size:** M. **Depends on:** G0, Phase 1 components. **Code:** yes.

| Page | Data | Notes |
|---|---|---|
| Landing | Optional `/ready` corpus freshness | "Unavailable" if unreachable |
| Product | Capability manifest | Status chips from server or static with approval |
| Security | Static approved copy | Must state ephemeral processing and spooling truth |
| Architecture | Static diagrams | No internal hostnames or keys |
| Legal | Approved legal text | Versioned |
| Login / register / reset / verify screens | UI only until auth exists | Must not simulate success |
| 404 / 500 / no-access | Static | Include request id guidance |

**Gate G2:** public launch review. The `/` redirect changes only here, and `tests/test_ui.py` is updated deliberately, with the legacy `/ui` still reachable.

### Phase 3 — Identity and tenancy gate (backend, separate approval)

**Size:** XL. **Depends on:** G0, corrected v3.5 and re-audit. **Frontend:** auth screens wired to real APIs.

| Workstream | Deliverable | Exit criteria |
|---|---|---|
| Identity | Users, sessions, Argon2id, MFA, verification, reset | Auth integration tests against a real test database |
| Authorisation | Roles, permissions, route dependency | Every `/api/v1` route denied without permission |
| Tenancy | Organisations, memberships, tenant context, RLS, composite FKs | Cross-tenant tests return 404 |
| Audit foundation | Append-only audit event and transactional writes | Decision and audit commit atomically |
| API foundation | `/api/v1`, problem+json, idempotency, versioning | Contract tests pass |
| Frontend auth | Login, MFA, reset, invite, session expiry, guards | E2E passes against the real stack |

**Gate G3:** security review with executed evidence. Static review alone is insufficient. No `/app` data page is enabled before G3.

### Phase 4 — Application shell and Overview

**Size:** L. **Depends on:** G3.

| Workstream | Deliverable | Exit criteria |
|---|---|---|
| Shell | Navbar, sidebar, context bar, breadcrumbs, responsive drawer | Keyboard and 320 px verified |
| Route guards | Anonymous, unverified, onboarding, membership, permission | Each guard has an E2E test |
| Overview | KPI, work queue, first-run checklist | No widget without a real endpoint |
| Tasks and activity | Lists with real assignment/audit data | Empty and permission states verified |
| Organisation switcher | Tenant change with cache flush | No stale cross-tenant render |

**Gate G4:** shell review plus accessibility audit. No financial data displayed yet beyond counts and aggregates.

### Phase 5 — AI surfaces

**Size:** L. **Depends on:** G3, Phase 4.

| Workstream | Deliverable | Exit criteria |
|---|---|---|
| Assistant | Streaming, passages, citations, refusal, stop, feedback | Live `/ask` through authenticated wrapper |
| History | Scoped list and detail | User cannot see another user's history |
| Trace | Retrieval, prompt, citations, audit | Auditor read-only verified |
| Citations | Explorer and source reader | Invalid citations labelled |
| Saved answers | Folders and save | Permission enforced |
| Quality | Aggregates with sample sizes | No invented metric |

**Gate G5:** AI UX and safety review. Verify that no answer is styled as verified without audit and that refusals are not errors.

### Phase 6 — Documents

**Size:** XL. **Depends on:** G3, persistence decision, object storage.

| Workstream | Deliverable | Exit criteria |
|---|---|---|
| Upload | Multi-file, hash dedupe, consent, progress | Scanned PDF rejected, duplicate linked |
| Processing | Queue, retries, per-file states | Partial failure is visible |
| Review | Field evidence, corrections, reasons | Original extraction preserved |
| Detail | Preview, history, usage | Cross-tenant returns 404 |
| Workspace | Filters, bulk actions, duplicate surfacing | No fake counts |

**Gate G6:** privacy and retention review. Confirm whether files touch disk and update public copy if needed.

### Phase 7 — Reconciliation persistence

**Size:** XL. **Depends on:** G3, Phase 6 optional for document linkage.

| Workstream | Deliverable | Exit criteria |
|---|---|---|
| Run persistence | Immutable runs, inputs, hashes, engine version | Reproducible from hashes |
| New run | Validation, column confirmation, job execution | Invalid schema blocks |
| Summary | Ratios, ten categories, Table 4 preview | Totals reconcile exactly |
| Matching | Pairs and pass evidence | No manual override without governance |
| Exceptions | Queue, assignment, decisions | Reason required, audit written |
| Review | Readiness and sign-off | Preparer cannot sign off |
| History | List, supersession | Old run remains readable |

**Gate G7:** financial correctness review with executed deterministic tests and sign-off E2E.

### Phase 8 — Compliance and GSTR-3B

**Size:** XL. **Depends on:** G7, corrected four-eyes state machine.

| Workstream | Deliverable | Exit criteria |
|---|---|---|
| ITC eligibility | Per-invoice eligibility and reasons | Unclassified is explicit |
| Reversals | Rule-based reversals with trace | Interest not invented |
| Draft | Compile from signed-off run | Unsigned run cannot feed |
| Validation | Blocking and warning model | Blocking prevents submit |
| Review and approval | Sign-off, approval, correction | Three distinct actors |
| Export | Watermarked PDF/CSV plus provenance | Marker is permanent |
| Calendar | Configured due dates | No hardcoded statutory dates |

**Gate G8:** statutory presentation review. Confirm that every label matches the engine and that unavailable rows are not zeros.

### Phase 9 — Reports, governance, administration and system

**Size:** XL. **Depends on:** G7/G8 for data.

| Workstream | Deliverable | Exit criteria |
|---|---|---|
| Reports | Library, reconciliation, ITC, aging, vendor | Provenance on every report |
| Exports | Center, expiry, revoke | Raw rows gated |
| Governance | Overview, approvals, audit, evidence, traces | Immutable decisions |
| Administration | Organisation, GSTINs, users, roles, integrations, policy | Last-Owner protection |
| System | Health, models, evaluation, jobs, logs | Secrets never rendered |
| Knowledge | Overview, sources, inspector, ingestion | No corpus write by tenant roles |

**Gate G9:** full product review.

### Phase 10 — Hardening and release

**Size:** L. **Depends on:** G9.

| Workstream | Deliverable | Exit criterion |
|---|---|---|
| Accessibility | WCAG 2.2 AA audit and fixes | No critical or serious axe violations; manual keyboard pass |
| Performance | Budgets met | Lighthouse and Web Vitals within targets |
| Security | CSP, CSRF, headers, dependency scan, threat review | No high findings unresolved |
| Reliability | Error paths, offline, session expiry, concurrency | Failure injection tests pass |
| Documentation | Runbook, support guide, known limitations | Reviewed |
| Cutover | `/` to landing, `/ui` retained, feature flags | Rollback rehearsed |
| Rollback | Disable `/app` routes via capability manifest | Verified in staging |

**Gate G10:** release approval with executed evidence. No claim of production readiness without it.

---

## 4. Dependency graph

```text
G0 Design approval
  ├─> Phase 1 Foundation ──> G1
  │        └─> Phase 2 Public site ──> G2
  └─> Phase 3 Identity and tenancy (backend, corrected v3.5) ──> G3
           └─> Phase 4 Shell and Overview ──> G4
                    ├─> Phase 5 AI ──> G5
                    ├─> Phase 6 Documents ──> G6
                    │        └─> Phase 7 Reconciliation ──> G7
                    │                 └─> Phase 8 Compliance ──> G8
                    └─> Phase 9 Reports, governance, admin, system ──> G9
                              └─> Phase 10 Hardening ──> G10
```

Rules:

- Phase 3 cannot start from v3.5 as it stands; G1 defects D-01…D-04 must be corrected and re-audited.
- Phase 8 cannot start until the four-eyes state machine is corrected; building the UI earlier would encode a broken workflow.
- Phases 5–9 may be reordered within the same gate only if the data dependencies remain satisfied.
- No phase may ship mock financial data to hide a missing backend.

---

## 5. Test strategy

### 5.1 Layers

| Layer | Tool | Scope | Gate |
|---|---|---|---|
| Unit | Vitest | Formatting, permissions, reducers, validation | Every PR |
| Component | Testing Library | States, keyboard, ARIA | Every PR |
| Visual | Playwright snapshots | Tokens and layout across breakpoints | Every PR for design changes |
| Accessibility | axe + manual | Every route template | Every phase gate |
| Contract | OpenAPI schema validation + mock server | Request/response shape | Phase 3 onward |
| Integration | Real API and test database | Auth, tenancy, decisions | G3 onward |
| E2E | Playwright | Journeys A–F and role experiences | Phase gates |
| Security | Dependency scan, CSP test, permission matrix test | Auth and tenancy | G3, G10 |
| Performance | Lighthouse CI, Web Vitals | Budgets | G10 |
| Cross-browser | Playwright Chromium, Firefox, WebKit | Critical journeys | G10 |

### 5.2 Required end-to-end scenarios

| ID | Scenario | Phase |
|---|---|---|
| E2E-01 | Register, verify, onboard with one GSTIN, land on empty Overview | 4 |
| E2E-02 | Invited Reviewer sees only assigned work and cannot approve own artefact | 4, 8 |
| E2E-03 | Unauthenticated `/api/v1` call returns 401; cross-tenant object returns 404 | 3 |
| E2E-04 | Removed member loses access on the next request | 3 |
| E2E-05 | Ask a question, read citations, open source, give feedback | 5 |
| E2E-06 | Unanswerable question returns refusal, not an answer | 5 |
| E2E-07 | Upload PDF, correct a field with reason, approve | 6 |
| E2E-08 | Run reconciliation, resolve all blockers, reviewer signs off | 7 |
| E2E-09 | Draft from signed-off run, validate, submit, review, approve, export | 8 |
| E2E-10 | Export always contains "DRAFT — NOT FILED" | 8 |
| E2E-11 | Concurrent approval produces one decision and one 409 | 8 |
| E2E-12 | Permission-denied page fetches no data | 4 |
| E2E-13 | Session expiry preserves non-sensitive work and warns first | 4 |
| E2E-14 | 320 px viewport completes the primary task on each template | 10 |
| E2E-15 | Auditor can read the evidence chain and cannot mutate | 9 |
| E2E-16 | Model outage leaves reconciliation usable | 10 |

### 5.3 Regression protection

- The existing 339 backend tests must remain green after every backend change.
- No existing endpoint response field may be removed or renamed within v1.
- `/ui` must continue to pass its current tests until the cutover gate.
- Contract tests compare the generated client to the live OpenAPI schema; a mismatch blocks the build.
- A permission matrix test asserts every route against every role and compares to the design matrix.

### 5.4 Evidence discipline

- A test is "passing" only when it has been executed in the reported environment and the command and result are recorded.
- Static review is not runtime verification.
- Screenshots are not proof of backend behaviour.
- Documentation is not implementation evidence.
- No test count may be quoted from an older revision without re-running.

---

## 6. Risks

| ID | Risk | Impact | Likelihood | Mitigation |
|---|---|---|---|---|
| R-01 | Building `/app` before auth and tenancy | Security theatre; false readiness | High if sequence ignored | Hard G3 gate; no data pages before it |
| R-02 | v3.5 defects copied into implementation | Approval bypass, tenancy leak | High | Correct and re-audit before Phase 3/8 |
| R-03 | Mock data reaching production | Trust and legal risk | Medium | Capability manifest; production build excludes harness and mocks |
| R-04 | Two UI surfaces diverge | User confusion, maintenance cost | Medium | Keep `/ui` frozen; cutover only at parity; shared brand |
| R-05 | SPA packaging repeats the `/ui` 404 defect | Broken deployment | Medium | Define artefact delivery in Phase 1; test the built image |
| R-06 | Route `/` change breaks existing tests | Regression | Medium | Change only at G2 with a deliberate test update |
| R-07 | Large tables and financial matrices perform poorly | User abandonment | Medium | Virtualisation, pagination, measured budgets |
| R-08 | AI output styled as verified | Regulatory and trust risk | Medium | Citation component rules; safety review at G5 |
| R-09 | Accessibility retrofitted late | Rework and exclusion | High | Phase 1 harness, per-phase axe, manual gates |
| R-10 | Permission logic duplicated in UI | Drift and leaks | High | Single permission hook; server truth; matrix test |
| R-11 | Export leaks raw data | Privacy breach | Medium | Explicit permission, watermark, expiry, audit |
| R-12 | Frontend work changes backend calculations | Statutory error | Low but severe | Hard boundary; no backend edits in frontend phases |
| R-13 | Unbounded scope (57 pages) | Never ships | High | Phase gates; thin vertical slices; feature flags |
| R-14 | Design tokens drift | Inconsistent product | Medium | Token-only colour rule; visual regression |
| R-15 | "Unavailable" states look like defects | User distrust | Medium | Consistent component with explanation and next step |

---

## 7. Delivery controls

### 7.1 Definition of done (every phase)

1. Routes are reachable only through approved guards.
2. Every data region implements empty, loading, error and permission states.
3. Keyboard and screen-reader checks pass for the new templates.
4. Contract tests pass against the real API.
5. No raw hex outside tokens; no hand-written fetch; no `dangerouslySetInnerHTML`.
6. No fabricated value, metric, logo or legal claim.
7. The existing backend and `/ui` test suites remain green.
8. Documentation and the capability manifest are updated.
9. A rollback path is verified.
10. Evidence is recorded: commands, environment, results.

### 7.2 Feature flags

- Every new route is registered in a server-driven capability manifest.
- Flags default off in production until the phase gate passes.
- A flag disables navigation and the route; the API remains authoritative and returns 404/403 appropriately.
- Flags are not used to hide unfinished financial calculations; those are simply absent.

### 7.3 Branch and review

- Work occurs on feature branches; no direct commits to `main`.
- No commit or push without explicit instruction.
- Reviewers must include one person who did not write the feature for security-sensitive phases (3, 7, 8).
- Design changes require a design review against the tokens and page map.

### 7.4 Rollback

| Scenario | Rollback |
|---|---|
| SPA route regression | Disable the route in the capability manifest |
| Auth regression | Keep `/ui` and legacy endpoints available; disable `/app` |
| Data defect | Stop writes via flag; preserve audit and records |
| Performance regression | Revert the deployment; no data migration is required for frontend-only changes |
| Security finding | Disable affected route and rotate secrets if exposed; incident review |

---

## 8. Approval gates

| Gate | Subject | Required approver | Evidence required |
|---|---|---|---|
| G0 | Design baseline and open questions | User / product owner | This document set reviewed |
| G1 | Frontend foundation | User / tech lead | Build, tests, component harness, no production harness |
| G2 | Public site | User / product owner | Copy approval, accessibility, live preview |
| G3 | Identity and tenancy | User / security owner | Executed security and tenancy tests, v3.5 re-audit |
| G4 | Shell and Overview | User | Guard tests, accessibility |
| G5 | AI surfaces | User / safety owner | Citation and refusal behaviour |
| G6 | Documents | User / privacy owner | Retention and access evidence |
| G7 | Reconciliation | User / finance owner | Deterministic output and sign-off tests |
| G8 | Compliance | User / statutory reviewer | Table 4 and separation-of-duties evidence |
| G9 | Full product | User | All phase evidence |
| G10 | Release | User | Accessibility, security, performance and rollback evidence |

No gate may be bypassed by shipping a "preview" of a gated capability to production users.

---

## 9. Immediate next decision

The design programme is complete at the documentation level. Nothing has been implemented.

Three decisions are required before any frontend code:

1. **Approve or reject the design baseline** (the ten documents).
2. **Choose the authentication and tenancy path** (D-02, D-03) and authorise the v3.5 correction and re-audit that Phase 3 depends on.
3. **Choose the first implementation slice**: public site plus design system (safe now), or wait for the identity gate and begin the authenticated application later.

The recommended order is public site plus design system first, because it delivers real value without touching tenant data, while the identity and tenancy correction proceeds separately. It does not require any change to the backend beyond serving static assets.

---

## 10. What this plan does not authorise

- It does not authorise installing dependencies.
- It does not authorise creating the `web/` directory or any component.
- It does not authorise changing `/`, `/ui`, the FastAPI app factory or the packaging configuration.
- It does not authorise editing v3.4, v3.5, migrations, authentication logic or financial calculations.
- It does not authorise executing SQL, starting T2/T3, or lifting the repository HOLD.
- It does not authorise a commit or push.
- It does not claim any test, accessibility audit, security review or performance measurement has been executed for the target frontend.

Implementation begins only after explicit approval of a named phase and its gate.

---

*End of frontend implementation plan. The design programme is complete; the implementation programme has not started.*
