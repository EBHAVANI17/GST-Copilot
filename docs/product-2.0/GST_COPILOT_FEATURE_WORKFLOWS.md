# GST Copilot 2.0 — Feature Workflows

| Field | Value |
|---|---|
| Document state | DESIGN DELIVERABLE — describes target workflows; no workflow control, queue or state machine is implemented |
| Prepared | 2026-11-05 |
| Scope | Six end-to-end workflows (A–F), their states, actors, evidence, failure handling and acceptance criteria |
| Depends on | `GST_COPILOT_PRODUCT_BLUEPRINT.md`, `GST_COPILOT_USER_JOURNEY.md`, `GST_COPILOT_PAGE_AND_NAVIGATION_MAP.md` |
| Binding constraints | AX-1 (LLM never computes money), AX-2 (no sources, no answer), AX-3 (draft is not filed), AX-4 (server-side tenancy), AX-5 (human authority), AX-6 (evidence immutable after decision), AX-7 (no invented data) |
| Current implementation | Workflow A is live for single-turn Q&A. Workflow C is live only as an ephemeral request. Workflow B supports one PDF check. D exists only as an in-memory draft. E is CLI-only. F is BLOCKED by v3.5 G1 defects. |

Every workflow below distinguishes:

- **Available today** — what the running code actually does.
- **Target** — what 2.0 specifies, with the missing capability named.
- **Invariant** — the rule that must never be violated regardless of implementation phase.

---

## 1. Workflow conventions

### 1.1 State machine rules

1. States are server-owned. The UI renders the state it is given and never infers a transition from a local click.
2. Every transition has: actor, role, timestamp (UTC), request id, prior state, new state, reason where required, and the evidence version it relied on.
3. Terminal states are immutable. A correction creates a new version or a compensating action; it never edits the terminal record.
4. A transition that depends on another record re-checks that record's state inside the same transaction (for example, sign-off re-checks that no new exception opened concurrently).
5. Concurrent decisions on the same artefact resolve by optimistic concurrency (version check) and produce a `409` with both versions; the later actor is asked to reload.
6. No transition is performed by the browser alone. Client-side enabling is a hint, not the authority.

### 1.2 Idempotency and retries

| Operation | Idempotency key | Retry policy |
|---|---|---|
| Start reconciliation | `tenant + period + gstin + input hashes` | Return the existing active run if the inputs are identical; allow an explicit `force_new` with a reason |
| Upload document | `tenant + sha256(file)` | Duplicate returns the existing document reference with `duplicate=true`; no silent second copy |
| Ingestion run | `manifest hash + tool version` | Same manifest reuses the completed run unless `force=true` |
| Submit for review | `draft version` | Re-submitting the same version is a no-op returning the current state |
| Approval decision | `approval id + actor + expected version` | Duplicate submission returns the recorded decision, not a second one |
| Export | `report id + format + requester` within a short window | Reuses a recent identical export link or creates a new audited record |

Automated retries are limited to idempotent reads and safe queue retries. Financial mutations are never retried automatically.

### 1.3 Evidence and audit invariants

- Every workflow produces an audit event for each transition, including reads of sensitive artefacts where policy requires.
- Evidence is stored by reference with a hash. The UI never reconstructs evidence from a mutable source.
- A decision records the evidence version it saw. If evidence changes afterwards, the decision is flagged stale, not rewritten.
- Deletion is logical and policy-bound; financial decisions are never hard-deleted.
- No workflow writes a value that the deterministic engine did not compute. AI-generated text may explain, never populate an amount.

---

## 2. Workflow A — AI legal research

**Goal:** answer a GST law question with verifiable citations, or refuse.

**Actors:** GST Practitioner (primary), Finance Manager, Accountant, Reviewer, Approver, Owner, Admin; Auditor read-only.

**Available today:** `POST /ask`, `POST /ask/stream`, `POST /feedback`; multi-hop decomposition, glossary expansion, section expansion, reranking, three-layer citation audit, refusal/partial detection, `ask_logs` telemetry. No user scope, no saved answers, no citation explorer, no trace API.

### A.1 Trigger and preconditions

