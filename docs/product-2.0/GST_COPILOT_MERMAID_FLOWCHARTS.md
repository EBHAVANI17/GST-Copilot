# GST Copilot 2.0 — Mermaid Flowcharts

| Field | Value |
|---|---|
| Document state | DESIGN DELIVERABLE — 20 diagrams describing target behaviour; none describes implemented functionality unless the caption says LIVE |
| Prepared | 2026-11-05 |
| Diagrams | 20 (M-01 … M-20) |
| Validation | Every diagram is parsed with Mermaid 11 before publication; results are recorded in section 21 |
| Scope | Journeys, authentication, authorisation, both engines, governance, ingestion, evaluation, deployment and failure handling |

Reading rules:

- A diagram without "LIVE" in its caption is a design target.
- Decision nodes reflect server decisions, not client rendering.
- Failure paths are drawn where they matter; omitted failure paths are listed in the prose.
- Labels use plain language; no internal hostnames, secrets or customer data.

---

## M-01 · Public to authenticated journey

**Purpose:** show every entry path from anonymous visitor to the application.

```mermaid
flowchart TD
  L["Landing page"] --> Q{"Has account?"}
  Q -->|"No"| REG["Register"]
  Q -->|"Yes"| LOGIN["Login"]
  REG --> VER["Verify email"]
  VER -->|"Token valid"| ONB["Organisation onboarding"]
  VER -->|"Expired or used"| RESEND["Resend verification"]
  RESEND --> VER
  LOGIN --> MFA{"MFA enrolled?"}
  MFA -->|"Yes"| CHAL["MFA challenge"]
  MFA -->|"No"| ORG{"Multiple organisations?"}
  CHAL -->|"Verified"| ORG
  CHAL -->|"Failed or expired"| LOGIN
  ORG -->|"One"| APP["Application shell"]
  ORG -->|"Several"| PICK["Organisation chooser"]
  PICK --> APP
  ONB -->|"Complete"| APP
  ONB -->|"Save and exit"| ONB
  LOGIN -->|"Forgot password"| RESET["Reset password"]
  RESET --> LOGIN
  APP -->|"Session expires"| LOGIN
```

Notes: account suspension, locked accounts and unverified email are rendered as explicit states, not silent redirects. An invitation link enters at registration or login and then joins the inviting organisation instead of creating one.

---

## M-02 · Registration, verification and activation

**Purpose:** show account creation without revealing whether an email exists.

```mermaid
flowchart TD
  F["Registration form"] --> V{"Input valid?"}
  V -->|"No"| ERR["Field errors and summary"]
  ERR --> F
  V -->|"Yes"| RL{"Rate limit exceeded?"}
  RL -->|"Yes"| WAIT["Retry after window"]
  WAIT --> F
  RL -->|"No"| CREATE["Create account in PENDING_VERIFICATION"]
  CREATE --> SEND["Queue verification email"]
  SEND --> DEL{"Email delivery configured?"}
  DEL -->|"No"| NODEL["Show setup error in development only"]
  DEL -->|"Yes"| MAIL["User receives link"]
  MAIL --> TOK{"Token valid and unused?"}
  TOK -->|"No"| BAD["Generic invalid link state"]
  TOK -->|"Yes"| ACT["Activate account"]
  ACT --> AUD["Write activation audit event"]
  AUD --> NEXT["Continue to onboarding"]
  BAD --> RESEND["Request a new link"]
  RESEND --> SEND
```

Notes: the response to registration never states whether an email is already registered. Production fails closed when email delivery is unavailable; it does not display the link.

---

## M-03 · Organisation onboarding

**Purpose:** show the resumable twelve-step setup and its blocking states.

```mermaid
flowchart TD
  W["Welcome"] --> P["Organisation profile"]
  P --> B["Business details"]
  B --> G["Add at least one GSTIN"]
  G --> GC{"Format and check digit valid?"}
  GC -->|"No"| GERR["Inline correction guidance"]
  GERR --> G
  GC -->|"Yes"| GV{"Verification integration available?"}
  GV -->|"Yes, active"| VOK["VERIFIED_ACTIVE"]
  GV -->|"Yes, inactive"| VFAIL["VERIFICATION_FAILED"]
  GV -->|"No"| VFOR["FORMAT_ONLY"]
  VOK --> FY["Financial year"]
  VFAIL --> FY
  VFOR --> FY
  FY --> PREF["Reporting preferences"]
  PREF --> TEAM["Invite team"]
  TEAM --> ROLES["Assign roles"]
  ROLES --> OWN{"At least one Owner?"}
  OWN -->|"No"| OWNERR["Blocking role error"]
  OWNERR --> ROLES
  OWN -->|"Yes"| NOTIF["Notification preferences"]
  NOTIF --> REV["Review summary"]
  REV -->|"Edit a step"| P
  REV -->|"Create organisation"| DONE["Onboarding complete"]
  DONE --> APP["Overview with first-run checklist"]
  P -.->|"Save and exit"| RESUME["Resume later"]
  RESUME -.-> P
```

