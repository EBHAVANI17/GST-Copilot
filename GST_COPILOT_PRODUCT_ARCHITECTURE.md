# GST COPILOT 2.0 — PRODUCT ARCHITECTURE SPECIFICATION
## Evolution into a Tax & Finance Operations Copilot

**Document Version:** 3.0.0
**Status:** ARCHITECTURAL SPECIFICATION & TARGET BLUEPRINT
**Target Milestone:** Milestone M5 / Enterprise Operations Suite

---

## 1. Architectural Philosophy & Core Axiom

```mermaid
flowchart TD
    subgraph NonDeterministic["AI & Document Intelligence Layer (Probabilistic)"]
        RawDocs["PDFs, Scans, Mobile Photos"] --> VisionOCR["Document Intelligence / OCR"]
        VisionOCR --> StructuredJson["Extracted Candidate Fields"]
        Query["Natural Language Tax Questions"] --> LegalRAG["Statutory RAG & Circular 170 Search"]
        LegalRAG --> Explanations["Human-Readable Plain-Language Explanations"]
    end

    subgraph Deterministic["Financial Truth & Reconciliation Layer (Strict Determinism)"]
        StructuredJson --> Normalization["Format Normalization & Checksum Validation"]
        Normalization --> RulesEngine["Deterministic Multi-Pass Invoice Matcher"]
        RulesEngine --> DecimalMath["Exact Python Decimal Arithmetic"]
        DecimalMath --> Table4Compiler["Form GSTR-3B Table 4 Statutory Compiler"]
        Explanations --> AuditTrail["Auditable Reconciliation Report & Excel Pack"]
        Table4Compiler --> AuditTrail
    end

    classDef ai fill:#1e1b4b,stroke:#818cf8,stroke-width:2px,color:#fff;
    classDef math fill:#064e3b,stroke:#34d399,stroke-width:2px,color:#fff;
    class RawDocs,VisionOCR,StructuredJson,Query,LegalRAG,Explanations ai;
    class Normalization,RulesEngine,DecimalMath,Table4Compiler,AuditTrail math;
```

> [!IMPORTANT]
> **The Golden Law of Financial AI Architecture:**
> 1. **AI is never the source of financial truth.** AI models (LLMs, vision extractors) are probabilistic and prone to hallucination, subtle digit transposition, and floating-point errors.
> 2. **Deterministic code executes all financial logic.** All invoice matching, monetary differences, tax calculations, and GSTR-3B compilation MUST execute using deterministic Python code with `Decimal` fixed-point arithmetic (`ROUND_HALF_UP`, 2 decimal places).
> 3. **AI handles perception and translation.** AI is utilized strictly where it excels: extracting raw text from unstandardized PDF layouts, OCR on scanned paper invoices, and synthesizing plain-language explanations of complex tax statutes with exact legal citations.

---

## 2. End-to-End Workflow Architecture

```mermaid
flowchart LR
    A["1. INGESTION<br>PDFs, Scans, Excel,<br>GSTR-2B JSON/Excel"] --> B["2. EXTRACTION<br>OCR Engine +<br>Structured JSON Parser"]
    B --> C["3. VALIDATION<br>Luhn-mod-36 Checksum,<br>Date & Tax Validation"]
    C --> D["4. MATCHING<br>Deterministic Multi-Pass<br>Exact + Fuzzy Heuristics"]
    D --> E["5. CLASSIFICATION<br>10 Statutory Labels +<br>Decimal Delta Calculation"]
    E --> F["6. HUMAN REVIEW<br>Pending Review Queue +<br>Approval State Machine"]
    F --> G["7. REPORTING<br>GSTR-3B Table 4 Draft +<br>Multi-Tab Excel Pack"]
```

### Workflow Steps
1. **Multi-Source Document Ingestion:** The AP clerk or finance manager uploads the month's documents in bulk:
   - Vendor Invoices (single or batch PDFs, scanned images, paper invoice photos).
   - Internal Purchase Register (Excel `.xlsx` / `.xls` or CSV from ERPs like SAP, Tally, Zoho, Oracle).
   - Official GSTR-2B statement (Excel or Portal JSON downloaded from the GSTN portal).
2. **Document Intelligence & Extraction:**
   - Digital PDFs are parsed via high-fidelity layout extractors.
   - Scanned paper receipts/photos pass through an OCR pipeline (Tesseract / Vision Model) with character confidence scoring.
   - Excel/JSON files are parsed into structured memory models with data type coercion.
