# GST COPILOT 2.0

## Enterprise GST Intelligence, Statutory RAG & Deterministic Financial Reconciliation

**Document Type:** System Architecture & Technical Design Specification
**Version:** 2.0
**Status:** Proposed Target Architecture
**Product Category:** Enterprise AI / Financial Intelligence / GST Compliance
**Primary Design:** Decoupled Dual-Engine Architecture
**Backend:** Python / FastAPI
**Frontend:** Vanilla JS / TypeScript / HTML5
**Primary Database:** PostgreSQL + pgvector

---

# 1. Executive Summary

GST Copilot 2.0 is an enterprise-oriented GST intelligence platform designed to assist finance teams, tax professionals, and businesses with statutory GST research, invoice processing, Input Tax Credit (ITC) reconciliation, and compliance preparation.

The platform addresses two distinct engineering problems:

1. **Statutory intelligence:** Understanding complex GST legislation, rules, circulars, notifications, and amendments while providing evidence-grounded explanations.
2. **Financial intelligence:** Processing invoices, comparing purchase registers against GSTR-2B data, identifying discrepancies, applying deterministic tax rules, and producing explainable reconciliation results.

A conventional LLM-based chatbot is insufficient for these requirements because probabilistic text generation cannot independently guarantee legal correctness or mathematically accurate financial calculations.

GST Copilot therefore uses a decoupled dual-engine architecture.

### Engine A — Statutory Intelligence

An evidence-grounded Retrieval-Augmented Generation (RAG) engine responsible for:

- Legal document ingestion.
- Hierarchical statutory parsing.
- Hybrid retrieval.
- Multi-hop question decomposition.
- Legal version and effective-date filtering.
- Evidence coverage validation.
- Citation verification.
- Grounded answer generation.
- Safe abstention.

### Engine B — Deterministic Financial Reconciliation

A rule-driven financial processing engine responsible for:

- Invoice extraction.
- GSTIN validation.
- Invoice normalization.
- Duplicate detection.
- Purchase register and GSTR-2B matching.
- ITC eligibility evaluation.
- Tax calculations.
- Exception detection.
- Reconciliation reporting.

Both engines communicate through a controlled orchestration layer and share verification, security, governance, evaluation, and audit infrastructure.

**Core engineering principle:**

> Use probabilistic AI for language understanding and evidence-grounded explanation. Use deterministic, tested software for financial arithmetic, validation, and consequential business rules.

---

# 2. Product Objectives

## 2.1 Primary objectives

| Objective | Description |
| :--- | :--- |
| Legal intelligence | Provide GST explanations supported by authoritative legal sources |
| Financial accuracy | Perform invoice and tax calculations deterministically |
| ITC reconciliation | Identify matched, missing, duplicate, and mismatched invoices |
| Explainability | Explain the legal and financial reasons behind decisions |
| Auditability | Maintain traceable records of processing and approvals |
| Privacy | Protect sensitive invoices and financial information |
| Enterprise scalability | Support multiple organizations and concurrent workloads |
| Evaluation | Measure AI quality and financial correctness independently |

## 2.2 Intended users

- Finance managers.
- GST practitioners.
- Chartered accountants.
- Tax compliance teams.
- Accounts payable teams.
- Enterprise administrators.
- Authorized reviewers and approvers.

## 2.3 Product boundaries

GST Copilot assists with research, document processing, reconciliation, and return preparation.

It must distinguish between:

- A detected invoice match.
- A potentially eligible ITC transaction.
- A legally verified ITC position.
- A draft return calculation.
- An approved filing.
- An actual filing confirmed by an authorized GST service.

The application must not represent a prepared GSTR-3B draft as an officially filed return.

---

# 3. High-Level System Architecture

## 3.1 Architecture overview

The proposed architecture contains eight major layers:

1. User experience.
2. API gateway and security.
3. Intelligent orchestration.
4. Statutory RAG engine.
5. Deterministic reconciliation engine.
6. Verification and human approval.
7. Output and reporting.
8. Shared infrastructure and governance.

## 3.2 Logical architecture diagram

