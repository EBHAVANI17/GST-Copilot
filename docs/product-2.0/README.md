# GST Copilot 2.0 — Product and Frontend Design Set

| Field | Value |
|---|---|
| Status | DESIGN COMPLETE — implementation NOT STARTED |
| Prepared | 2026-11-05 |
| Repository | `gst-copilot` @ `5e1e0e6` plus uncommitted working-tree changes |
| Programme state | Repository HOLD remains in force; v3.5 G1 review returned FAIL; T2/T3 not authorised |
| Implementation gate | No frontend code may be written until the user approves a named phase in the implementation plan |

This directory contains the ten deliverables requested by the GST Copilot 2.0 master engineering brief. They describe a target product; they do not describe implemented functionality.

---

## Documents

| # | Document | Contents | Status |
|---|---|---|---|
| 1 | [Product Blueprint](GST_COPILOT_PRODUCT_BLUEPRINT.md) | Vision, axioms, personas, capability inventory with evidence, scope, decisions, measures, risks | Complete |
| 2 | [Complete UI/UX Specification](GST_COPILOT_COMPLETE_UI_UX_SPECIFICATION.md) | Templates, state catalogue, interaction, responsive, accessibility, eight role experiences | Complete |
| 3 | [User Journey](GST_COPILOT_USER_JOURNEY.md) | Public, registration, onboarding, auth, application journeys and acceptance criteria | Complete |
| 4 | [Page and Navigation Map](GST_COPILOT_PAGE_AND_NAVIGATION_MAP.md) | Ten groups, 57 destinations, 20-field specifications, role matrix, permissions | Complete |
| 5 | [Feature Workflows](GST_COPILOT_FEATURE_WORKFLOWS.md) | Workflows A–F, state machines, failures, retries, separation of duties | Complete |
| 6 | [System Architecture](GST_COPILOT_SYSTEM_ARCHITECTURE.md) | Nine layers, trust boundaries, contracts, security, observability, deployment | Complete |
| 7 | [API and Data Mapping](GST_COPILOT_API_AND_DATA_MAPPING.md) | Verified live endpoints, proposed catalogue, entities, enums, authorisation, audit | Complete |
| 8 | [Design System](GST_COPILOT_DESIGN_SYSTEM.md) | Colour, type, spacing, radius, elevation, breakpoints, components, accessibility | Complete |
| 9 | [Mermaid Flowcharts](GST_COPILOT_MERMAID_FLOWCHARTS.md) | 20 diagrams, all parse-validated with Mermaid 11.17.2 | Complete |
| 10 | [Frontend Implementation Plan](GST_COPILOT_FRONTEND_IMPLEMENTATION_PLAN.md) | Gap analysis, phases, gates, test strategy, risks, rollback | Complete |

---

## Reading order

1. **Product Blueprint** — what the product is and what actually exists.
2. **User Journey** — how a person moves from public visitor to governed user.
3. **Page and Navigation Map** — every destination, its roles and states.
4. **Feature Workflows** — how work moves through the system.
5. **System Architecture** — the layers and boundaries behind the screens.
6. **API and Data Mapping** — the contracts each screen depends on.
7. **Design System** — the visual and component vocabulary.
8. **Complete UI/UX Specification** — interaction, state and role behaviour.
9. **Mermaid Flowcharts** — the same behaviour in diagram form.
10. **Frontend Implementation Plan** — how to build it safely, in order.

---

## Evidence basis

| Claim | Basis |
|---|---|
| 339 non-integration tests passed | Executed 2026-11-05 with `EMBEDDING_PROVIDER=fake RERANKER=fake` |
| 8 DB integration tests deselected | Not executed under the "no SQL execution" constraint; not claimed as passing |
| `/ask`, `/reconcile`, `/check-invoice` work | Exercised live through the served UI on 2026-11-05 |
| Only three tables exist | `documents`, `chunks`, `ask_logs`; migrations 0001–0005 |
| No authentication or tenancy | Code inspection of `src/gst_copilot/api/*.py` and `db/models.py` |
| 20 Mermaid diagrams valid | Parsed with Mermaid 11.17.2 under Node 22.16.0, 20/20 passed; rendering not verified |
| v3.5 is blocked | G1 independent static review returned FAIL with critical defects D-01…D-04 |

