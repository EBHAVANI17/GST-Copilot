# GST Copilot 2.0: Technical Implementation Blueprint

**Document Type:** Engineering Implementation Blueprint & Architecture Mapping
**Version:** 2.0
**Status:** Approved for Implementation
**Target Repository:** `gst-copilot`

---

## 1. Module-by-Module Codebase Architecture

The codebase is structured into strictly bounded contexts to enforce the separation between probabilistic statutory synthesis and deterministic financial computation:

```
src/gst_copilot/
├── __init__.py
├── config.py                     # Pydantic BaseSettings (DB, CORS, Models, Tolerances)
├── logging.py                    # JSON structured logging with x-request-id correlation
│
├── api/                          # Application Boundary & Gateway Layer
│   ├── main.py                   # FastAPI app factory, CORS, exception handling, tracing
│   ├── ask.py                    # POST /ask and /ask/stream (Legal statutory RAG)
│   ├── reconcile.py              # POST /reconcile (In-memory books vs 2B matching)
│   ├── check_invoice.py          # POST /check-invoice (Luhn-mod-36 & single invoice rules)
│   ├── feedback.py               # POST /feedback (User thumbs up/down audit)
│   ├── health.py                 # GET /health and /ready (Startup model warm-up)
│   └── warmup.py                 # Async model pre-loading (Embedder & Reranker)
│
├── orchestration/                # Intelligent Dual-Engine Routing Layer
│   ├── __init__.py
│   ├── classifier.py             # Query intent classification (Legal / Recon / Combined / Trap)
│   ├── router.py                 # Master orchestrator coordinating Engine A and Engine B
│   └── workflow.py               # Stateful combined query workflows
│
├── legal/                        # Engine A: Statutory Intelligence & Advanced RAG
│   ├── __init__.py
│   ├── parser.py                 # Legal structure detection (Sections, Subsections, Provisos)
│   ├── chunker.py                # Parent-child hierarchical chunking (250-tok child / full parent)
│   ├── embeddings.py             # BAAI/bge-large-en-v1.5 dense vector wrapper
│   ├── retrieval.py              # Hybrid retrieval: pgvector (HNSW) + PostgreSQL FTS (ts_rank_cd)
│   ├── rrf.py                    # Reciprocal Rank Fusion (k=60)
│   ├── reranker.py               # BAAI/bge-reranker-base cross-encoder
│   ├── multihop.py               # Multi-hop query plan & legal subclaim decomposition
│   ├── citations.py              # 3-layer citation verification (Presence, Passage, Entailment)
│   └── temporal.py               # Statutory as-of date & effective amendment filter
│
├── recon/                        # Engine B: Deterministic Financial Reconciliation
│   ├── __init__.py
│   ├── models.py                 # Immutable Invoice dataclasses & Label definitions
│   ├── gstin.py                  # ISO/IEC 7064 Mod 37,36 (Luhn-mod-36) checksum validator
│   ├── csvio.py                  # Streaming in-memory CSV/XLSX parser (Zero Disk Persistence)
│   ├── matcher.py                # Multi-tier matching engine (Exact, Partial, Mismatch, Missing)
│   ├── gstr3b.py                 # CBIC Circular 170 Table 4 return compiler (Decimal math)
│   ├── explain.py                # Explainable exception descriptions & recommended actions
│   └── synth.py                  # Synthetic stress-test invoice pair generator
│
├── guardrails/                   # Verification, Confidence & Governance Layer
│   ├── __init__.py
│   ├── confidence.py             # Multi-signal confidence calculator (OCR, RAG, Recon)
│   ├── rules.py                  # Hard validation policy rules (Overrides model confidence)
│   └── approval.py               # Human-in-the-loop review queue manager
│
├── db/                           # Persistence & Vector Infrastructure
│   ├── __init__.py
│   ├── session.py                # Async SQLAlchemy engine & connection pool
│   ├── models.py                 # ORM models (Legal documents, versions, embeddings, audit)
│   └── migrations/               # Alembic database migration scripts
│
├── evals/                        # Evaluation & Quality Assurance Framework
│   ├── __init__.py
│   ├── check.py                  # Golden evaluation runner & benchmark scorer
│   ├── golden.jsonl              # Curated statutory test cases & unanswerable traps
│   └── metrics.py                # Recall@K, MRR, Citation Precision, and Refusal scorers
│
└── ui/                           # User Experience & Interactive Dashboard
    ├── index.html                # Semantic HTML5 single-page application
    ├── app.css                   # Enterprise CSS variable system (Dark/Light themes)
    └── app.js                    # Vanilla JS client interfacing with SSE & REST APIs
```

---

## 2. Database Migrations & Schemas (PostgreSQL + pgvector)

