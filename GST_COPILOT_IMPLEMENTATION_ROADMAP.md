# GST COPILOT 2.0 — PHASED IMPLEMENTATION ROADMAP
## From Statutory RAG to Enterprise Tax & Finance Operations Copilot

**Document Version:** 1.0.0
**Target Horizon:** Milestones P0 through P4
**Date:** 2026-11-02
**Status:** IMPLEMENTATION BLUEPRINT (UNCOMMITTED)

---

## 1. Roadmap Architecture Overview

```mermaid
flowchart TD
    P0["PHASE 0: BASELINE STABILIZATION<br>& INTEGRATION VALIDATION<br>(Immediate Gate)"] --> P1["PHASE 1: BULK FINANCIAL<br>DOCUMENT INTELLIGENCE<br>(OCR, Excel, Parsers)"]
    P1 --> P2["PHASE 2: ENTERPRISE RECONCILIATION<br>& BACKGROUND WORKER<br>(ARQ, 6-Pass Matcher, CDN Linking)"]
    P2 --> P3["PHASE 3: HUMAN REVIEW &<br>EVIDENCE REPORTING<br>(Approval State Machine, Excel Pack)"]
    P3 --> P4["PHASE 4: TAX & FINANCE EXPANSION<br>(TDS Sec 194Q, Form 26AS/AIS,<br>Vendor Notices)"]

    classDef p0 fill:#991b1b,stroke:#f87171,stroke-width:2px,color:#fff;
    classDef p1 fill:#854d0e,stroke:#facc15,stroke-width:2px,color:#fff;
    classDef p2 fill:#1e3a8a,stroke:#60a5fa,stroke-width:2px,color:#fff;
    classDef p3 fill:#065f46,stroke:#34d399,stroke-width:2px,color:#fff;
    classDef p4 fill:#4c1d95,stroke:#c084fc,stroke-width:2px,color:#fff;

    class P0 p0;
    class P1 p1;
    class P2 p2;
    class P3 p3;
    class P4 p4;
```

---

## 2. Phase-by-Phase Implementation Specifications

### PHASE 0: Baseline Stabilization & Integration Validation (Immediate Release Gate)
**Goal:** Verify existing uncommitted codebase against real database infrastructure, resolve infrastructure blockers, and stage the verified baseline.

- **Key Deliverables:**
  1. Launch Docker Desktop and execute `docker compose up -d db`.
  2. Run the 8 real PostgreSQL + `pgvector` integration tests in `tests/test_integration_rag.py`.
  3. Configure Docker `--tmpfs /tmp` mount in `docker-compose.yml` to guarantee zero disk persistence for uploads $> 1\,\text{MB}$.
  4. Perform pre-commit review and stage the 7 modified and 8 untracked files into a clean pre-release Git commit.
- **Dependencies:** Administrative access to launch Docker Desktop daemon on Windows host.
- **Risks:** Docker networking or port conflicts on host port 5432.
- **Acceptance Criteria:**
  - `pytest -m integration` passes 8/8 tests against a real PostgreSQL container.
  - Full non-integration test suite passes 337/337 tests with 0 warnings.
  - Working tree cleanly committed with atomic commit message.

---

### PHASE 1: Bulk Financial Document Intelligence (Document Ingestion Engine)
**Goal:** Eliminate regex extraction fallbacks and enable bulk ingestion of real-world enterprise formats (scanned paper receipts, digital PDFs, Excel spreadsheets, and GST Portal JSON).

- **Key Deliverables:**
  1. **OCR & Layout Pipeline:** Integrate an OCR and visual layout parser (e.g. `pdfplumber` + local Tesseract OCR or Vision-based document extractor) to extract scanned paper invoices and photos.
  2. **Elimination of Fallback Values:** Completely remove hardcoded dummy data from `src/gst_copilot/invoice/extract.py`. If a field is unreadable, emit a structured extraction error with low confidence score ($< 0.50$) rather than inventing data.
  3. **Multi-Format Ingestion Parsers:**
     - Excel purchase register parser (`openpyxl` / `calamine`) supporting `.xlsx` and `.xls`.
     - Official GST Portal GSTR-2B JSON parser supporting standard government schemas.
  4. **ZIP Archive Handler:** Ingestion endpoint accepting `.zip` archives containing hundreds of individual invoice PDFs/images.