3. **Validation & Normalization:**
   - All supplier and recipient GSTINs pass base-36 Luhn-variant checksum validation.
   - Invoice numbers are normalized into canonical alphanumeric strings (`invoice_key`).
   - Dates are standardized to ISO-8601 (`YYYY-MM-DD`).
   - Line-item tax rates and amounts are validated ($V_{\text{taxable}} \times R_{\text{gst}} = T_{\text{tax}}$).
4. **Deterministic Multi-Pass Matching:**
   - Evaluates invoices across 6 progressive passes (Deduplication, Exact, Normalized Format, CDN Linking, Typo/Tolerance, Residual).
5. **Mismatch Classification & Traceability:**
   - Assigns unambiguous statutory labels and computes exact `Decimal` differences for taxable values, IGST, CGST, SGST, and Cess.
   - Maps each exception to official statutory instructions (CBIC Circular 170).
6. **Human Review & Approval Workflow:**
   - High-confidence matches ($\ge 95\%$) auto-process.
   - Ambiguous or disputed items route to an interactive review queue with suggested actions (e.g. "Request Supplier Amendment", "Elect 4(B)(2) Reversal", "Hold for Delivery").
7. **Audit & Reporting Pack Generation:**
   - Generates the statutory **Form GSTR-3B Table 4 Draft**.
   - Emits a comprehensive multi-tab Excel reconciliation workbook and PDF Audit Certificate.

---

## 3. Data Models & Database Schema (PostgreSQL + pgvector)

To support persistent enterprise workflows while maintaining strict tenant isolation, the database schema is expanded with the following models:

```mermaid
erDiagram
    TENANTS ||--o{ ORGANIZATIONS : owns
    ORGANIZATIONS ||--o{ USERS : employs
    ORGANIZATIONS ||--o{ RECONCILIATION_RUNS : executes
    RECONCILIATION_RUNS ||--o{ INVOICES : contains
    RECONCILIATION_RUNS ||--o{ RECONCILIATION_RESULTS : produces
    RECONCILIATION_RESULTS ||--o{ REVIEW_ITEMS : generates
    REVIEW_ITEMS ||--o{ AUDIT_LOGS : records
```

### Schema Definitions (SQLAlchemy / Alembic)

```python
# Multi-Tenant Core Models
class Tenant(Base):
    __tablename__ = "tenants"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class Organization(Base):
    """A business entity registered for GST (holds a unique 15-character PAN-based GSTIN)."""

    __tablename__ = "organizations"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), index=True
    )
    legal_name: Mapped[str] = mapped_column(String(200), nullable=False)
    trade_name: Mapped[str | None] = mapped_column(String(200))
    gstin: Mapped[str] = mapped_column(String(15), nullable=False, index=True)
    state_code: Mapped[str] = mapped_column(String(2), nullable=False)


# Reconciliation Job & File Metadata
class ReconciliationRun(Base):
    """Represents one monthly or periodic reconciliation execution."""

    __tablename__ = "reconciliation_runs"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), index=True
    )
    org_id: Mapped[UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    period: Mapped[str] = mapped_column(String(7), nullable=False)  # "YYYY-MM"
    status: Mapped[str] = mapped_column(
        String(20), default="QUEUED"
    )  # QUEUED, PROCESSING, COMPLETED, FAILED
    tolerance_rupees: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("1.00"))
    created_by: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# Inward Invoices & Documents (Purchase Register, GSTR-2B, Invoices)
class InvoiceRecord(Base):
    __tablename__ = "invoices"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), index=True
    )
    run_id: Mapped[UUID] = mapped_column(
        ForeignKey("reconciliation_runs.id", ondelete="CASCADE"), index=True
    )
    source: Mapped[str] = mapped_column(String(10))  # "books" | "gstr2b" | "scanned_doc"
    doc_type: Mapped[str] = mapped_column(
        String(10), default="INV"
    )  # INV, CRN (Credit Note), DBN (Debit Note)
    supplier_gstin: Mapped[str] = mapped_column(String(15), index=True)
    supplier_name: Mapped[str | None] = mapped_column(String(200))
    invoice_no: Mapped[str] = mapped_column(String(100), index=True)
    normalized_key: Mapped[str] = mapped_column(String(100), index=True)
    invoice_date: Mapped[date] = mapped_column(Date, nullable=False)
    place_of_supply: Mapped[str] = mapped_column(String(2), nullable=False)
    taxable_value: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    igst: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"))
    cgst: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"))
    sgst: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"))
    cess: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"))
    total_tax: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    total_invoice_value: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    itc_available: Mapped[bool] = mapped_column(Boolean, default=True)
    raw_file_id: Mapped[UUID | None] = mapped_column(UUID)
    extraction_confidence: Mapped[float | None] = mapped_column(Float)


# Match Results & Human Review Queue
class ReconciliationResult(Base):
    __tablename__ = "reconciliation_results"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    run_id: Mapped[UUID] = mapped_column(
        ForeignKey("reconciliation_runs.id", ondelete="CASCADE"), index=True
    )
    books_invoice_id: Mapped[UUID | None] = mapped_column(ForeignKey("invoices.id"), nullable=True)
    gstr2b_invoice_id: Mapped[UUID | None] = mapped_column(ForeignKey("invoices.id"), nullable=True)
    label: Mapped[str] = mapped_column(
        String(30), nullable=False
    )  # matched, amount_diff, missing_in_2b, etc.
    confidence_score: Mapped[float] = mapped_column(Float, default=1.0)
    diff_taxable: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"))
    diff_tax: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"))
    diff_details: Mapped[dict] = mapped_column(JSONB, default=dict)
    review_status: Mapped[str] = mapped_column(
        String(20), default="AUTO_MATCHED"
    )  # PENDING_REVIEW, RESOLVED, OVERRIDDEN


class ReviewActionAudit(Base):
    """Immutable audit trail of every human review action and tax election."""

    __tablename__ = "review_action_audits"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    result_id: Mapped[UUID] = mapped_column(
        ForeignKey("reconciliation_results.id", ondelete="CASCADE"), index=True
    )
    action_taken: Mapped[str] = mapped_column(
        String(30)
    )  # APPROVE_CLAIM, REVERSE_4B2, HOLD_DELIVERY, DISPUTE_VENDOR
    comment: Mapped[str | None] = mapped_column(Text)
    acted_by: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    acted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
```