Notes: optional steps remain optional; the checklist does not mark the organisation complete on click, only on real configuration.

---

## M-04 · Session lifecycle

**Purpose:** define server-enforced session states.

```mermaid
stateDiagram-v2
  [*] --> Anonymous
  Anonymous --> Challenge: valid credentials
  Anonymous --> Locked: repeated failures
  Locked --> Anonymous: lockout window ends
  Challenge --> Authenticated: MFA verified
  Challenge --> Anonymous: invalid or expired code
  Authenticated --> Warning: idle 25 minutes
  Warning --> Authenticated: stay signed in
  Warning --> Expired: idle 30 minutes
  Authenticated --> Expired: absolute 12 hours
  Authenticated --> Anonymous: logout
  Authenticated --> Anonymous: password changed
  Authenticated --> Anonymous: membership removed
  Expired --> Anonymous: sign in again
```

Notes: session rotation occurs on login and privilege change. Refresh-token reuse revokes the family. A role change re-evaluates permissions on the next request.

---

## M-05 · Route guard and authorisation decision

**Purpose:** show that authorisation is server-derived and that cross-tenant objects return 404.

```mermaid
flowchart TD
  R["Request to an app route"] --> S{"Valid session?"}
  S -->|"No"| L["Redirect to login with safe next"]
  S -->|"Yes"| E{"Email verified?"}
  E -->|"No"| VER["Verification screen"]
  E -->|"Yes"| O{"Onboarding complete?"}
  O -->|"No"| ONB["Current onboarding step"]
  O -->|"Yes"| M{"Active membership?"}
  M -->|"No"| NA["No access page"]
  M -->|"Yes"| P{"Route permission held?"}
  P -->|"No"| DENY["Permission denied without data fetch"]
  P -->|"Yes"| OBJ["Load object scoped to tenant"]
  OBJ --> T{"Object tenant matches context?"}
  T -->|"No"| NF["404 not found"]
  T -->|"Yes"| OK["Render permitted data"]
  H["Client supplied tenant or role header"] -.->|"Ignored"| S
```

Notes: the client guard is a convenience. The API repeats every check; a stale client cannot grant access.

---

## M-06 · Statutory question pipeline (Engine A)

**Purpose:** show retrieval, generation and audit stages. The pipeline is LIVE for single-turn questions; the trace and history surfaces are PROPOSED.

```mermaid
flowchart LR
  Q["User question and as_of"] --> LIM{"Within length and rate limits?"}
  LIM -->|"No"| REJ["Validation or rate-limit response"]
  LIM -->|"Yes"| EMB["Embed query"]
  EMB --> RET["Vector search with date filter"]
  RET --> HYB{"Hybrid retrieval enabled?"}
  HYB -->|"Yes"| FTS["Full-text search and RRF fusion"]
  HYB -->|"No"| RER
  FTS --> RER["Cross-encoder rerank"]
  RER --> EXP["Section expansion"]
  EXP --> GLS["Glossary expansion"]
  GLS --> MH{"Multi-hop needed?"}
  MH -->|"Yes"| DEC["Decompose and fuse sub-queries"]
  MH -->|"No"| PRM
  DEC --> PRM["Grounded prompt with pinned version"]
  PRM --> LLM["Generate answer tokens"]
  LLM --> CIT["Three-layer citation audit"]
  CIT --> OUT["Answer, partial or refusal with passages"]
  OUT --> LOG["Record ask log and trace"]
  LOG --> FB["Optional thumbs feedback"]
```

Notes: retrieval failure never produces a generated answer. The model is never given customer financial data.

---

## M-07 · Citation audit and abstention

**Purpose:** show the exact conditions for verified, partial and refused answers.