| Item | Requirement |
|---|---|
| Trigger | User submits a question in AI-01 |
| Preconditions | Authenticated user with `ai.ask`; corpus loaded and model warm; question length within server limit (currently 1,000 characters) |
| Optional input | Effective date (`as_of`) for point-in-time law |
| Explicit non-goal | The answer is information, not tax advice; no filing advice is given |

### A.2 Steps

| # | Step | Actor / system | Behaviour | Failure |
|---|---|---|---|---|
| A1 | Compose question | User | Plain text, optional `as_of`; suggested questions only from indexed section titles | Validation error at limit; no submission |
| A2 | Pre-flight | UI | Shows corpus date and effective-date scope; warns if the corpus is stale beyond policy | Stale corpus is a warning, not a block, and is shown with the answer |
| A3 | Retrieve | System | Embed, vector search (optionally hybrid FTS + RRF), date filter, rerank | Retrieval error returns a labelled failure with request id; no generated answer |
| A4 | Expand context | System | Section expansion, glossary expansion, optional multi-hop decomposition and fusion | Partial expansion is recorded in the trace, not hidden |
| A5 | Generate | System | Grounded prompt with pinned prompt version; streams tokens | `502` "language model unavailable" with request id; never a fabricated answer |
| A6 | Audit citations | System | Three layers: target exists, quoted text supported, section/instrument consistent | Invalid citations are listed; answer is marked partial or refused per policy |
| A7 | Present | System | Passages before/with text; citation chips; refusal or partial banner; disclaimer | If passage payload fails after text, text remains but citations show "unavailable" |
| A8 | Feedback | User | Thumbs up/down and optional note linked to `ask_id` | Feedback failure is non-blocking and retried once manually |
| A9 | Save or export | User | Save to folder (P), export with sources (P) | Export failure preserves the answer and offers retry |
| A10 | Trace | System | Record retrieval, prompt version, model, citations, timings | Trace storage failure does not block the answer but is flagged in operations |

### A.3 Decision logic

| Condition | Outcome |
|---|---|
| Sufficient supported evidence | Answer with verified citations |
| Evidence exists but citations fail verification | Partial answer, invalid citations disclosed, no "verified" styling |
| Insufficient evidence | Refusal with the nearest retrieved sections and an explanation |
| Conflicting effective dates | Answer must state which version applies to the chosen `as_of`; if it cannot, refuse |
| Question asks for a rate not in the verified corpus | Refuse or state unavailability; rates remain `LEGAL_VERIFICATION_PENDING` |
| Question asks for the user's own figures | Refuse; redirect to deterministic screens |

### A.4 States

```text
IDLE -> SUBMITTED -> RETRIEVING -> GENERATING -> AUDITING -> ANSWERED
                                                   |-> PARTIAL
                                                   |-> REFUSED
       any stage -> FAILED (retryable or terminal)
ANSWERED/PARTIAL/REFUSED -> FEEDBACK_RECORDED
ANSWERED -> SAVED (P)
```

`ANSWERED`, `PARTIAL` and `REFUSED` are all legitimate terminal outcomes. A refusal is not an error.

### A.5 Invariants

- No answer without at least one verified citation unless the mode is an explicit refusal.
- No amount is generated by the model.
- The disclaimer and `as_of` are attached to every answer, including streamed answers.
- Feedback attaches to a real `ask_id`; a missing id returns `404`.
- Prompt version and model are recorded so an answer can be reproduced or explained later.

### A.6 Acceptance criteria

1. A question with no indexed support returns a refusal, not a guess, in 100% of golden-set unanswerable cases.
2. Every citation rendered resolves to a real section in the corpus; invalid citations are labelled.
3. Streaming shows retrieval evidence before or alongside generated text.
4. A model outage produces an actionable error, not an empty or invented answer.
5. The trace for any answer can reconstruct retrieval, prompt version and citation audit.
6. No raw question or answer appears in server logs (privacy test already enforces the equivalent for reconciliation).

---

## 3. Workflow B — Invoice and document intelligence

**Goal:** turn uploaded invoices into verified, structured records eligible for reconciliation.

**Actors:** Accountant (upload, correct), Finance Manager (review, approve), Reviewer (approve where required).

**Available today:** `POST /check-invoice` (manual fields) and `POST /check-invoice/upload` (single PDF, 5 MB, text layer only) return validation checks. There is no document record, multi-file intake, queue, extraction persistence, confidence model or review workflow.