```
flowchart TB
    U[Finance Users / Tax Professionals]
    UI[Web Dashboard & Workflows]

    U --> UI
    UI --> API[FastAPI Gateway]

    API --> AUTH[Authentication / RBAC]
    AUTH --> TENANT[Tenant Context and Isolation]
    TENANT --> ORCH[AI and Workflow Orchestrator]

    ORCH --> CLASSIFY[Intent Classification]

    CLASSIFY -->|Legal Query| RAG[STATUTORY RAG ENGINE]
    CLASSIFY -->|Financial Query| REC[DETERMINISTIC RECONCILIATION]
    CLASSIFY -->|Combined Query| DUAL[Dual Engine Workflow]

    DUAL --> RAG
    DUAL --> REC

    RAG --> RETRIEVE[Hybrid Retrieval and Reranking]
    RETRIEVE --> LLM[Grounded LLM Generation]
    LLM --> CITE[Citation Verification]

    REC --> OCR[Document Extraction]
    OCR --> MATCH[Invoice Matching]
    MATCH --> RULES[Deterministic Tax Rules]
    RULES --> CALC[Decimal Calculations]

    CITE --> VERIFY[Verification Layer]
    CALC --> VERIFY

    VERIFY --> APPROVAL[Human Approval When Required]
    APPROVAL --> OUTPUT[Verified Business Output]

    OUTPUT --> AUDIT[Audit Events and Observability]

    DB[(PostgreSQL)]
    VDB[(pgvector)]
    STORE[(Encrypted Object Storage)]
    QUEUE[Background Task Queue]

    RAG --> DB
    RAG --> VDB
    REC --> DB
    API --> STORE
    API --> QUEUE
```

## 3.3 Architectural boundaries

The statutory and financial engines must remain independently testable.

The RAG engine must not directly modify financial records.

The financial engine must not depend on generated LLM arithmetic.

The orchestration layer coordinates work but does not replace the authoritative implementation of either engine.

---

# 4. User Experience and Application Layer

## 4.1 Frontend architecture

**Stack:**
- Semantic HTML5, CSS Variables, and Modular JavaScript / TypeScript.
- Real-time SSE (Server-Sent Events) streaming for statutory reasoning.
- Interactive side-drawers for audit trails and passage inspection.
- Dedicated Architecture & Audit view showing live component states.

## 4.2 Main application modules

| Module | Primary functionality |
| :--- | :--- |
| Executive Dashboard | GST overview, financial KPIs, and alerts |
| GST Legal Assistant | Statutory questions and cited explanations |
| Document Management | Invoice upload, processing, and verification |
| ITC Reconciliation | Purchase register versus GSTR-2B comparison |
| GST Reports | Tax summaries and draft preparation |
| Knowledge Base | Legal documents and source versions |
| Audit Logs | User and system activity |
| Evaluation Dashboard | AI and reconciliation quality |
| Administration | Organization, user, and security settings |
| Architecture & Audit | Technical workflow inspection |

---

# 5. API Gateway and Application Layer

FastAPI provides the application boundary between the frontend and backend services.

## 5.1 Responsibilities

- Authentication.
- Authorization.
- Tenant identification.
- Request validation.
- Rate limiting.
- Request correlation (`x-request-id`).
- File-upload validation.
- Service routing.
- Error handling.
- Response normalization.

## 5.2 Proposed API structure

```
/api/v1
    /auth
        /login
        /refresh
        /logout

    /organizations
        /profile
        /settings

    /assistant
        /query
        /history
        /feedback

    /legal
        /search
        /sources
        /citations
        /versions

    /documents
        /upload
        /status
        /extract
        /review

    /invoices
        /list
        /details
        /validate

    /reconciliation
        /create
        /execute
        /results
        /exceptions
        /approve

    /reports
        /itc
        /gstr3b-draft
        /export

    /knowledge-base
        /documents
        /ingestion
        /index-status

    /audit
        /events

    /evaluation
        /runs
        /metrics

    /admin
        /users
        /roles
        /policies
```

---

# 6. Intelligent Orchestration Layer

The orchestration layer determines which engine or workflow should process a request.

## 6.1 Query classification

| Request type | Example | Destination |
| :--- | :--- | :--- |
| Legal | Can ITC be claimed on a particular expense? | Statutory RAG |
| Financial | Compare purchase register with GSTR-2B | Reconciliation |
| Combined | Explain why a matched invoice may not qualify for ITC | Both engines |
| Unsupported | Question outside available GST evidence | Clarification or abstention |

---

# 7. Engine A — Statutory Intelligence and Advanced RAG

## 7.1 Purpose

Engine A answers questions about GST legislation using retrieved authoritative source documents. It is responsible for evidence discovery and legal explanation, not independent legal certification.

## 7.2 Source registry

The source registry supports:
- Central Goods and Services Tax Act.
- CGST Rules.
- Relevant amendments.
- CBIC notifications.
- CBIC circulars.
- GST Council resources.