```mermaid
flowchart TD
  R["Retrieved passages"] --> ENO{"Enough evidence?"}
  ENO -->|"No"| REF["Refusal with nearest sections"]
  ENO -->|"Yes"| GEN["Grounded answer"]
  GEN --> L1{"Cited target exists?"}
  L1 -->|"No"| INV["Record invalid citation"]
  L1 -->|"Yes"| L2{"Quoted text supported?"}
  L2 -->|"No"| INV
  L2 -->|"Yes"| L3{"Section and instrument consistent?"}
  L3 -->|"No"| INV
  L3 -->|"Yes"| VAL["Verified citation"]
  INV --> SCORE["Compute completeness"]
  VAL --> SCORE
  SCORE --> ANY{"Any invalid citation?"}
  ANY -->|"No"| ANS["Answer with verified citations"]
  ANY -->|"Yes"| PART["Partial answer with disclosed invalid citations"]
  REF --> DISP["Disclaimer, as_of and corpus date"]
  ANS --> DISP
  PART --> DISP
  DISP --> USER["Return to user"]
```

Notes: a refusal is a valid outcome. No answer may be styled as verified without passing all three layers.

---

## M-08 · Document intake and extraction (Engine B)

**Purpose:** show upload validation, deduplication, extraction and routing to review.

```mermaid
flowchart TD
  U["Select one or many files"] --> TYPE{"Accepted type and size?"}
  TYPE -->|"No"| UERR["Per-file rejection with reason"]
  TYPE -->|"Yes"| HASH["Compute SHA-256"]
  HASH --> DUP{"Duplicate in tenant?"}
  DUP -->|"Yes"| LINK["Link existing document and stop"]
  DUP -->|"No"| STORE["Stream upload and create record"]
  STORE --> LAYER{"PDF text layer present?"}
  LAYER -->|"No"| OCR["Reject: OCR unavailable"]
  LAYER -->|"Yes"| QUEUE["Queue extraction job"]
  QUEUE --> EXTRACT["Extract fields heuristically"]
  EXTRACT --> CLASS["Classify document and supplier"]
  CLASS --> CONF{"Any field below threshold?"}
  CONF -->|"Yes"| REVIEW["Needs review"]
  CONF -->|"No"| REVIEW
  REVIEW --> DONE["Review queue"]
  EXTRACT -->|"Job fails"| FAIL["Failed state with reason"]
  FAIL --> RETRY["Manual retry"]
  RETRY --> QUEUE
```

Notes: no confidence threshold is invented in the UI; it comes from approved server configuration. A batch never reports overall success when any file failed.

---

## M-09 · Field review and correction lifecycle

**Purpose:** define document review states and append-only corrections.

```mermaid
stateDiagram-v2
  [*] --> Uploaded
  Uploaded --> Extracting: job starts
  Extracting --> NeedsReview: extraction complete
  Extracting --> Failed: extraction error
  Failed --> Extracting: retry
  NeedsReview --> NeedsReview: correction with reason
  NeedsReview --> Approved: reviewer approves snapshot
  NeedsReview --> Rejected: reviewer rejects with reason
  Approved --> Superseded: new document version
  Rejected --> [*]
  Superseded --> [*]
```

Notes: corrections never overwrite the original extraction; each correction records actor, old value, new value and reason. Approval freezes the snapshot used by reconciliation.

---

## M-10 · ITC reconciliation pipeline (Engine B)

**Purpose:** show parsing, the five matching passes, classification, explanation and Table 4 compilation.

```mermaid
flowchart TD
  A["Purchase register CSV"] --> V["Validate schema and limits"]
  B["GSTR-2B CSV"] --> V
  V -->|"Invalid"| ERR["Row and column errors; no run"]
  V -->|"Valid"| PARSE["Parse with Decimal amounts"]
  PARSE --> DUP["Detect duplicates within books"]
  DUP --> M1["Pass 1: exact GSTIN and invoice number"]
  M1 --> M2["Pass 2: normalised invoice key"]
  M2 --> M3["Pass 3: one-character GSTIN typo"]
  M3 --> M4["Pass 4: remaining rows classified unmatched"]
  M4 --> CLS["Classify ten labels"]
  CLS --> EXP["Explain each mismatch"]
  EXP --> T4["Compile Table 4 draft"]
  T4 --> RES["Run result with summary and lineage"]
  RES --> PERSIST{"Retention enabled?"}
  PERSIST -->|"No"| EPH["Ephemeral result; not retrievable"]
  PERSIST -->|"Yes"| SAVE["Persist immutable run"]
```