### B.1 Preconditions

| Item | Requirement |
|---|---|
| Permission | `documents.upload` |
| File | PDF with a text layer, or CSV; ≤ 5 MB each; non-empty; not encrypted |
| Organisation | Active GSTIN configured; storage mode known (ephemeral or retained) |
| OCR | Unavailable; scanned files must be rejected with a clear reason, not silently accepted |

### B.2 Steps

| # | Step | Actor / system | Behaviour | Failure |
|---|---|---|---|---|
| B1 | Select files | Accountant | Multi-select or drop; client checks extension and size before upload | Invalid files listed and excluded; valid files continue |
| B2 | Consent | Accountant | If retention is enabled, explicit consent; otherwise ephemeral processing notice | No consent, no persistence; ephemeral path proceeds |
| B3 | Upload | System | Streamed upload, SHA-256 computed, duplicate check | Duplicate returns existing reference; upload error per file |
| B4 | Validate | System | Type sniffing, empty check, PDF text-layer detection, page count | Unsupported or scanned file rejected with reason |
| B5 | Queue extraction | System | Job enqueued; state `QUEUED` | Queue unavailable shows a retryable error; no fake processing |
| B6 | Extract | System | PDF text extraction and regex fields: GSTIN, invoice number, dates, taxable/tax values, place of supply | Per-file failure isolated; batch continues |
| B7 | Classify | System | Document type and supplier identification; low-confidence fields flagged using server thresholds | Unable to classify → `NEEDS_REVIEW`, never guessed silently |
| B8 | Review | Accountant / Reviewer | Field-by-field verification with evidence region or page | Save failure blocks advancement and preserves edits |
| B9 | Correct | Accountant | Correction requires reason; appends history; original remains | Correction conflict (`409`) shows both versions |
| B10 | Approve | Reviewer | Approves the field snapshot; document becomes eligible | Self-approval blocked where policy requires independence |
| B11 | Reject | Reviewer | Reason required; document excluded from reconciliation | Rejected document remains visible with state and reason |
| B12 | Use | System | Approved documents are linkable to reconciliation inputs | Unapproved documents are never silently included |

### B.3 Decision logic

| Condition | Outcome |
|---|---|
| Text layer present and fields parse | `NEEDS_REVIEW` with confidence per field |
| No text layer or encrypted | `REJECTED` with "OCR unavailable" / "password protected" |
| Duplicate hash | Reference existing document; no second record |
| GSTIN fails format or check digit | Field error; document cannot be approved until corrected |
| Arithmetic inconsistency | Warning plus blocking error depending on policy; shown with the computed difference |
| Unknown supplier | Allowed with a warning; never invented supplier identity |
| Conflicting dates | Blocking field error |

### B.4 States

```text
UPLOADED -> VALIDATED -> QUEUED -> EXTRACTING -> NEEDS_REVIEW -> APPROVED
                                      |              |-> REJECTED
                                      |-> FAILED ----| (retry allowed)
APPROVED -> SUPERSEDED (new version)
DUPLICATE (linked to existing, no new record)
```

Field candidate states: `PENDING -> ACCEPTED | REJECTED -> SUPERSEDED`.

### B.5 Invariants

- The original extraction is never overwritten; corrections are append-only versions.
- Confidence thresholds come from approved server configuration; the UI does not invent a threshold.
- Approval freezes the field snapshot used by reconciliation.
- A rejected or unapproved document cannot influence a financial run.
- No sample invoice, supplier or amount is shown when the queue is empty.

### B.6 Acceptance criteria

1. A scanned PDF is rejected with an explicit OCR-unavailable reason.
2. A duplicate file produces one document record and a visible duplicate link.
3. Every corrected field has an actor, reason and timestamp.
4. Approval is impossible while any blocking field error remains.
5. Reconciliation refuses to use an unapproved document.
6. Per-file failure in a batch never marks the batch complete.

---

## 4. Workflow C — ITC reconciliation

**Goal:** deterministically compare the purchase register with GSTR-2B, explain every mismatch, and produce a reviewed result suitable for GSTR-3B Table 4.