- **Dependencies:** System OCR libraries (Tesseract / Poppler), `openpyxl`.
- **Risks:** Varied vendor invoice templates and low-resolution mobile photo scans causing OCR misreads.
- **Acceptance Criteria:**
  - Automated tests extracting 20 distinct real-world invoice formats (PDF, scanned JPEG, Excel, JSON) with $> 95\%$ field accuracy.
  - Zero hardcoded fallback dummy strings in source code.

---

### PHASE 2: Enterprise Purchase Register vs GSTR-2B Reconciliation Engine
**Goal:** Upgrade the in-memory reconciliation matcher to an asynchronous, high-throughput, multi-pass engine capable of processing 100,000+ invoices.

- **Key Deliverables:**
  1. **ARQ Redis Background Queue:** Move reconciliation execution out of the FastAPI HTTP thread into background workers (`src/gst_copilot/worker.py`), returning immediate job IDs.
  2. **6-Pass Matching Algorithm:**
     - Pass 1: Cross-source Deduplication.
     - Pass 2: Exact Key Match (`supplier_gstin`, `invoice_no`, `date`, `tax`).
     - Pass 3: Normalized Key Match (`invoice_key`).
     - Pass 4: Credit / Debit Note (CDN) linking to original tax invoices.
     - Pass 5: Typo tolerance (1-character GSTIN typo, Date $\pm 7$ days).
     - Pass 6: Residual classification (`missing_in_2b`, `missing_in_books`, `tax_type`).
  3. **Confidence Scoring Engine:** Assign deterministic confidence scores ($0.0 - 1.0$) based on weighted attribute similarity.
  4. **Real-time SSE Progress Streaming:** Endpoint `/api/v2/reconcile/jobs/{id}/progress` streaming live percentage completion to frontend.
- **Dependencies:** Redis container in `docker-compose.yml`, ARQ worker pool.
- **Risks:** Memory pressure when processing 100k-row Excel files in worker memory.
- **Acceptance Criteria:**
  - Reconciliation of a 50,000-invoice dataset completes in $< 30$ seconds via background worker.
  - Credit/Debit notes correctly linked to parent invoices with tax capping checks.

---

### PHASE 3: Human Review, Approval Workflow & Evidence-Backed Reporting
**Goal:** Provide an end-to-end interactive review interface for accounts payable teams, enabling auditable review actions, statutory return compilation, and multi-tab Excel reporting.

- **Key Deliverables:**
  1. **Interactive Review Queue UI:** Filterable review dashboard in `/ui` displaying items by status (`Auto-Matched`, `Pending Review`, `Action Required`).
  2. **Approval State Machine:**
     - Actions: `APPROVE_CLAIM`, `REVERSE_4B2` (Temporary), `HOLD_DELIVERY`, `DISPUTE_VENDOR`, `CONFIRM_SECTION_17_5`.
     - Records immutable audit trail (`user_id`, `timestamp`, `action`, `rationale`).
  3. **Multi-Tab Excel Reconciliation Pack:**
     - Generated via `openpyxl`:
       - Tab 1: Executive KPI Dashboard (Total ITC, Claimable, Reversals, Risk Exposure).
       - Tab 2: Form GSTR-3B Table 4 Statutory Return Draft.
       - Tab 3: Matched Invoices Schedule.
       - Tab 4: Exceptions & Vendor Action List (missing in 2B, wrong tax head).
       - Tab 5: Audit Trail & Review Sign-offs.
  4. **GSTR-3B Table 4 Finalization Lock:** Ability to lock and export a tax period's reconciliation, preventing retroactive edits.