Notes: pass numbering in the UI reflects the implemented matching order; duplicate detection runs before matching. No pass uses probabilistic inference. Totals are `Decimal` and reproduce exactly.

---

## M-11 · Exception decision lifecycle

**Purpose:** define human decisions on reconciliation exceptions.

```mermaid
stateDiagram-v2
  [*] --> Open
  Open --> Assigned: assign reviewer
  Assigned --> Open: unassign
  Assigned --> Resolved: corrected in books
  Assigned --> Resolved: accepted GSTR-2B position
  Assigned --> Held: awaiting supplier evidence
  Assigned --> Disputed: supplier dispute raised
  Held --> Resolved: evidence received
  Held --> Disputed: dispute confirmed
  Disputed --> Resolved: resolution agreed
  Resolved --> Open: reopen with reason
  Resolved --> [*]: run signed off
```

Notes: every transition requires a reason except assignment. Reopening appends a decision; it does not erase the previous one. No category auto-resolves.

---

## M-12 · GSTR-3B compilation and validation

**Purpose:** show deterministic draft creation and the blocking validation gate.

```mermaid
flowchart TD
  RUN["Signed-off reconciliation run"] --> ELIG{"Eligible source?"}
  ELIG -->|"No"| BLOCK["Prerequisite state; no draft"]
  ELIG -->|"Yes"| COMP["Compile Table 4 deterministically"]
  COMP --> VAL["Validate totals, sources and blockers"]
  VAL --> SEV{"Any blocking error?"}
  SEV -->|"Yes"| FIX["Draft stays editable; submission disabled"]
  FIX --> VAL
  SEV -->|"No"| WARN{"Warnings acknowledged?"}
  WARN -->|"No"| ACK["Request acknowledgement"]
  ACK --> WARN
  WARN -->|"Yes"| SUB["Submit for review; amounts lock"]
  SUB --> REV["Reviewer sign-off"]
  REV --> APP["Approver decision"]
  APP -->|"Approved"| EXP["Watermarked export: DRAFT NOT FILED"]
  APP -->|"Correction"| FIX
```

Notes: outward supplies, reverse charge 4(A)(3), interest and late fee are not computed and are shown as unavailable, not zero. Filing is absent.

---

## M-13 · Four-eyes governance state machine

**Purpose:** show prepare, review and approve as distinct acts by distinct people.

```mermaid
stateDiagram-v2
  [*] --> Draft
  Draft --> PendingReview: submit
  Draft --> Withdrawn: withdraw before review
  PendingReview --> InReview: reviewer opens
  PendingReview --> Withdrawn: withdraw before decision
  InReview --> CorrectionRequested: request correction
  CorrectionRequested --> Draft: preparer revises
  InReview --> SignedOff: reviewer signs off
  SignedOff --> PendingApproval: route to approver
  PendingApproval --> CorrectionRequested: approver requests correction
  PendingApproval --> Approved: approver approves
  PendingApproval --> Rejected: approver rejects
  Approved --> [*]
  Rejected --> [*]
  Withdrawn --> [*]
```

Notes: the preparer cannot review or approve the same artefact; the reviewer cannot approve it. This workflow is BLOCKED until the v3.5 four-eyes defects are corrected and re-audited.

---

## M-14 · Knowledge ingestion transaction

**Purpose:** show manifest ingestion, hashing, embedding and atomic index update.

```mermaid
flowchart TD
  M["Manifest"] --> MV{"Valid and dates present?"}
  MV -->|"No"| MERR["Reject manifest before DB writes"]
  MV -->|"Yes"| FETCH["Fetch sources"]
  FETCH --> HASH["Compute SHA-256 per document"]
  HASH --> SAME{"Unchanged?"}
  SAME -->|"Yes"| SKIP["Skip document"]
  SAME -->|"No"| EXT["Extract text"]
  EXT --> LAYER{"Text layer present?"}
  LAYER -->|"No"| DFAIL["Document failed; run continues"]
  LAYER -->|"Yes"| CHUNK["Section-aware chunking"]
  CHUNK --> EMB["Embed chunks"]
  EMB --> TX["One transaction: upsert and remove absent"]
  TX -->|"Failure"| ROLL["Rollback; previous corpus intact"]
  TX -->|"Success"| VER["Verify counts and hashes"]
  VER -->|"Mismatch"| FAIL["Run failed"]
  VER -->|"OK"| DONE["Run complete"]
  SKIP --> VER
  DFAIL --> VER
```