---

## 4. API Endpoints Specification (v2 REST API)

### 1. Document Extraction & Batch Ingestion
- `POST /api/v2/documents/extract`
  - **Payload:** `multipart/form-data` with `files: list[UploadFile]` (PDFs, TIFFs, JPGs) or `zip_archive`.
  - **Behavior:** Enqueues extraction jobs in Redis; returns job UUID for progress streaming.
  - **Response:** `{"job_id": "...", "files_queued": 142, "status": "EXTRACTING"}`

### 2. Reconciliation Job Execution
- `POST /api/v2/reconcile/jobs`
  - **Payload:** `multipart/form-data`:
    - `books_file`: Excel (`.xlsx`), CSV, or JSON.
    - `gstr2b_file`: Portal JSON or Excel export.
    - `tolerance`: `Decimal = Decimal("1.00")`
    - `period`: `"2026-10"`
  - **Behavior:** Validates headers, enqueues ARQ background worker, emits task ID.
  - **Response:** `HTTP 202 Accepted` $\rightarrow$ `{"job_id": "...", "status": "QUEUED"}`

### 3. Job Status & Progress Streaming
- `GET /api/v2/reconcile/jobs/{job_id}/progress`
  - **Protocol:** Server-Sent Events (SSE) or WebSocket.
  - **Events:** `parsing` (30%), `matching` (65%), `compiling_table4` (90%), `done` (100%).

### 4. Reconciliation Results & Review Queue
- `GET /api/v2/reconcile/jobs/{job_id}/results`
  - **Query Params:** `label`, `review_status`, `page`, `page_size`, `min_diff`.
  - **Response:** Paginated list of invoice pairs with exact numeric differences, confidence score, and statutory explanations.

- `POST /api/v2/reconcile/review/{result_id}/action`
  - **Payload:**
    ```json
    {
      "action": "REVERSE_4B2",
      "reason": "Goods in transit under Section 16(2)(b)",
      "comment": "LR attached; truck delivery expected next week"
    }
    ```
  - **Behavior:** Records audit log, updates Table 4 compilation, adjusts net claimable ITC.

### 5. Statutory Table 4 Compilation
- `GET /api/v2/reconcile/jobs/{job_id}/table4`
  - **Response:** Full Form GSTR-3B Table 4 Draft per CBIC Circular 170, with breakdown of eligible, permanent reversals, temporary reversals, reclaims, and remaining review items.

### 6. Export Reporting Pack
- `GET /api/v2/reconcile/jobs/{job_id}/export?format=xlsx`
  - **Response:** Multi-tab Excel workbook with executive KPI cards, itemized match schedules, pending review items, and GSTR-3B filing summary.

---

## 5. Background Worker Architecture (ARQ + Redis)