- **Dependencies:** Phase 2 data models and job execution.
- **Risks:** Reviewer fatigue if confidence thresholds produce excessive false positives.
- **Acceptance Criteria:**
  - Generated Excel workbook opens without errors in Microsoft Excel and LibreOffice Calc.
  - Review actions immediately update the compiled Table 4 return numbers with complete audit trail.

---

### PHASE 4: Tax & Finance Operations Expansion (TDS & Income Tax)
**Goal:** Expand beyond GST into holistic enterprise direct and indirect tax operations.

- **Key Deliverables:**
  1. **TDS vs GST Cross-Reconciliation (Section 194Q & 206C(1H)):**
     - Cross-check purchase register against TDS Form 26Q to ensure TDS on purchase of goods (Section 194Q) was deducted on purchases exceeding ₹50 lakhs.
  2. **Income Tax AIS / Form 26AS Matching:**
     - Reconcile annual turnover and tax credits reported in GST returns (GSTR-1 / GSTR-3B) against the Income Tax Annual Information Statement (AIS).
  3. **Automated Vendor Communication Module:**
     - Generate structured email / WhatsApp notices to non-compliant vendors:
       *"Invoice INV-102 of ₹45,000 is missing in GSTR-2B for period Oct 2026. Payment of ₹8,100 GST is on hold until filed."*
- **Dependencies:** Phase 3 stable deployment.
- **Risks:** Complex direct tax threshold rules and cross-statutory rate variations.
- **Acceptance Criteria:**
  - Correct detection of Section 194Q TDS applicability on cumulative vendor turnover $> ₹50\,\text{lakhs}$.

---

## 3. Risk Matrix & Mitigations

| Risk | Impact | Likelihood | Mitigation Strategy |
| :--- | :---: | :---: | :--- |
| **Statutory Misinterpretation** | High | Medium | All Table 4 compilation rules adhere strictly to CBIC Circular 170. Table 5.1 interest is excluded from engine scope and flagged for qualified CA review. |
| **OCR Hallucination / Misreading** | High | High | OCR output is treated as candidate data only. Critical numbers must pass format and checksum gates; low-confidence characters trigger human review. |
| **Memory Exhaustion on Large Datasets** | Medium | Medium | Files are parsed using streaming chunk readers (`openpyxl.read_only=True`, `ijson` for JSON). Background worker enforces 512MB RAM worker limit. |
| **Data Leakage Across Tenants** | Critical | Low | PostgreSQL Row-Level Security (RLS) policies enforced at the database driver level using `tenant_id` session variables. |

---

## 4. Final Strategic Decision

```
====================================================================================================
FINAL DECISION: HOLD BASELINE -> EXECUTE PHASE 0 -> BUILD PHASE 1 & 2
====================================================================================================
```

1. **What is Verified:**
   - Existing statutory RAG engine with 3-layer citation verification.
   - Deterministic 5-pass reconciliation logic and Table 4 compilation per Circular 170.
   - 337 passing unit/statutory tests with 0 warnings, clean MyPy, and clean Ruff linting.
2. **What Remains Blocked:**
   - PostgreSQL integration tests (blocked by stopped Docker service on host).
   - Enterprise zero-disk infrastructure guarantees (requires tmpfs RAM mount).
   - Broad financial document intelligence (scanned PDFs, Excel spreadsheets, multi-file uploads).
3. **What Should Be Implemented First:**
   - **Step 1:** Complete Phase 0 (Start Docker, verify integration tests, stage and commit the verified baseline).
   - **Step 2:** Implement Phase 1 (OCR and multi-format document extraction) to allow finance employees to upload real purchase registers and invoices without manual CSV conversion.
   - **Step 3:** Implement Phase 2 (ARQ background worker & 6-pass matcher with Credit/Debit note linking).