Notes: the corpus is global, not tenant data. Ingestion is CLI and worker only today; the API is proposed.

---

## M-15 · Evaluation release gate

**Purpose:** show how quality gates decide whether a corpus or prompt change may be released.

```mermaid
flowchart TD
  C["Candidate corpus or prompt"] --> RUN["Run golden set"]
  RUN --> MET["Compute hit at k, MRR, section hit, context recall"]
  MET --> CIT["Compute citation accuracy"]
  CIT --> JUDGE{"Judge enabled?"}
  JUDGE -->|"Yes"| FAI["Compute faithfulness and correctness"]
  JUDGE -->|"No"| GATE
  FAI --> GATE{"All thresholds met?"}
  GATE -->|"No"| BLOCK["Block release and record failing questions"]
  GATE -->|"Yes"| PUB["Publish corpus or prompt version"]
  BLOCK --> FIX["Investigate retrieval or prompt"]
  FIX --> RUN
  PUB --> TRACE["Record version in answer traces"]
```

Notes: thresholds are configuration, not marketing. A green gate is valid only for the dataset and environment that produced it.

---

## M-16 · Report and export lifecycle

**Purpose:** define asynchronous export states, expiry and revocation.

```mermaid
stateDiagram-v2
  [*] --> Queued
  Queued --> Running: worker starts
  Running --> Completed: file stored and hashed
  Running --> Failed: generation error
  Failed --> Queued: retry
  Completed --> Expired: retention elapsed
  Completed --> Revoked: link revoked
  Expired --> [*]
  Revoked --> [*]
```

Notes: every export records requester, contents, row count and hash. Raw-row exports require an additional permission. Downloads are audited. No public share links.

---

## M-17 · Tenant isolation at the request boundary

**Purpose:** show server-derived tenancy and the 404 rule for cross-tenant objects.

```mermaid
flowchart TD
  BR["Browser request"] --> GW["Gateway adds request id"]
  GW --> AU["Resolve session server-side"]
  AU --> MEM["Load active membership"]
  MEM --> TEN["Derive tenant and permissions"]
  HDR["Client tenant or role header"] -.->|"Never trusted"| TEN
  TEN --> RT{"Route permission?"}
  RT -->|"No"| FORB["403 permission state"]
  RT -->|"Yes"| LOAD["Load object by opaque id"]
  LOAD --> MATCH{"Object tenant equals context?"}
  MATCH -->|"No"| NF["404 not found"]
  MATCH -->|"Yes"| RLS["Query under RLS and tenant GUC"]
  RLS --> DATA["Return scoped data"]
  DATA --> AUD["Audit sensitive access where required"]
```

Notes: RLS, FORCE RLS and composite foreign keys are proposed in v3.5 and blocked by G1. This diagram describes the target, not the current service.

---

## M-18 · Deployment topology

**Purpose:** show the target runtime boundaries and data paths.

```mermaid
flowchart LR
  subgraph EDGE["Edge"]
    U["Browser"]
    CDN["CDN and static assets"]
    WAF["WAF and rate limiting"]
    ING["Ingress"]
  end
  subgraph APP["Application"]
    API1["API replica 1"]
    API2["API replica 2"]
    MG["Model gateway"]
    WRK["Worker replicas"]
  end
  subgraph DATA["Data"]
    PG["Postgres primary"]
    REP["Read replica"]
    RED["Redis"]
    OBJ["Object storage"]
  end
  subgraph OPS["Operations"]
    OBS["Logs, metrics, traces"]
    EVAL["Evaluation jobs"]
    BAK["Backup and restore"]
  end
  U --> CDN
  U --> WAF
  WAF --> ING
  ING --> API1
  ING --> API2
  API1 --> MG
  API2 --> MG
  API1 --> PG
  API2 --> PG
  API1 --> RED
  API2 --> RED
  API1 --> OBJ
  WRK --> PG
  WRK --> RED
  WRK --> OBJ
  PG --> REP
  API1 --> OBS
  WRK --> OBS
  EVAL --> PG
  BAK --> PG
  BAK --> OBJ
```