```mermaid
sequenceDiagram
    autonumber
    actor User as AP Accountant / User
    participant API as FastAPI Gateway
    participant Redis as Redis Job Queue
    participant Worker as ARQ Background Worker
    participant DB as PostgreSQL + pgvector
    participant Storage as In-Memory tmpfs

    User->>API: POST /api/v2/reconcile/jobs (Files)
    API->>Storage: Buffer upload to tmpfs
    API->>Redis: Enqueue Job (job_id, file_paths)
    API-->>User: 202 Accepted (job_id)

    Worker->>Redis: Dequeue Job
    Worker->>Storage: Read & parse Excel / JSON / PDFs
    Worker->>DB: Ingest normalized invoices
    Worker->>Worker: Execute 6-Pass Matching Algorithm
    Worker->>Worker: Compile GSTR-3B Table 4
    Worker->>DB: Persist Match Results & Review Queue
    Worker->>Storage: Clean up temp files
    Worker->>Redis: Publish Job Completed Event

    User->>API: GET /api/v2/reconcile/jobs/{job_id}/results
    API->>DB: Query paginated results
    API-->>User: Return Reconciliation Summary
```

---

## 6. Multi-Pass Matching Algorithm Specification

The matching algorithm builds upon the proven 5-pass matcher, expanding it into an enterprise 6-pass engine:

```
Pass 1: Deduplication
  - Books deduplication: Identify duplicate entries in internal books.
  - 2B deduplication: Identify duplicate supplier filings.

Pass 2: Exact Key Match (Confidence: 1.0)
  - Key: (supplier_gstin, invoice_no, invoice_date, total_tax)
  - Criteria: Exact string equality and tax delta <= tolerance.

Pass 3: Normalized Key Match (Confidence: 0.98)
  - Key: (supplier_gstin, invoice_key(invoice_no))
  - Criteria: Strips special characters, separators ('/', '-', ' '), leading zeros.

Pass 4: Credit / Debit Note Linking (Confidence: 0.95)
  - Links original invoice number referenced in Credit/Debit Note headers.
  - Verifies that Credit Note tax does not exceed original invoice total tax.

Pass 5: Typo & Tolerance Fuzzy Match (Confidence: 0.85 - 0.90)
  - Supplier GSTIN 1-character typo (Levenshtein distance == 1, valid checksum on 2B side).
  - Invoice date variance within +/- 7 calendar days.
  - Taxable value exact match, tax difference <= tolerance.

Pass 6: Residual Classification
  - Label remaining items as missing_in_2b, missing_in_books, tax_type mismatch, or itc_unavailable.
```

---

## 7. Confidence & Human-in-the-Loop Review Engine

Every matched pair and classified exception is assigned a deterministic **Confidence Score**:

$$\text{Score} = w_{\text{gstin}} \cdot S_{\text{gstin}} + w_{\text{inv\_no}} \cdot S_{\text{inv\_no}} + w_{\text{date}} \cdot S_{\text{date}} + w_{\text{amount}} \cdot S_{\text{amount}}$$

Where weights: $w_{\text{gstin}} = 0.35$, $w_{\text{inv\_no}} = 0.35$, $w_{\text{amount}} = 0.20$, $w_{\text{date}} = 0.10$.

| Confidence Tier | Score Range | System Action | UI Workflow |
| :--- | :---: | :--- | :--- |
| **High Confidence** | $\ge 0.95$ | **Auto-Approved** | Included in Table 4(A)(5) directly; green status indicator. |
| **Medium Confidence** | $0.70 - 0.94$ | **Requires Review** | Placed in `Pending Review`; suggested action shown; yellow indicator. |
| **Low / Exception** | $< 0.70$ | **Action Required** | Blocked from return claim; supplier contact action item; red indicator. |

---

## 8. Multi-Tab Excel Reconciliation Pack Specification

The export engine (`openpyxl` / `xlsxwriter`) produces a professional, formatted Excel workbook with 5 dedicated sheets:

1. **Sheet 1 — Executive Summary & KPIs:**
   - Total Books ITC vs Total GSTR-2B ITC.
   - Net Claimable ITC for Form GSTR-3B Table 4(C).
   - Reversal Summary (Permanent Section 17(5) vs Temporary Rule 37 / In-Transit).
   - Risk Exposure: Amount at risk due to non-filing suppliers.
2. **Sheet 2 — Form GSTR-3B Table 4 Draft:**
   - Formal statutory layout reproducing Table 4(A)(5), 4(B)(1), 4(B)(2), 4(C), 4(D)(1), 4(D)(2).
   - Traceable link to invoice count and references.
3. **Sheet 3 — Matched Invoices:**
   - Itemized list of all 100% matched invoice pairs.
4. **Sheet 4 — Exceptions & Action Items:**
   - Invoices missing in GSTR-2B (vendor follow-up list).
   - Tax-head mismatches, amount differences, and Section 17(5) blocked items.
5. **Sheet 5 — Review Audit Trail:**
   - Log of all reviewer approvals, statutory election reasons, and timestamps.