## 7.3 Embedding and retrieval stack

- **Embedding model**: `BAAI/bge-large-en-v1.5` (1024 dimensions)
- **Vector storage**: PostgreSQL + `pgvector` (HNSW cosine index)
- **Keyword search**: PostgreSQL full-text search (`ts_rank_cd` cover density ranking)
- **Fusion**: Reciprocal Rank Fusion (RRF, $k=60$)
- **Reranker**: `BAAI/bge-reranker-base` cross-encoder

---

# 8. Engine B — Deterministic GST Reconciliation

## 8.1 Purpose

Engine B processes financial documents and compares structured invoice information using deterministic application logic.

## 8.2 Input sources

- Purchase register CSV.
- Purchase register XLSX.
- Invoice PDF / images (OCR).
- Authorized GSTR-2B exports.

## 8.3 GSTIN validation

1. Format and length validation (15 alphanumeric characters).
2. State code validation (01–37).
3. PAN format validation.
4. Entity code validation.
5. Checksum validation: ISO/IEC 7064 Mod 37,36 (Luhn-mod-36).

## 8.4 Financial arithmetic

All calculations use Python `Decimal` with `ROUND_HALF_UP` precision:
```python
from decimal import Decimal, ROUND_HALF_UP

taxable_value = Decimal("10000.00")
tax_rate = Decimal("18")
tax_amount = (taxable_value * tax_rate / Decimal("100")).quantize(
    Decimal("0.01"), rounding=ROUND_HALF_UP
)
```

## 8.5 Circular 170 / GSTR-3B Table 4 Classification

- **Table 4(A)(5)**: Eligible matched ITC.
- **Table 4(B)(1)**: Permanent reversals under Rules 38, 42, 43, and Section 17(5) blocked credits.
- **Table 4(B)(2)**: Temporary reversals under Rule 37 (180-day vendor non-payment) and Section 16(2)(b) goods in transit.
- **Table 4(C)**: Net ITC Available = $\text{Table 4(A)} - \text{Table 4(B)}$.
- **Table 4(D)**: Reclaims and ineligible credits under Section 16(4) / PoS restrictions.

---

# 9. Confidence, Verification and Human Approval

Maintain independent confidence signals:
- OCR confidence.
- Retrieval quality score.
- Evidence coverage status.
- Citation support score.
- Matching certainty.
- Calculation validation status.
- Approval status.

**Routing Policy:**
- All mandatory validations pass: Continue automatically.
- Uncertain extraction or matching: Route to Human Review Queue.
- Incomplete legal evidence: Abstain or request clarification.
- Invalid GSTIN or hard validation failure: Reject immediately.
- Material financial discrepancy: Mandatory Human Review.

> **Rule:** A high model confidence score must never override a hard validation failure.

---

# 10. Security, Privacy and Zero-Persistence Verification

- **In-Memory Processing**: Ephemeral memory processing for uploaded invoices.
- **Zero Raw Field Logging**: Sensitive invoice line items and tax identifiers are excluded from general server logs.
- **Audit Logging**: Traceable metadata (request ID, timestamp, outcome, rule versions) without sensitive PII.
- **Data Protection**: Encryption in transit (TLS) and encryption at rest for permitted persistent records.

---

# 11. Technology Stack Summary

| Layer | Technology |
| :--- | :--- |
| Frontend | Vanilla JS, CSS Variables, HTML5 / Future: React + TypeScript |
| Backend | Python 3.12+, FastAPI |
| Orchestration | Explicit Service Workflows / Future: LangGraph |
| Embeddings | BAAI/bge-large-en-v1.5 (1024-dim) |
| Vector Search | PostgreSQL + pgvector |
| Sparse Search | PostgreSQL Full-Text Search (ts_rank_cd) |
| Reranker | BAAI/bge-reranker-base |
| Database | PostgreSQL |
| Testing | Pytest, Hypothesis |
| Linter & Typing | Ruff, MyPy |
| Observability | OpenTelemetry, Structured JSON Logging |

---

# 12. Final Architecture Statement

GST Copilot 2.0 is designed as a dual-engine enterprise GST intelligence system. Its statutory RAG engine transforms authoritative GST legislation into searchable, version-aware, and evidence-grounded explanations. Its deterministic reconciliation engine transforms financial documents into structured, validated, and reproducible financial results.

**GST Copilot 2.0 — Ask. Analyze. Reconcile. Verify. Comply.**