**Actors:** Accountant (import, resolve data issues), Finance Manager (own the run, resolve business exceptions), Reviewer (sign off), Approver (downstream approval).

**Available today:** `POST /reconcile` parses two CSVs, applies five matching passes, ten labels, explanations and a Circular 170 Table 4 draft in memory. Limits: 5 MB per file, 20,000 rows per file, tolerance default ₹1.00. No persistence, no run id, no exception decisions, no review state.

### C.1 Preconditions

| Item | Requirement |
|---|---|
| Permission | `recon.run`; period and GSTIN selected |
| Inputs | Purchase register CSV and GSTR-2B CSV with required columns |
| Period | Books period and 2B return period may differ; the engine classifies `period_diff`, it does not silently align |
| Tolerance | From server configuration (currently `recon_tolerance_rupees = 1.0`); the user may tighten, not widen beyond policy |
| State | No other run for the same period/GSTIN may be in `IN_REVIEW` or `SIGNED_OFF` without explicit supersession |

### C.2 Steps

| # | Step | Actor / system | Behaviour | Failure |
|---|---|---|---|---|
| C1 | Configure | Accountant | Period, GSTIN, tolerance; storage mode stated | Missing GSTIN blocks |
| C2 | Import books | Accountant | Upload; parse; validate required headers and types | Row/column errors listed; no run |
| C3 | Import 2B | Accountant | Same validation; period coverage check | Mismatched period is a warning or blocker per policy |
| C4 | Validate | System | Header mapping confirmation when inexact; totals sanity check; duplicate invoice detection within the file | Invalid schema stops the run with precise errors |
| C5 | Run | System | Parse, match, classify, explain, compile Table 4; deterministic only | Engine error returns a labelled failure; no partial "success" |
| C6 | Summarise | System | Counts and values per category; matched ratio with denominator | None |
| C7 | Review exceptions | FM / Accountant | Assign, resolve, hold or dispute each exception with reason and evidence | Bulk partial success reported per item |
| C8 | Verify blockers | System | Recompute unresolved blockers; evidence completeness | Stale decisions flagged |
| C9 | Sign off | Reviewer | Attestation; run becomes read-only; distinct from preparer | Self-sign-off blocked |
| C10 | Feed draft | System | Signed-off run becomes the only eligible source for GSTR-3B Table 4 | Unsigned run cannot feed a draft |
| C11 | Supersede | FM / Reviewer | New run supersedes old with reason; old stays readable | Concurrent supersession `409` |

### C.3 Deterministic matching order (as implemented)

1. Duplicate invoices within the books file → `duplicate_in_books`.
2. Exact supplier GSTIN plus exact invoice number.
3. Normalised invoice key (case, separators, whitespace).
4. One-character GSTIN typo with the same invoice number and date.
5. Remaining rows → `missing_in_2b` or `missing_in_books`.

Post-match classification adds amount differences, invoice-format issues, period differences, tax-type mismatches and unavailable ITC. The UI must present the pass that produced each match; it must not present a heuristic match as exact.

### C.4 Decision logic for exceptions

| Category | Default recommendation | Requires human decision |
|---|---|---|
| `matched` | None | No |
| `amount_diff` | Compare line items; correct the source | Yes |
| `invoice_no_format` | Normalise if the same invoice is evidenced | Yes |
| `period_diff` | Confirm the correct return period | Yes |
| `gstin_typo` | Verify supplier GSTIN with evidence | Yes |
| `tax_type` | Correct IGST vs CGST/SGST classification | Yes |
| `missing_in_2b` | Hold or dispute; supplier follow-up | Yes |
| `missing_in_books` | Record the purchase or dispute | Yes |
| `itc_unavailable` | Exclude or reverse per rule | Yes |
| `duplicate_in_books` | Remove duplicate | Yes |

No category auto-resolves. A machine match is evidence, not a decision (AX-5).

### C.5 States

```text
CONFIGURED -> VALIDATING -> READY -> RUNNING -> COMPLETED -> IN_REVIEW -> SIGNED_OFF
                    |                    |-> FAILED                  |
                    |-> INVALID           (retry)                   |-> SUPERSEDED
```

Exception: `OPEN -> ASSIGNED -> RESOLVED | HELD | DISPUTED`; reopening appends a decision, it does not erase the prior one.