Notes: the current deployment is Docker Compose with one API process and one worker. This target is proposed. The LLM is reached only through the model gateway; no browser ever calls it directly.

---

## M-19 · Degradation and incident decision

**Purpose:** show how dependency failures affect each engine independently.

```mermaid
flowchart TD
  S["Synthetic check fails"] --> W{"Which dependency?"}
  W -->|"Model provider"| MOD["Assistant unavailable; reconciliation unaffected"]
  W -->|"Embedding provider"| EMB["Retrieval and ingestion fail; no new corpus"]
  W -->|"Postgres"| DB["All persisted reads and writes fail closed"]
  W -->|"Redis"| RD["Queue and sessions fail; jobs rejected clearly"]
  W -->|"Object storage"| OBJ["Uploads and exports fail per file"]
  MOD --> BAN["Banner plus request id"]
  EMB --> BAN
  DB --> BAN
  RD --> BAN
  OBJ --> BAN
  BAN --> ALERT["Alert operator with dependency name"]
  ALERT --> RESTORE{"Dependency restored?"}
  RESTORE -->|"No"| DEG["Remain degraded; no retries of financial writes"]
  RESTORE -->|"Yes"| READY["Readiness recovers; verify with checks"]
  DEG --> ALERT
```

Notes: financial mutations are never retried automatically. Reads may retry with backoff. The assistant and the deterministic engine fail independently.

---

## M-20 · End-to-end period close

**Purpose:** tie the six workflows into the monthly close sequence and show where human authority is required.

```mermaid
flowchart LR
  UP["Upload purchase register"] --> T2B["Import GSTR-2B"]
  T2B --> VAL["Validate inputs"]
  VAL --> RUN["Run reconciliation"]
  RUN --> EXC["Review and resolve exceptions"]
  EXC --> CHK{"Blocking exceptions remain?"}
  CHK -->|"Yes"| EXC
  CHK -->|"No"| SIGN["Reviewer signs off run"]
  SIGN --> DRAFT["Compile GSTR-3B Table 4"]
  DRAFT --> DV{"Blocking validation?"}
  DV -->|"Yes"| FIX["Correct source or draft"]
  FIX --> DV
  DV -->|"No"| SUB["Submit draft for review"]
  SUB --> REV["Reviewer sign-off"]
  REV --> APP["Approver approval"]
  APP --> EXP["Export watermarked draft"]
  EXP --> PORTAL["File on GST portal outside the product"]
  SIGN -.->|"Separation of duties"| REV
  REV -.->|"Distinct approver"| APP
```

Notes: the product stops at export. Filing happens on the GST portal and is never represented as completed by GST Copilot.

---

## 21. Validation record

Validation method: every `mermaid` block was extracted from this file and parsed with Mermaid 11.17.2 under Node 22.16.0 with a JSDOM document, using `mermaid.parse()`. Parsing proves syntactic and structural validity; it does not prove that a renderer will lay out the diagram attractively, and it does not validate the factual claims in the captions.

Execution: 2026-11-05. Result: 20 blocks detected, 20 parsed, 0 failures.

| Diagram | Parsed type | Result |
|---|---|---|
| M-01 | flowchart-v2 | PASS |
| M-02 | flowchart-v2 | PASS |
| M-03 | flowchart-v2 | PASS |
| M-04 | stateDiagram | PASS |
| M-05 | flowchart-v2 | PASS |
| M-06 | flowchart-v2 | PASS |
| M-07 | flowchart-v2 | PASS |
| M-08 | flowchart-v2 | PASS |
| M-09 | stateDiagram | PASS |
| M-10 | flowchart-v2 | PASS |
| M-11 | stateDiagram | PASS |
| M-12 | flowchart-v2 | PASS |
| M-13 | stateDiagram | PASS |
| M-14 | flowchart-v2 | PASS |
| M-15 | flowchart-v2 | PASS |
| M-16 | stateDiagram | PASS |
| M-17 | flowchart-v2 | PASS |
| M-18 | flowchart-v2 | PASS |
| M-19 | flowchart-v2 | PASS |
| M-20 | flowchart-v2 | PASS |

A diagram that fails validation is corrected, never silently removed. Rendering to SVG/PNG was not performed; layout quality is therefore unverified.

---

*End of Mermaid flowcharts. Diagrams describe the target system; only the AI pipeline, deterministic engine, ingestion CLI and health checks correspond to live code.*