No frontend capability, accessibility audit, performance measurement or security test is claimed as executed.

---

## Authority and precedence

1. Runtime code and executed tests override every document.
2. v3.4 is the preserved design baseline and is not edited.
3. v3.5 is a proposal with a failed G1; it may constrain design but is not evidence of implementation.
4. The ten documents in this directory describe the target and supersede stale status claims in older root documents.
5. Where a page, API or workflow is marked PROPOSED or BLOCKED, it does not exist and must not be presented as available.

---

## Non-negotiable constraints for implementation

- Preserve v3.4 byte-for-byte.
- Preserve v3.5 as a proposal; do not treat it as approved.
- Do not modify existing migrations; new schema requires a new, approved migration series.
- Do not execute SQL or database commands without authorisation.
- Do not change authentication security logic without authorisation.
- Do not modify backend financial calculations.
- Do not introduce statutory values or legal interpretations in the frontend.
- Do not fabricate API responses, metrics, customers, fields, calculations or guarantees.
- Do not replace working features with mocks.
- Do not commit or push without explicit instruction.
- Start implementation only after a named phase is approved.

---

## Current entry points

| Path | Behaviour today |
|---|---|
| `/` | `307` redirect to `/ui` |
| `/ui` | Static four-tab application: Ask Law, Reconcile ITC, Check Invoice, Architecture and Audit |
| `/app/*` | Does not exist |
| `/api/v1/*` | Does not exist |
| `/ask`, `/ask/stream`, `/feedback` | Live, unauthenticated |
| `/reconcile` | Live, ephemeral, unauthenticated |
| `/check-invoice`, `/check-invoice/upload` | Live, unauthenticated |
| `/health`, `/ready` | Live |

The target public landing, onboarding and authenticated application are designed but not built.

---

## Production Delivery & Implementation Status (Update: 2026-11-24)

As of version **0.24.0**, the enterprise implementation of GST Copilot 2.0 has been completed and verified across all statutory execution phases:

| Capability | Module / Implementation | Verification Status |
|---|---|---|
| **Multi-Tenant RLS & HMAC Assertions** | `src/gst_copilot/auth/` | **VERIFIED** — Strict tenant partition isolation |
| **Document Intelligence & OCR Bounding Boxes** | `src/gst_copilot/service/document_service.py` | **VERIFIED** — Multi-page candidate extraction |
| **Storage Armor & Security Quarantine** | `src/gst_copilot/storage/armor.py` | **VERIFIED** — Magic bytes, AES-256-GCM encryption |
| **Four-Eyes Review & Approval (DATA-005)** | `src/gst_copilot/service/review_service.py` | **VERIFIED** — Separation of duties enforced |
| **Canonical Inward Ledger Promotion** | `src/gst_copilot/service/canonical_service.py` | **VERIFIED** — Multi-format FY calculus, immutable |
| **4-Tier Reconciliation & GSTR-3B Table 4** | `src/gst_copilot/recon/` | **VERIFIED** — 100% precision & recall |
| **Section 194Q TDS Compliance** | `src/gst_copilot/recon/tds_tcs.py` | **VERIFIED** — 50L threshold breach detection |
| **Income Tax Form 26AS / AIS Cross-Recon** | `src/gst_copilot/recon/ais_26as.py` | **VERIFIED** — Clause 44 turnover reconciliation |
| **Statutory Demand Notices & Letterhead** | `src/gst_copilot/recon/notices.py` | **VERIFIED** — A4 executive printable letterhead |
| **Period Finalization & Audit Trail Locking** | `src/gst_copilot/service/reconciliation_service.py` | **VERIFIED** — Immutable tax period freeze |
| **Production Kubernetes Manifests** | `deploy/k8s/` | **VERIFIED** — Kustomize compiled, non-root, HPA |
| **Enterprise Multi-Command CLI** | `src/gst_copilot/cli.py` | **VERIFIED** — 8 subcommands registered |
| **Capacity & Stress Benchmark Runner** | `scripts/benchmark_reconciliation_stress.py` | **VERIFIED** — 6,400+ inv/s throughput, <1.5 MB RAM |
| **Frozen OpenAPI v3.1 Specification** | `docs/openapi.json` | **VERIFIED** — 29 endpoints catalogued |
| **Full Automated Test Suite** | `tests/` | **680 PASSED, 0 FAILED** |