### Migration 001: Statutory Legal Corpus & Embeddings
```sql
-- Enable pgvector extension
CREATE EXTENSION IF NOT EXISTS vector;

-- 1. Legal Documents Registry
CREATE TABLE legal_documents (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    title TEXT NOT NULL,
    document_type TEXT NOT NULL CHECK (document_type IN ('ACT', 'RULE', 'CIRCULAR', 'NOTIFICATION')),
    issuing_authority TEXT NOT NULL DEFAULT 'CBIC',
    source_url TEXT NOT NULL,
    publication_date DATE,
    retrieved_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    content_hash TEXT NOT NULL UNIQUE,
    verification_status TEXT NOT NULL CHECK (verification_status IN ('VERIFIED', 'PENDING', 'DEPRECATED'))
);

-- 2. Legal Document Versions (Temporal Applicability)
CREATE TABLE legal_versions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id UUID NOT NULL REFERENCES legal_documents(id) ON DELETE CASCADE,
    version_number INTEGER NOT NULL,
    effective_from DATE NOT NULL,
    effective_to DATE,
    amendment_reference TEXT,
    superseded_by UUID REFERENCES legal_versions(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (document_id, version_number)
);

-- 3. Hierarchical Legal Chunks (Parent-Child)
CREATE TABLE legal_chunks (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    version_id UUID NOT NULL REFERENCES legal_versions(id) ON DELETE CASCADE,
    parent_chunk_id UUID REFERENCES legal_chunks(id),
    legal_reference TEXT NOT NULL, -- e.g. 'Section 16(2)(aa)'
    content TEXT NOT NULL,
    tsv_content tsvector GENERATED ALWAYS AS (to_tsvector('english', content)) STORED,
    page_number INTEGER,
    chunk_index INTEGER NOT NULL,
    metadata JSONB NOT NULL DEFAULT '{}',
    content_hash TEXT NOT NULL
);

-- Full-Text Search Cover Density Index
CREATE INDEX idx_legal_chunks_fts ON legal_chunks USING GIN(tsv_content);
CREATE INDEX idx_legal_chunks_parent ON legal_chunks(parent_chunk_id);

-- 4. BGE Dense Embeddings
CREATE TABLE legal_embeddings (
    chunk_id UUID PRIMARY KEY REFERENCES legal_chunks(id) ON DELETE CASCADE,
    embedding vector(1024) NOT NULL,
    embedding_model TEXT NOT NULL DEFAULT 'BAAI/bge-large-en-v1.5',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- HNSW Vector Index for Cosine Distance
CREATE INDEX idx_legal_embeddings_hnsw ON legal_embeddings
USING hnsw (embedding vector_cosine_ops)
WITH (m = 16, ef_construction = 64);
```

### Migration 002: Audit Trail & Human Approval Queue
```sql
-- 5. Multi-Tenant Organizations
CREATE TABLE organizations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    legal_name TEXT NOT NULL,
    gstin VARCHAR(15),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    status TEXT NOT NULL DEFAULT 'ACTIVE'
);

-- 6. Tamper-Evident Audit Events (Zero PII)
CREATE TABLE audit_events (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id),
    request_id UUID NOT NULL,
    actor_id UUID,
    event_type TEXT NOT NULL, -- 'ASK_QUERY', 'RECON_RUN', 'HUMAN_APPROVAL', 'POLICY_BLOCK'
    resource_type TEXT NOT NULL,
    resource_id UUID,
    confidence_score NUMERIC(5,4),
    validation_status TEXT NOT NULL,
    metadata JSONB NOT NULL DEFAULT '{}',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_audit_org_req ON audit_events(organization_id, request_id);
```

---

## 3. Pydantic V2 API Contracts

### A. Statutory Legal Query Contract (`AskRequest` / `AskResponse`)
```python
from datetime import date
from pydantic import BaseModel, Field


class CitationModel(BaseModel):
    source_id: str
    document_title: str
    legal_reference: str  # e.g. "Section 16(2)"
    passage_text: str
    support_status: str  # "verified" | "unverified"


class SubqueryPlanModel(BaseModel):
    subquery: str
    coverage: bool
    relevant_reference: str | None = None


class AskRequest(BaseModel):
    question: str = Field(..., min_length=3, max_length=1000)
    as_of_date: date | None = None  # Statutory applicability date
    organization_id: str | None = None


class AskResponse(BaseModel):
    request_id: str
    answer: str
    model: str
    citations: list[CitationModel]
    citation_completeness: float = Field(ge=0.0, le=1.0)
    subqueries: list[SubqueryPlanModel] = Field(default_factory=list)
    abstention: bool = False
    confidence_score: float = Field(ge=0.0, le=1.0)
    confidence_tier: str  # "HIGH" (>=0.80) | "MARGINAL" (0.50-0.79) | "LOW" (<0.50)
    disclaimer: str = "Statutory information aid, not formal legal or tax counsel."
```