### C.6 Invariants

- All money is `Decimal`; no float, no model involvement.
- The Table 4 draft is derived only from the deterministic result of this run.
- Sign-off requires zero blocking exceptions and a reviewer different from the preparer.
- A signed-off run is immutable; corrections require a superseding run.
- Ephemeral mode must state that the result will not be retrievable after the session ends.
- Uploads above 1 MB may spool to the host temporary directory; the UI and security page must not claim "zero disk" (blueprint B-02).

### C.7 Acceptance criteria

1. Identical inputs and tolerance produce byte-identical output (deterministic).
2. Every exception exposes both source rows, the difference, the explanation and the statutory reference where one exists.
3. A run cannot be signed off with an unresolved blocking exception.
4. The preparer cannot sign off their own run.
5. A signed-off run cannot be edited; a superseding run preserves the original.
6. The Table 4 rows reconcile exactly to the run totals (sum of sources equals displayed totals).
7. Ephemeral results are visibly labelled and not linked as if persisted.

---

## 5. Workflow D — Reports and GSTR-3B preparation

**Goal:** turn a reviewed reconciliation into a valid Table 4 draft, route it through review and approval, and export it with an unmistakable draft marker.

**Actors:** Finance Manager (prepare), Reviewer (sign off), Approver (approve), Auditor (read).

**Available today:** `compile_table4` returns 4(A)(5), 4(B)(1), 4(B)(2), 4(C), 4(D)(1), 4(D)(2) and an optional review bucket inside the `/reconcile` response. There is no persisted draft, validation service, approval workflow, report service or filing integration.

### D.1 Preconditions

| Item | Requirement |
|---|---|
| Source | A signed-off reconciliation run for the same period and GSTIN |
| Scope | Table 4 only; outward supplies, RCM 4(A)(3), interest and late fee are out of scope and shown as unavailable |
| Permission | `compliance.draft` |
| Separation of duties | Preparer, reviewer and approver are three distinct active members |

### D.2 Steps

| # | Step | Actor / system | Behaviour | Failure |
|---|---|---|---|---|
| D1 | Select source | FM | Only signed-off runs are selectable | No eligible run → prerequisite state |
| D2 | Compile | System | Deterministic Table 4 from run results; source lineage per row | Compilation error leaves no partial draft |
| D3 | Validate | System | Blocking errors (unbalanced totals, missing source, unresolved blockers) and warnings | Blocking errors prevent submission |
| D4 | Review draft | FM | Inspect lineage, warnings, prior-period comparison when available | Save failure preserves state |
| D5 | Submit | FM | Moves to `PENDING_REVIEW`; amounts lock | Concurrent change `409` |
| D6 | Sign off | Reviewer | Evidence check and attestation | Reviewer equals preparer → blocked |
| D7 | Approve | Approver | Final decision with separation from sign-off | Approver equals preparer or reviewer → blocked |
| D8 | Export | FM / Approver | Watermarked PDF/CSV with evidence appendix and provenance | Export failure retryable; no unwatermarked path |
| D9 | File | — | Not available; no filing integration exists | Any "File" button is prohibited |

### D.3 Validation model

| Severity | Examples | Effect |
|---|---|---|
| Blocking | Table 4 totals do not reconcile to source; unresolved blocking exception; source run not signed off; missing GSTIN | Cannot submit |
| Warning | Exceptions held with evidence; period difference accepted; prior-period variance above configured threshold | Submission allowed with explicit acknowledgement |
| Informational | Rounding display, tolerance used, engine version | No acknowledgement |

Rounding is presentational. The underlying statutory rounding rules are not changed by a preference (journey B7).

### D.4 States

```text
DRAFT -> VALIDATED -> PENDING_REVIEW -> SIGNED_OFF -> PENDING_APPROVAL -> APPROVED -> EXPORTED
   ^                        |                 |                |
   |<----- CORRECTION_REQUESTED <-------------+----------------+
   any pre-approval state -> DISCARDED (reason required, audited)
APPROVED is terminal for this version; a change creates a new version.
```

### D.5 Invariants

- The draft marker is permanent on screen, in export file names and inside the file.
- No approved draft can be edited; a new version is required.
- Approval cannot be inferred from sign-off; both are recorded.
- Filing is absent. If ever added, it is a separate authorised action with a verified integration.
- No report or draft contains a value that cannot be traced to a deterministic source.
- Interest and late fee are never estimated.

### D.6 Acceptance criteria

1. A draft cannot be created from an unsigned run.
2. Blocking validation prevents submission and names the exact row and cause.
3. The three actors in prepare, sign-off and approve are distinct.
4. Every export carries "DRAFT — NOT FILED" and a provenance block.
5. An approved draft is immutable and readable by the Auditor.
6. Table 4 totals equal the signed-off run totals exactly.

---

## 6. Workflow E — Legal knowledge base

**Goal:** keep the statutory corpus complete, current and reproducible, and prove retrieval quality before release.

**Actors:** Platform Operator, Admin (organisation-level visibility), GST Practitioner (coverage review), Auditor (read).

**Available today:** manifest ingestion CLI and arq `ingest` job; SHA-256 deduplication; chunking; BGE embeddings; pgvector HNSW; optional FTS; freshness in `/ready`; evaluation CLI and gates. No ingestion API, job history, coverage map, retrieval inspector or publish gate UI.

### E.1 Preconditions

| Item | Requirement |
|---|---|
| Manifest | Valid source list with URLs, types, effective dates and hashes |
| Source authority | Primary statutory sources only; no commentary as law |
| Environment | Embedding model available; database reachable; worker running |
| Legal state | Any statutory rule shipped with the corpus carries a legal verification state; unverified rules are not consumable |

### E.2 Steps

| # | Step | Actor / system | Behaviour | Failure |
|---|---|---|---|---|
| E1 | Curate manifest | Operator | Add/remove sources; effective dates required for statutory text | Invalid manifest rejected before any DB write |
| E2 | Fetch and hash | System | Download, hash, compare with index | Fetch failure isolates the document; run continues |
| E3 | Extract | System | Text extraction from supported formats | No text layer → document failed, not silently empty |
| E4 | Chunk | System | Section-aware chunking with metadata | Chunking anomaly reported |
| E5 | Embed | System | Batch embeddings; deterministic provider in tests | Embedding outage stops the run safely |
| E6 | Upsert | System | One transaction: add/update/remove; unchanged skipped | Transaction failure leaves the previous index intact |
| E7 | Verify | System | Counts, hash coverage, orphan chunks | Mismatch marks the run failed |
| E8 | Inspect | GP / Operator | Retrieval inspector on representative questions | No publish if inspection unavailable |
| E9 | Evaluate | Operator | Golden set and gates; judge optional | Gate failure blocks release |
| E10 | Publish | Operator | Corpus date advances; assistant uses the new index | Rollback restores the prior manifest state |

### E.3 Decision logic

| Condition | Outcome |
|---|---|
| Hash unchanged | Skip; no re-embedding |
| Document removed from manifest | Delete its chunks in the same transaction |
| Effective date missing on statutory text | Reject the source |
| Gate below threshold | Do not publish; keep previous corpus |
| Judge unavailable | Publish may proceed only if deterministic gates pass and the limitation is recorded |
| Rate or rule unverified | Excluded from consumable rules; the assistant must not assert it |

### E.4 States

```text
MANIFEST_VALIDATED -> FETCHING -> EXTRACTING -> CHUNKING -> EMBEDDING -> UPSERTING -> VERIFYING
                                                                                   |-> COMPLETED
                                                                                   |-> FAILED
COMPLETED -> INSPECTED -> EVALUATED -> PUBLISHED | REJECTED
```

### E.5 Invariants

- No partial transaction: a failed run never leaves a half-updated index.
- A document is never marked "in force" without effective dates.
- Evaluation gates are release criteria, not dashboards.
- The corpus is global; it is not tenant data and must not be writable by tenant roles.
- No statutory rate is added to make an answer possible.

### E.6 Acceptance criteria

1. Re-running an unchanged manifest produces zero embedding work.
2. Removing a source removes its chunks atomically.
3. A failed embedding run leaves the previous corpus queryable.
4. Retrieval gates must pass before the corpus date advances.
5. Every indexed statutory document exposes effective dates and a hash.
6. The assistant refuses questions that depend on an unverified rule.