### B. Reconciliation Contract (`ReconcileResponse`)
```python
from decimal import Decimal
from pydantic import BaseModel, Field


class TaxBreakdownResponse(BaseModel):
    igst: str
    cgst: str
    sgst: str
    cess: str
    total: str


class Table4RowResponse(BaseModel):
    row_key: str
    description: str
    tax: TaxBreakdownResponse
    invoice_count: int
    invoice_refs: list[str]


class DraftGSTR3BResponse(BaseModel):
    a5_all_other_itc: Table4RowResponse
    b1_permanent_reversals: Table4RowResponse
    b2_temporary_reversals: Table4RowResponse
    c_net_itc: Table4RowResponse
    d1_reclaimed: Table4RowResponse
    d2_ineligible: Table4RowResponse
    disclaimer: str


class ReconcileResponse(BaseModel):
    request_id: str
    tolerance_rupees: str
    books_rows: int
    gstr2b_rows: int
    summary: dict[str, int]
    tax_by_label: dict[str, str]
    draft_3b: DraftGSTR3BResponse
    disclaimer: str
```

---

## 4. Multi-Signal Confidence & Policy Routing Logic

```python
"""Multi-signal confidence and policy routing rules."""

from dataclasses import dataclass
from decimal import Decimal
from enum import Enum


class RoutingDecision(str, Enum):
    AUTO_PROCESS = "AUTO_PROCESS"
    ROUTE_TO_REVIEW = "ROUTE_TO_REVIEW"
    REJECT_BLOCKED = "REJECT_BLOCKED"


@dataclass(frozen=True)
class ConfidenceSignals:
    ocr_confidence: float  # 0.0 to 1.0 (from document extractor)
    retrieval_relevance: float  # 0.0 to 1.0 (from reranker)
    citation_support: float  # 0.0 to 1.0 (from 3-layer gate)
    gstin_valid: bool  # Hard boolean (Luhn-mod-36)
    reflected_in_2b: bool  # Hard boolean (s.16(2)(aa))
    blocked_s17_5: bool  # Hard boolean (s.17(5))
    tax_variance: Decimal  # In rupees


def evaluate_routing_policy(signals: ConfidenceSignals) -> RoutingDecision:
    """Evaluate enterprise routing policy.

    HARD VALIDATION FAILURES STRICTLY OVERRIDE ANY HIGH MODEL SCORE.
    """
    # 1. Hard validation rules (Automatic Rejection / Block)
    if not signals.gstin_valid:
        return RoutingDecision.REJECT_BLOCKED  # Invalid GSTIN checksum

    if signals.blocked_s17_5:
        return RoutingDecision.REJECT_BLOCKED  # Statutory blocked credit under Section 17(5)

    if not signals.reflected_in_2b:
        # Cannot be claimed in current period under Section 16(2)(aa)
        return RoutingDecision.REJECT_BLOCKED

    # 2. Material Financial Variance Check
    if abs(signals.tax_variance) > Decimal("1.00"):
        return RoutingDecision.ROUTE_TO_REVIEW  # Tax variance exceeds rounding tolerance

    # 3. Model & AI Confidence Signals
    composite_score = (
        signals.ocr_confidence * 0.3
        + signals.retrieval_relevance * 0.3
        + signals.citation_support * 0.4
    )

    if composite_score >= 0.80:
        return RoutingDecision.AUTO_PROCESS
    elif composite_score >= 0.50:
        return RoutingDecision.ROUTE_TO_REVIEW
    else:
        return RoutingDecision.REJECT_BLOCKED
```

---

## 5. Acceptance Test Plan & Quality Assurance Gates

| Test Suite | Purpose | Target / Metric |
| :--- | :--- | :--- |
| **Unit Tests (`tests/test_*.py`)** | Verify isolated functions (Luhn-mod-36, Decimal math, CSV parsing) | 100% Pass across 295 tests |
| **Golden Statutory Benchmark (`evals/golden.jsonl`)** | Verify statutory legal retrieval, multi-hop decomposition, and trap refusal | Recall@5 $\ge 90\%$, Refusal = 100% |
| **Circular 170 Boundary Tests** | Verify Table 4(A)(5), 4(B)(1), 4(B)(2), 4(C), and 4(D) allocation | Zero penny discrepancies |
| **Zero-Persistence Privacy Checks** | Verify that no invoice files or vendor tax numbers touch disk or database tables | 0 persisted files in `/tmp` |
| **Static Code Quality** | Enforce type-safety and formatting | 0 Ruff errors, 100% strict MyPy clean |