---

## 7. Workflow F — Approval and governance

**Goal:** ensure that financial artefacts are reviewed and approved by authorised, distinct humans, with immutable evidence.

**Actors:** Preparer (FM/Accountant), Reviewer, Approver, Owner (policy), Auditor (read).

**Available today:** nothing. There is no user, membership, role, approval, audit or notification model. The v3.5 proposal specifies four-eyes and RLS, but G1 found critical defects D-01…D-04, including an unreachable recovery path and duplicate-review inconsistencies. Workflow F is **BLOCKED** until those are corrected and re-audited.

### F.1 Preconditions

| Item | Requirement |
|---|---|
| Identity | Authenticated, active membership with a role |
| Tenancy | Server-derived tenant context; client headers are not trusted |
| Artefact | Submitted by a different member than the reviewer; evidence complete |
| Policy | Approval chain configured; at least two active members |
| Blocked dependency | Corrected four-eyes state machine and re-audit (blueprint D-03, G-10, G-11) |

### F.2 Steps

| # | Step | Actor / system | Behaviour | Failure |
|---|---|---|---|---|
| F1 | Submit | Preparer | Artefact moves to pending review with evidence snapshot | Incomplete evidence blocks submission |
| F2 | Assign | System / Admin | Routes to a reviewer by role and workload, excluding the preparer | No eligible reviewer → queue blocked with reason |
| F3 | Review evidence | Reviewer | Checks artefact, trace, prior decisions | Stale evidence flagged |
| F4 | Request correction | Reviewer | Reason required; returns to preparer; audited | Concurrent change `409` |
| F5 | Sign off | Reviewer | Attestation; state `SIGNED_OFF` | Self-review blocked |
| F6 | Assign approver | System | Excludes preparer and reviewer | No eligible approver → blocked |
| F7 | Approve or reject | Approver | Decision with reason; evidence version recorded | Self-approval or same-person chain blocked |
| F8 | Notify | System | Preparer and watchers notified | Notification failure does not alter the decision; it is retried and logged |
| F9 | Audit | System | Immutable event; export controlled | Audit write failure aborts the decision transaction |

### F.3 Separation-of-duties matrix

| Actor | Prepare | Review | Approve |
|---|---|---|---|
| Preparer | Yes | No (same artefact) | No |
| Reviewer | No for the same artefact | Yes | No |
| Approver | No for the same artefact | No for the same artefact | Yes |
| Owner | Yes | Yes, if not preparer | Yes, if not preparer or reviewer |
| Auditor | No | No | No |

The server enforces this matrix. Hiding buttons is insufficient.

### F.4 States

```text
DRAFT -> PENDING_REVIEW -> IN_REVIEW -> SIGNED_OFF -> PENDING_APPROVAL -> APPROVED
                |               |             |                |
                |               |             |                |-> REJECTED
                |               |             |-> CORRECTION_REQUESTED -> DRAFT (new version)
                |               |-> CORRECTION_REQUESTED
                |-> WITHDRAWN (preparer, before review starts)
APPROVED -> EXPORTED (no filing)
```

### F.5 Failure and recovery rules

| Failure | Required behaviour |
|---|---|
| Reviewer unavailable | Reassign with reason; the artefact stays pending, never auto-approves |
| Approver unavailable past deadline | Escalate to Owner; no automatic approval |
| Evidence changes after sign-off | Approval blocked; artefact returns for re-review |
| Concurrent decisions | One succeeds; the other gets `409` with the winning decision |
| Notification failure | Decision stands; notification retried with backoff; failure visible in jobs |
| Audit write failure | Decision rolls back; the user is told nothing was recorded |
| Duplicate review record | Blocked; v3.5 currently has an inconsistency here (G1 D-04) |

### F.6 Invariants

- No auto-approval, ever.
- No approval by the preparer or by the reviewer of the same artefact.
- An approval decision is immutable; reversal requires a new compensating artefact.
- Audit is written in the same transaction as the decision.
- A blocked or stale artefact cannot be approved.

### F.7 Acceptance criteria

1. Three distinct members are required for prepare, review and approve.
2. A reviewer cannot approve their own review step.
3. Concurrent decisions produce exactly one recorded outcome.
4. An audit failure prevents the decision from appearing successful.
5. Every approval exposes the evidence version it relied on.
6. Removing a member mid-workflow leaves the artefact pending and visibly blocked, not approved.

---

## 8. Cross-workflow state and failure matrix

### 8.1 Cross-workflow dependencies

| Upstream | Downstream | Rule |
|---|---|---|
| Document approval (B) | Reconciliation (C) | Only approved documents may be used; otherwise the run uses the uploaded file directly and labels the source as unverified |
| Reconciliation sign-off (C) | GSTR-3B draft (D) | Only signed-off runs may feed a draft |
| GSTR-3B approval (D) | Export (D/RA) | Only approved drafts export without a "PENDING" watermark; drafts export with "DRAFT — NOT FILED" |
| Corpus ingestion (E) | AI answers (A) | Answers use the published corpus date recorded in the trace |
| Approval governance (F) | C, D | Every sign-off and approval is a governance decision, not a separate informal act |

### 8.2 Global failure classes

| Class | HTTP | UI behaviour | Retry |
|---|---|---|---|
| Validation | 422 | Field errors plus summary; focus first invalid field | User corrects |
| Unauthenticated | 401 | Redirect to login with safe `next`; preserve non-sensitive draft | After login |
| Forbidden | 403 | Permission state or toast; no data | No automatic retry |
| Not found / cross-tenant | 404 | Not-found state; no existence disclosure | No |
| Conflict | 409 | Both versions shown; reload required | Manual |
| Rate limited | 429 | Retry-after countdown; submit disabled | Automatic after window |
| Dependency down | 502/503 | Named dependency, request id, retry | Manual or bounded automatic for reads |
| Server error | 500 | Generic message with request id; no stack trace | Manual |
| Partial batch | 207-style payload | Per-item results; never "all succeeded" | Per item |

### 8.3 Notification events

| Event | Recipients | Channel (PROP) |
|---|---|---|
| Document needs review | Assigned reviewer | In-app, email |
| Run ready for review | Reviewer role | In-app, email |
| Exception assigned | Assignee | In-app |
| Draft pending review/approval | Next actor | In-app, email |
| Approval decision | Preparer, watchers | In-app, email |
| Job failed | Submitter, Admin | In-app |
| Evaluation gate failed | Platform Operator | In-app, email |
| Security event (role change, MFA reset) | Owner, affected user | Email |

Notifications never contain invoice numbers, amounts or answer text in email subject lines.

---

## 9. Workflow acceptance test hooks

These become end-to-end tests in the implementation plan. None are claimed as executed.

| ID | Hook | Workflow |
|---|---|---|
| WF-T01 | Unanswerable question returns `refused=true` with nearest sections and no fabricated citation | A |
| WF-T02 | LLM outage returns `502` with request id; no answer text | A |
| WF-T03 | Scanned PDF rejected with OCR-unavailable reason | B |
| WF-T04 | Duplicate upload returns existing reference | B |
| WF-T05 | Correction requires reason and preserves original value | B |
| WF-T06 | Reconciliation is deterministic across repeated runs | C |
| WF-T07 | Sign-off blocked with an unresolved blocking exception | C |
| WF-T08 | Preparer cannot sign off | C |
| WF-T09 | Signed-off run is immutable; supersession preserves the original | C |
| WF-T10 | Table 4 totals equal run totals | C/D |
| WF-T11 | Draft cannot be created from an unsigned run | D |
| WF-T12 | Export always contains the draft marker | D |
| WF-T13 | Three distinct actors required | D/F |
| WF-T14 | Re-ingesting an unchanged manifest performs no embedding | E |
| WF-T15 | Failed ingestion leaves the prior corpus intact | E |
| WF-T16 | Evaluation gate failure blocks publish | E |
| WF-T17 | Concurrent approvals record exactly one decision | F |
| WF-T18 | Audit write failure rolls back the decision | F |
| WF-T19 | Removed member mid-workflow blocks rather than approves | F |
| WF-T20 | No workflow writes a model-generated amount | A–F |

---

*End of feature workflows. All target states, endpoints and controls are PROPOSED unless marked live; workflow F remains BLOCKED pending correction and re-audit of v3.5.*
