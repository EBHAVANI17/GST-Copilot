# GST Copilot 2.0 — Phase 1A: Document Intelligence Architecture & Design Specification (Hardened Baseline)

> **Foundational Architectural Principles:**  
> 1. **An AI-extracted value is a candidate, a validated value is a verified record, and an approved value is an auditable financial decision.** These states are strictly segregated across domain models, database tables, API states, and user interactions.  
> 2. **A technically valid invoice is not automatically an Input Tax Credit (ITC) eligible invoice.** Document verification, statutory GST classification, ITC eligibility determination, and canonical financial approval remain distinct, auditable decisions.

---

## 1. Executive Scope & Strict Phase Boundaries

To prevent implementation scope creep and eliminate roadmap ambiguity, the boundary between Phase 1A and Phase 1B is strictly enforced:

```mermaid
flowchart LR
    subgraph P1A ["Phase 1A: GST Document Intelligence (Current Focus)"]
        direction TB
        A1["Multi-Format Document Ingestion (PDF, Scanned, XLSX, CSV)"]
        A2["Multi-Record Decomposition (Invoices, Credit/Debit Notes, Registers, 2B)"]
        A3["Candidate Extraction with Token & Bounding-Box Provenance"]
        A4["Statutory Validation Engine (5-Dimension Tax Model + POS Engine)"]
        A5["Document Review Workspace & Four-Eyes Sign-Off Workflow"]
        A6["Terminal Output: Verified & Approved Document Records (Status: APPROVED)"]
    end

    subgraph P1B ["Phase 1B: Canonical Ledger & Reconciliation (Subsequent Phase)"]
        direction TB
        B1["Canonical Promotion Gatekeeper (APPROVED Record -> Canonical Ledger)"]
        B2["Immutable Versioned Canonical Ledger & Trigger-Locked Immutability"]
        B3["Multi-Period Fuzzy & Exact Invoice Matching Engine"]
        B4["Section 34 Credit / Debit Note Linking Engine"]
        B5["Cross-Period Multi-Tenant Duplicate Detection"]
        B6["Reconciliation Engine Adapter & GSTR-3B Table 4 Compiler"]
    end

    subgraph Future ["Future Expansion (Post-Phase 1)"]
        direction TB
        C1["Customs Bills of Entry (Imports under Table 4(A)(1))"]
        C2["GST Payment Challans (PMT-06 / CPIN / CIN Tracking)"]
        C3["Departmental Notices & Orders (DRC-01, ASMT-10)"]
        C4["TDS Certificates & Registers (Form 16A, Section 51)"]
        C5["Direct Tax (Income Tax Returns, Form 26AS, AIS/TIS)"]
    end

    P1A -->|Terminal Hand-off: APPROVED Record Snapshot| P1B --> Future
```

- **Phase 1A Terminal Boundary:** Covers document ingestion, multi-record splitting, line-item parsing, candidate extraction, 5-dimension statutory tax validation, Place of Supply rule checks, the Document Review Workspace, and Four-Eyes sign-off. Its terminal output is a verified, `APPROVED` record snapshot with database-frozen financial values. **Phase 1A does not write to the canonical financial ledger or execute the reconciliation engine.**
- **Phase 1B Scope:** Covers the atomic promotion transaction from `document_records` to `canonical_invoices`, the append-only versioned ledger, Section 34 credit/debit note linking, cross-period duplicate detection, and the adapter connecting canonical records to the existing deterministic reconciliation engine.
- **Future Scope:** Customs Bills of Entry (BoE), GST Challans, Notices (DRC-01), TDS (Form 16A), and Income Tax.

---

## 2. Statutory GST Classification & Decision Engines

### 2.1 Decoupled 5-Dimensional Tax-Treatment Domain Model

Rather than collapsing distinct legal concepts into a single overloaded enum, the statutory classification engine models tax treatment across **five orthogonal, evidence-backed dimensions**:

```python
class Taxability(str, Enum):
    """Taxability of the underlying supply under GST law."""
    TAXABLE = "TAXABLE"                    # Standard rated supply
    ZERO_RATED = "ZERO_RATED"              # Section 16 IGST Act (Exports / SEZ)
    EXEMPT = "EXEMPT"                      # Section 11 CGST / Section 6 IGST notification
    NIL_RATED = "NIL_RATED"                # Tariff schedule specifies 0% rate
    NON_GST = "NON_GST"                    # Schedule III / Section 9(2) (Alcohol, 5 petroleum items)
    UNRESOLVED = "UNRESOLVED"              # Missing document evidence; requires reviewer determination

class LiabilityMechanism(str, Enum):
    """Who is statutorily liable to remit tax to the Government."""
    FORWARD_CHARGE = "FORWARD_CHARGE"      # Supplier collects and pays (Section 9(1) CGST)
    REVERSE_CHARGE = "REVERSE_CHARGE"      # Recipient liable to pay (Section 9(3)/9(4) CGST, 5(3)/5(4) IGST)
    UNRESOLVED = "UNRESOLVED"

class SupplierStatus(str, Enum):
    """Registration and tax collection status of the supplier."""
    REGULAR_REGISTERED = "REGULAR_REGISTERED" # Normal registered taxable person
    COMPOSITION_SCHEME = "COMPOSITION_SCHEME" # Section 10 CGST Act (cannot collect tax; Bill of Supply)
    UNREGISTERED = "UNREGISTERED"             # Unregistered supplier
    OVERSEAS = "OVERSEAS"                     # Non-resident / foreign supplier
    UNRESOLVED = "UNRESOLVED"

class SupplyContext(str, Enum):
    """Geographic and jurisdictional transaction context."""
    DOMESTIC = "DOMESTIC"                  # Standard inter-state or intra-state
    EXPORT = "EXPORT"                      # Outward supply outside India (Sec 2(6) IGST)
    SUPPLY_TO_SEZ = "SUPPLY_TO_SEZ"        # Supply to SEZ Unit/Developer (requires proof of authorized operations)
    SUPPLY_FROM_SEZ = "SUPPLY_FROM_SEZ"    # DTA procurement from SEZ (treated as import of goods/services)
    UNRESOLVED = "UNRESOLVED"

class TaxPaymentRoute(str, Enum):
    """Tax payment method for zero-rated supplies."""
    WITH_PAYMENT_OF_TAX = "WITH_PAYMENT_OF_TAX"       # IGST paid; refund claimed later
    WITHOUT_PAYMENT_UNDER_LUT = "WITHOUT_PAYMENT_LUT" # LUT / Bond under Section 16(3) IGST
    NOT_APPLICABLE = "NOT_APPLICABLE"                 # Domestic or non-zero-rated supplies
    UNRESOLVED = "UNRESOLVED"
```

#### Mandatory Classification Validation Rules
1. **SEZ Classification Requirement:** A supply is classified as `SUPPLY_TO_SEZ` with `ZERO_RATED` taxability **only** when affirmative document evidence is present establishing that the supply is made to an SEZ unit or developer **for authorized operations** (endorsed by the SEZ Development Commissioner or per the third proviso to Rule 46). Without evidence of authorized operations, the supply cannot be treated as zero-rated.
2. **Reverse Charge Mechanism (RCM) Inward Separation:**
   - Inward RCM supplies show ₹0.00 tax collected by the supplier on the face of the invoice.
   - The recipient's tax liability must be reported in **GSTR-3B Table 3.1(d)** for mandatory payment in cash via the electronic cash ledger.
   - Input Tax Credit may be claimed in **GSTR-3B Table 4(A)(3)** *only upon payment of tax in cash* and subject to Section 16/17(5) eligibility.
   - Do not assume all unregistered purchases attract RCM; Section 9(4) applies only to specified classes of registered persons and notified goods/services.
   - Import of services (Section 7(4) IGST) is a distinct RCM path not auto-populated in GSTR-2B; it requires evidence of foreign remittance, service agreement, and self-invoicing under Section 31(3)(f).
3. **No Database Defaults for Legal Classifications:** In the database schema, all five legal classification columns are defined without default values (`DEFAULT NULL`). An unclassified invoice remains `UNRESOLVED` and cannot transition to `APPROVED` until determined by human review.

---

### 2.2 Component-Wise Tax Head Tracking & Explicit `EXTRACTED_ZERO`

The tax-head tracking model explicitly distinguishes between an invoice that prints ₹0.00 versus one where tax amounts are absent or unreadable:

```python
class TaxComponentStatus(str, Enum):
    EXTRACTED_NON_ZERO = "EXTRACTED_NON_ZERO"          # Explicit positive number parsed from document
    EXTRACTED_ZERO = "EXTRACTED_ZERO"                  # Explicitly printed as ₹0.00, 0%, or "NIL"
    LEGALLY_ZERO = "LEGALLY_ZERO"                      # Proven zero by validated tax structure (e.g. IGST on intra-state)
    ROUNDED_TO_ZERO = "ROUNDED_TO_ZERO"                # Applicable tax calculation rounds to < ₹0.005
    MISSING_OR_UNREADABLE = "MISSING_OR_UNREADABLE"    # Tax expected or unparseable; not found in text
    NOT_APPLICABLE = "NOT_APPLICABLE"                  # Statutorily excluded (e.g. UTGST in a State)
    UNRESOLVED = "UNRESOLVED"                          # Inconsistent or contradictory data

class TaxComponentDetail(BaseModel):
    component_type: Literal["CGST", "SGST", "UTGST", "IGST", "CESS"]
    printed_amount_raw: str | None = None              # Literal text read from document (e.g. "0.00", "NIL", "1,800.50")
    normalized_amount: Decimal | None = None           # Quantized Decimal representation
    confirmed_amount: Decimal | None = None            # Human-reviewed / validated figure
    status: TaxComponentStatus
    rate_percent: Decimal | None = None
    evidence_reference: str | None = None              # OCR bounding box or Excel cell coordinate
    is_inferred: bool = False
    inference_provenance: str | None = None
```

#### Invariant Protections
1. **No Silent Zero Defaults:** If `status == MISSING_OR_UNREADABLE`, the amount is strictly `None`. Database defaults (`DEFAULT 0.00`) are removed.
2. **Rate-Based Estimation Separation:** When an invoice contains a tax rate (e.g. 18%) but tax head amounts are unreadable, the calculated figure is stored separately in `computed_tax_estimate` with formula metadata. It **never** populates `normalized_amount` or `confirmed_amount`. The record is flagged as `NEEDS_REVIEW` with issue code `TAX_HEAD_MISSING`.

---

### 2.3 GST State Codes, Union Territories, and Other Territory (Code 97)

The system enforces official statutory distinction across administrative jurisdictions:

1. **States (28 States):** Levying `CGST + SGST` for intra-state supplies.
2. **Union Territories WITH Legislatures (3 UTs):**
   - Delhi (`07`), Puducherry (`34`), Jammu and Kashmir (`01`).
   - Governed by their own respective SGST enactments (Delhi GST Act, Puducherry GST Act, J&K GST Act). Intra-state supplies are subject to **`CGST + SGST`**.
3. **Union Territories WITHOUT Legislatures (5 UTs):**
   - Chandigarh (`04`), Dadra and Nagar Haveli and Daman and Diu (`26`), Lakshadweep (`31`), Andaman and Nicobar Islands (`35`), Ladakh (`38`).
   - Governed by the **Union Territory Goods and Services Tax Act, 2017 (UTGST Act)**. Intra-state supplies are subject to **`CGST + UTGST`** under Section 7 of the UTGST Act.
4. **Other Territory (State Code `97`):**
   - Operational GSTN code `97` designates **Other Territory**.
   - **Statutory Clarification:** Section 2(8) of the UTGST Act defines "other territory" as territory to which the Act applies other than the States and Union Territories (including the continental shelf and exclusive economic zone beyond 12 nautical miles). Section 7(5)(a) of the IGST Act treats supplies where the supplier is in India and the Place of Supply is in "other territory" as inter-State supplies subject to IGST.
   - Code `97` is not an ordinary State or constitutional UT; the engine does not infer tax treatment for code `97` using the 5-UT rules.

---

### 2.4 Place of Supply (POS) Engine Scope & Limitation Matrix

The system extracts POS candidates and tests them against deterministic statutory rules. **It does not claim universal automated POS determination.** Where statutory conditions cannot be proven from document facts, the candidate is marked `POS_UNDETERMINED` and routed to human review.

#### Rule Coverage & Limitation Matrix

| Supply Type | Statutory Provision | Required Document Facts | Engine Capability in Phase 1A | Human Review Trigger |
| :--- | :--- | :--- | :--- | :--- |
| **Inter-State Explicit Disclosure** | **Rule 46(n) CGST Rules, 2017** | Text matching `"Place of Supply: XX"` | Extracted as explicit invoice claim. *(Rule 46(n) is an invoice disclosure; it does not legally prove POS correctness).* | Verified format only. Inconsistency with tax head triggers review. |
| **Goods with Movement** | **Section 10(1)(a) IGST Act** | Proof of destination where movement terminates | Inferred candidate = Delivery / Consignee Address state code. **Buyer GSTIN state alone is insufficient.** | Always triggers `PENDING_CONFIRMATION` (`WARNING: POS_INFERRED_FROM_DELIVERY`). |
| **Bill-to / Ship-to** | **Section 10(1)(b) IGST Act** | Evidence that goods are delivered to recipient on direction of a third party | Inferred candidate = Principal place of business of the third party (Bill-to GSTIN State). | Always triggers `PENDING_CONFIRMATION` (`CRITICAL: BILL_TO_SHIP_TO_DETECTED`). |
| **Goods without Movement** | **Section 10(1)(c) IGST Act** | Proof that goods do not move (e.g. sold in warehouse) | Candidate = Location of goods at delivery. Buyer/Supplier GSTIN is irrelevant. | Always triggers `PENDING_CONFIRMATION` (`WARNING: NO_MOVEMENT_LOCATION_REQUIRED`). |
| **Assembly / Installation** | **Section 10(1)(d) IGST Act** | Installation site address | Candidate = Site location. | Always triggers `PENDING_CONFIRMATION` (`WARNING: INSTALLATION_SITE_REQUIRED`). |
| **Goods on Conveyance** | **Section 10(1)(e) IGST Act** | Point of boarding on vessel/train/aircraft | Unsupported in Phase 1A automated engine. | Always triggers `POS_UNDETERMINED`. |
| **Immovable Property Services** | **Section 12(3) IGST Act** | Property address / hotel location | Candidate = Location of property. Recipient GSTIN cannot be used. | Always triggers `PENDING_CONFIRMATION` (`WARNING: IMMOVABLE_PROPERTY_POS_REQUIRED`). |
| **General B2B Services** | **Section 12(2)(a) IGST Act** | Service description + Registered recipient | Candidate = Recipient GSTIN state code. | Triggers `PENDING_CONFIRMATION` unless B2B service contract is confirmed. |
| **Specific Services (Events, Transport, Telecom, Banking)** | **Section 12(4) to 12(14) IGST Act** | Event location, passenger route, fixed line location | Unsupported in Phase 1A automated heuristics. | Always triggers `POS_UNDETERMINED`. |
| **Cross-Border Supplies** | **Section 13 IGST Act** | Supplier or recipient located outside India | Unsupported in Phase 1A automated heuristics. | Always triggers `POS_UNDETERMINED`. |

---

### 2.5 Section 16(4) ITC Time-Limit Governance

Under Section 16(4) of the CGST Act, 2017, the statutory cutoff for claiming Input Tax Credit is the earlier of:
1. The **thirtieth day of November** following the end of the financial year to which such invoice or debit note pertains; or
2. The date of furnishing of the relevant **annual return (GSTR-9)** under Section 44.

#### Enforced Implementation Standard
- **No Automatic Disqualification:** The engine **NEVER** classifies an invoice as `INELIGIBLE_ITC` based purely on an invoice date calculation.
- **Evidence-Backed Review Flag:** If the invoice date indicates a potential lapse, the record status is set to:
  `status = "ITC_TIME_LIMIT_REVIEW_REQUIRED"` (Issue Code: `POTENTIAL_TIME_LIMIT_ISSUE`).
- **Audit Context Captured:**
  - Invoice Financial Year ($FY$)
  - Statutory 30th November cutoff for $FY$
  - Relevant Annual Return filing date (`gstr9_filed_date`), recorded with its source, retrieval date, and verification status. If unverified, system outputs `REVIEW_REQUIRED: FILING_HISTORY_UNVERIFIED`.
  - Debit note issuance date (evaluated independently from original invoice per Finance Act, 2020 amendment to Section 16(4)).
  - Evaluation of retrospective statutory relief (e.g. Sections 16(5) and 16(6) inserted by Finance (No. 2) Act, 2024 for FY 2017-18 through 2020-21).

---

### 2.6 Section 170 Statutory Rounding vs. Arithmetic Tolerances

- **Section 170 of the CGST Act:** Mandates rounding of final tax payable, refund due, and total invoice amounts to the **nearest rupee** (fractions of 50 paise or more rounded up to one rupee; fractions less than 50 paise disregarded).
- **Statutory Clarification:** Section 170 does **not** establish a general ₹5.00 tolerance for line-item arithmetic or tax discrepancies. Any line-level tolerance (e.g. ₹1.00 or ₹2.00) implemented in the software is an internal accounting tolerance parameter, not a statutory rule. All arithmetic discrepancies exceeding ₹0.00 are recorded in `document_validation_issues`.

---

## 3. Database Architecture & Multi-Record Entity Relationship (PostgreSQL 16)

### 3.1 Multi-Record Entity Relationship Diagram

```mermaid
erDiagram
    TENANTS ||--o{ TENANT_MEMBERSHIPS : governs
    USERS ||--o{ TENANT_MEMBERSHIPS : belongs_to
    TENANTS ||--o{ DOCUMENTS : owns
    TENANTS ||--o{ CANONICAL_INVOICES : ledgers
    
    DOCUMENTS ||--o{ DOCUMENT_RECORDS : contains
    DOCUMENTS ||--o{ DOCUMENT_AUDIT_LOG : logs

    DOCUMENT_RECORDS ||--o{ DOCUMENT_RECORD_LINES : itemizes
    DOCUMENT_RECORD_LINES ||--o{ DOCUMENT_LINE_TAX_COMPONENTS : taxes
    DOCUMENT_RECORDS ||--o{ DOCUMENT_FIELD_CANDIDATES : yields
    DOCUMENT_RECORDS ||--o{ DOCUMENT_FIELD_CORRECTIONS : tracks
    DOCUMENT_RECORDS ||--o{ DOCUMENT_RECORD_TAX_COMPONENTS : breaks_down
    DOCUMENT_RECORDS ||--o{ DOCUMENT_VALIDATION_ISSUES : generates
    DOCUMENT_RECORDS ||--o| CANONICAL_INVOICES : promotes_to

    CANONICAL_INVOICES ||--o{ CANONICAL_INVOICE_LINES : itemizes
    CANONICAL_INVOICES ||--o{ CANONICAL_TAX_SUMMARIES : summarizes
    CANONICAL_INVOICES ||--o{ CANONICAL_INVOICE_VERSIONS : version_history
    CANONICAL_INVOICES ||--o{ CANONICAL_INVOICE_EVENTS : event_log
    CANONICAL_INVOICES ||--o{ CREDIT_DEBIT_NOTE_LINKS : referenced_by
```

### 3.2 Executable Production Database Schema (PostgreSQL 16)

```sql
-- ============================================================================
-- 1. Database Role & Identity Setup
-- ============================================================================

DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'gst_app_user') THEN
        CREATE ROLE gst_app_user WITH LOGIN NOSUPERUSER NOINHERIT NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD 'gst_app_password';
    END IF;
END
$$;

CREATE TABLE tenants (
    id VARCHAR(64) PRIMARY KEY,
    name VARCHAR(255) NOT NULL,
    primary_gstin CHAR(15) NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE users (
    id VARCHAR(64) PRIMARY KEY,
    email VARCHAR(255) NOT NULL UNIQUE,
    full_name VARCHAR(255) NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE tenant_memberships (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id VARCHAR(64) NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    user_id VARCHAR(64) NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    role VARCHAR(30) NOT NULL, -- TENANT_ADMIN, ACCOUNTANT, REVIEWER, AUDITOR, READ_ONLY
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_tenant_user UNIQUE (tenant_id, user_id)
);

-- ============================================================================
-- 2. Physical Document Master
-- ============================================================================

CREATE TABLE documents (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id VARCHAR(64) NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    file_name VARCHAR(255) NOT NULL,
    file_hash_sha256 CHAR(64) NOT NULL,
    storage_uri VARCHAR(512) NOT NULL,
    storage_backend VARCHAR(20) NOT NULL DEFAULT 'MINIO',
    mime_type VARCHAR(100) NOT NULL,
    byte_size INTEGER NOT NULL,
    doc_category VARCHAR(30) NOT NULL, -- TAX_INVOICE, CREDIT_NOTE, DEBIT_NOTE, PURCHASE_REGISTER, GSTR2B
    processing_status VARCHAR(30) NOT NULL DEFAULT 'UPLOADED',
    record_count INTEGER NOT NULL DEFAULT 0,
    created_by VARCHAR(64) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_tenant_document_id UNIQUE (tenant_id, id),
    CONSTRAINT uq_tenant_doc_hash UNIQUE (tenant_id, file_hash_sha256),
    CONSTRAINT fk_document_creator_tenant FOREIGN KEY (tenant_id, created_by)
        REFERENCES tenant_memberships(tenant_id, user_id) ON DELETE RESTRICT
);

-- ============================================================================
-- 3. Document Records (Multi-Record Invoices, Credit Notes, GSTR-2B Sections)
-- ============================================================================

CREATE TABLE document_records (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id VARCHAR(64) NOT NULL,
    document_id UUID NOT NULL,
    record_index INTEGER NOT NULL DEFAULT 0,
    source_section VARCHAR(30) NOT NULL DEFAULT 'DEFAULT', -- B2B, B2BA, CDNR, CDNRA, ISD, IMPG, IMPGSEZ, ECO, BOOKS_ROW
    record_category VARCHAR(30) NOT NULL, -- TAX_INVOICE, CREDIT_NOTE, DEBIT_NOTE
    processing_status VARCHAR(30) NOT NULL DEFAULT 'EXTRACTED',
    -- EXTRACTED, VALIDATING, VALIDATED, NEEDS_REVIEW, SIGNED_OFF, APPROVED, REJECTED
    overall_confidence NUMERIC(5, 4),
    
    -- Candidate Financial & Identification Identifiers (Nullable until confirmed)
    supplier_gstin CHAR(15),
    recipient_gstin CHAR(15), -- Nullable for unregistered B2C recipients
    invoice_number VARCHAR(50),
    invoice_date DATE,
    place_of_supply CHAR(2),  -- Nullable for unresolved POS
    
    -- GSTR-2B Portal-Specific Attributes
    gstr2b_itc_available VARCHAR(5),       -- 'YES' | 'NO'
    gstr2b_ineligibility_reason TEXT,     -- e.g. 'SECTION_17_5_BLOCKED', 'SUPPLIER_GSTR1_FILED_AFTER_CUTOFF'
    supplier_filing_date DATE,
    gstr1_filing_period CHAR(7),           -- 'MM-YYYY'
    original_invoice_number VARCHAR(50),   -- for B2BA / CDNRA amendments
    original_invoice_date DATE,
    
    -- 5-Dimension Tax Structure (NO SILENT DEFAULTS; NULL if unverified)
    taxability VARCHAR(30),
    liability_mechanism VARCHAR(30),
    supplier_status VARCHAR(30),
    supply_context VARCHAR(30),
    tax_payment_route VARCHAR(30),
    
    -- Verified Financial Totals (NO DEFAULT ZERO; NULL until confirmed)
    taxable_value NUMERIC(15, 2),
    cgst NUMERIC(15, 2),
    sgst NUMERIC(15, 2),
    utgst NUMERIC(15, 2),
    igst NUMERIC(15, 2),
    cess NUMERIC(15, 2),
    invoice_total NUMERIC(15, 2),
    
    -- Frozen Snapshot upon Approval
    approved_snapshot JSONB,
    
    -- Four-Eyes Review & Approval Audit
    reviewed_by VARCHAR(64),
    reviewed_at TIMESTAMPTZ,
    signed_off_by VARCHAR(64),
    signed_off_at TIMESTAMPTZ,
    approved_by VARCHAR(64),
    approved_at TIMESTAMPTZ,
    approval_reason TEXT,
    
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_tenant_record_id UNIQUE (tenant_id, id),
    CONSTRAINT uq_doc_record UNIQUE (document_id, record_index),
    CONSTRAINT fk_record_document_composite FOREIGN KEY (tenant_id, document_id) 
        REFERENCES documents(tenant_id, id) ON DELETE CASCADE,
    CONSTRAINT fk_record_reviewer_tenant FOREIGN KEY (tenant_id, reviewed_by)
        REFERENCES tenant_memberships(tenant_id, user_id) ON DELETE RESTRICT,
    CONSTRAINT fk_record_signoff_tenant FOREIGN KEY (tenant_id, signed_off_by)
        REFERENCES tenant_memberships(tenant_id, user_id) ON DELETE RESTRICT,
    CONSTRAINT fk_record_approver_tenant FOREIGN KEY (tenant_id, approved_by)
        REFERENCES tenant_memberships(tenant_id, user_id) ON DELETE RESTRICT,
        
    -- Database Constraints for Four-Eyes Separation and Approval Completeness
    CONSTRAINT chk_four_eyes_distinct CHECK (
        signed_off_by IS NULL OR approved_by IS NULL OR signed_off_by != approved_by
    ),
    CONSTRAINT chk_signoff_completeness CHECK (
        processing_status != 'SIGNED_OFF' OR (
            signed_off_by IS NOT NULL AND signed_off_at IS NOT NULL
        )
    ),
    CONSTRAINT chk_approval_state_completeness CHECK (
        processing_status != 'APPROVED' OR (
            signed_off_by IS NOT NULL AND 
            signed_off_at IS NOT NULL AND
            approved_by IS NOT NULL AND 
            approved_at IS NOT NULL AND 
            approval_reason IS NOT NULL AND
            approved_snapshot IS NOT NULL
        )
    ),
    CONSTRAINT chk_approved_record_statutory_complete CHECK (
        processing_status != 'APPROVED' OR (
            taxability IS NOT NULL AND taxability != 'UNRESOLVED' AND
            liability_mechanism IS NOT NULL AND liability_mechanism != 'UNRESOLVED' AND
            supplier_status IS NOT NULL AND supplier_status != 'UNRESOLVED' AND
            supply_context IS NOT NULL AND supply_context != 'UNRESOLVED' AND
            tax_payment_route IS NOT NULL AND tax_payment_route != 'UNRESOLVED' AND
            place_of_supply IS NOT NULL AND
            taxable_value IS NOT NULL AND
            invoice_total IS NOT NULL
        )
    )
);

-- Trigger to Freeze Approved Records in document_records
CREATE OR REPLACE FUNCTION trg_document_records_freeze_on_approval()
RETURNS TRIGGER AS $$
BEGIN
    IF (OLD.processing_status = 'APPROVED' AND NEW.processing_status = 'APPROVED') THEN
        IF ROW(OLD.supplier_gstin, OLD.invoice_number, OLD.invoice_date, OLD.place_of_supply,
               OLD.taxable_value, OLD.cgst, OLD.sgst, OLD.utgst, OLD.igst, OLD.cess, OLD.invoice_total,
               OLD.taxability, OLD.liability_mechanism, OLD.supplier_status, OLD.supply_context,
               OLD.tax_payment_route, OLD.approved_snapshot)
           IS DISTINCT FROM
           ROW(NEW.supplier_gstin, NEW.invoice_number, NEW.invoice_date, NEW.place_of_supply,
               NEW.taxable_value, NEW.cgst, NEW.sgst, NEW.utgst, NEW.igst, NEW.cess, NEW.invoice_total,
               NEW.taxability, NEW.liability_mechanism, NEW.supplier_status, NEW.supply_context,
               NEW.tax_payment_route, NEW.approved_snapshot) THEN
            RAISE EXCEPTION 'Approved document records are frozen. Financial modifications to approved records are forbidden.';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_document_records_freeze
BEFORE UPDATE ON document_records
FOR EACH ROW EXECUTE FUNCTION trg_document_records_freeze_on_approval();

-- ============================================================================
-- 4. Candidate Extraction Evidence & Provenance
-- ============================================================================

CREATE TABLE document_field_candidates (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id VARCHAR(64) NOT NULL,
    record_id UUID NOT NULL,
    field_name VARCHAR(50) NOT NULL,
    raw_value TEXT,
    normalized_value TEXT,
    confidence NUMERIC(5, 4) NOT NULL,
    page_number INTEGER NOT NULL DEFAULT 1,
    bounding_box JSONB, -- {"x0": 0.12, "y0": 0.34, "x1": 0.45, "y1": 0.38} (normalized 0.0-1.0)
    source_coordinate VARCHAR(50), -- e.g. "Sheet1!B14" for Excel
    ocr_source VARCHAR(30) NOT NULL, -- NATIVE_PDF_TEXT, TESSERACT_OCR, EXCEL_CELL
    is_inferred BOOLEAN NOT NULL DEFAULT FALSE,
    inference_rule VARCHAR(100),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_tenant_field_candidate UNIQUE (tenant_id, id),
    CONSTRAINT fk_candidate_record_composite FOREIGN KEY (tenant_id, record_id)
        REFERENCES document_records(tenant_id, id) ON DELETE CASCADE
);

-- ============================================================================
-- 5. Field Review & Correction History (Never Overwrite Original Extraction)
-- ============================================================================

CREATE TABLE document_field_corrections (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id VARCHAR(64) NOT NULL,
    record_id UUID NOT NULL,
    field_name VARCHAR(50) NOT NULL,
    original_extracted_value TEXT,
    corrected_value TEXT NOT NULL,
    correction_reason TEXT NOT NULL,
    evidence_reference TEXT,
    corrected_by VARCHAR(64) NOT NULL,
    corrected_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_tenant_correction_id UNIQUE (tenant_id, id),
    CONSTRAINT fk_correction_record_composite FOREIGN KEY (tenant_id, record_id)
        REFERENCES document_records(tenant_id, id) ON DELETE CASCADE,
    CONSTRAINT fk_correction_user_tenant FOREIGN KEY (tenant_id, corrected_by)
        REFERENCES tenant_memberships(tenant_id, user_id) ON DELETE RESTRICT
);

-- ============================================================================
-- 6. Structured Tax Component Breakdown (Summary & Line Level)
-- ============================================================================

CREATE TABLE document_record_tax_components (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id VARCHAR(64) NOT NULL,
    record_id UUID NOT NULL,
    component_type VARCHAR(10) NOT NULL, -- CGST, SGST, UTGST, IGST, CESS
    printed_amount_raw TEXT,
    normalized_amount NUMERIC(15, 2),
    confirmed_amount NUMERIC(15, 2),
    tax_rate NUMERIC(5, 2),
    status VARCHAR(30) NOT NULL, -- EXTRACTED_NON_ZERO, EXTRACTED_ZERO, LEGALLY_ZERO, ROUNDED_TO_ZERO, MISSING_OR_UNREADABLE, NOT_APPLICABLE, UNRESOLVED
    evidence_reference TEXT,
    is_inferred BOOLEAN NOT NULL DEFAULT FALSE,
    inference_provenance TEXT,
    confirmed_by VARCHAR(64),
    confirmed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_tenant_tax_comp UNIQUE (tenant_id, record_id, component_type),
    CONSTRAINT fk_taxcomp_record_composite FOREIGN KEY (tenant_id, record_id)
        REFERENCES document_records(tenant_id, id) ON DELETE CASCADE,
    CONSTRAINT fk_taxcomp_confirmer_tenant FOREIGN KEY (tenant_id, confirmed_by)
        REFERENCES tenant_memberships(tenant_id, user_id) ON DELETE RESTRICT
);

CREATE TABLE document_record_lines (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id VARCHAR(64) NOT NULL,
    record_id UUID NOT NULL,
    line_number INTEGER NOT NULL,
    hsn_sac VARCHAR(10),
    description TEXT,
    quantity NUMERIC(12, 4),
    unit_price NUMERIC(15, 4),
    taxable_value NUMERIC(15, 2) NOT NULL,
    tax_rate NUMERIC(5, 2) NOT NULL,
    cgst NUMERIC(15, 2),
    sgst NUMERIC(15, 2),
    utgst NUMERIC(15, 2),
    igst NUMERIC(15, 2),
    cess NUMERIC(15, 2),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_tenant_record_line UNIQUE (tenant_id, record_id, line_number),
    CONSTRAINT fk_line_record_composite FOREIGN KEY (tenant_id, record_id)
        REFERENCES document_records(tenant_id, id) ON DELETE CASCADE
);

CREATE TABLE document_line_tax_components (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id VARCHAR(64) NOT NULL,
    record_id UUID NOT NULL,
    line_number INTEGER NOT NULL,
    component_type VARCHAR(10) NOT NULL, -- CGST, SGST, UTGST, IGST, CESS
    printed_amount_raw TEXT,
    normalized_amount NUMERIC(15, 2),
    confirmed_amount NUMERIC(15, 2),
    tax_rate NUMERIC(5, 2),
    status VARCHAR(30) NOT NULL,
    evidence_reference TEXT,
    is_inferred BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_tenant_line_tax_comp UNIQUE (tenant_id, record_id, line_number, component_type),
    CONSTRAINT fk_linetaxcomp_line_composite FOREIGN KEY (tenant_id, record_id, line_number)
        REFERENCES document_record_lines(tenant_id, record_id, line_number) ON DELETE CASCADE
);

-- ============================================================================
-- 7. Validation Issues & Audit Log (Append-Only Non-Cascading Audit)
-- ============================================================================

CREATE TABLE document_validation_issues (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id VARCHAR(64) NOT NULL,
    record_id UUID NOT NULL,
    issue_code VARCHAR(60) NOT NULL,
    severity VARCHAR(20) NOT NULL, -- CRITICAL, ERROR, WARNING
    field_name VARCHAR(50),
    message TEXT NOT NULL,
    is_resolved BOOLEAN NOT NULL DEFAULT FALSE,
    resolved_by VARCHAR(64),
    resolved_at TIMESTAMPTZ,
    resolution_notes TEXT,
    CONSTRAINT uq_tenant_val_issue UNIQUE (tenant_id, id),
    CONSTRAINT fk_issue_record_composite FOREIGN KEY (tenant_id, record_id)
        REFERENCES document_records(tenant_id, id) ON DELETE CASCADE,
    CONSTRAINT fk_issue_resolver_tenant FOREIGN KEY (tenant_id, resolved_by)
        REFERENCES tenant_memberships(tenant_id, user_id) ON DELETE RESTRICT
);

CREATE TABLE document_audit_log (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id VARCHAR(64) NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
    document_id UUID NOT NULL,
    user_id VARCHAR(64) NOT NULL,
    action VARCHAR(50) NOT NULL, -- UPLOAD, VIEW, OVERRIDE, SIGNOFF, APPROVE, REJECT
    details JSONB NOT NULL,
    client_ip VARCHAR(45),
    timestamp TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT fk_audit_document_composite FOREIGN KEY (tenant_id, document_id)
        REFERENCES documents(tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT fk_audit_user_tenant FOREIGN KEY (tenant_id, user_id)
        REFERENCES tenant_memberships(tenant_id, user_id) ON DELETE RESTRICT
);

-- ============================================================================
-- 8. Phase 1B Canonical Ledger Target (Append-Only with Strict Immutability)
-- ============================================================================

CREATE TABLE canonical_invoices (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id VARCHAR(64) NOT NULL,
    source_record_id UUID NOT NULL,
    doc_type VARCHAR(30) NOT NULL,
    supplier_gstin CHAR(15) NOT NULL,
    recipient_gstin CHAR(15), -- Nullable for B2C
    invoice_number VARCHAR(50) NOT NULL,
    invoice_date DATE NOT NULL,
    place_of_supply CHAR(2) NOT NULL,
    taxability VARCHAR(30) NOT NULL,
    liability_mechanism VARCHAR(30) NOT NULL,
    taxable_value NUMERIC(15, 2) NOT NULL,
    cgst NUMERIC(15, 2) NOT NULL,
    sgst NUMERIC(15, 2) NOT NULL,
    utgst NUMERIC(15, 2) NOT NULL,
    igst NUMERIC(15, 2) NOT NULL,
    cess NUMERIC(15, 2) NOT NULL,
    total_tax NUMERIC(15, 2) GENERATED ALWAYS AS (cgst + sgst + utgst + igst + cess) STORED,
    invoice_total NUMERIC(15, 2) NOT NULL,
    version_number INTEGER NOT NULL DEFAULT 1,
    status VARCHAR(30) NOT NULL DEFAULT 'ACTIVE', -- ACTIVE, SUPERSEDED, CANCELLED
    superseded_by UUID,
    promoted_by VARCHAR(64) NOT NULL,
    promoted_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_tenant_canonical_id UNIQUE (tenant_id, id),
    CONSTRAINT uq_canonical_record_version UNIQUE (tenant_id, supplier_gstin, invoice_number, invoice_date, version_number),
    CONSTRAINT fk_canonical_record_composite FOREIGN KEY (tenant_id, source_record_id)
        REFERENCES document_records(tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT fk_canonical_promoter_tenant FOREIGN KEY (tenant_id, promoted_by)
        REFERENCES tenant_memberships(tenant_id, user_id) ON DELETE RESTRICT,
    CONSTRAINT fk_canonical_superseded FOREIGN KEY (tenant_id, superseded_by)
        REFERENCES canonical_invoices(tenant_id, id) ON DELETE RESTRICT
);

-- Canonical Immutability Trigger: Assert that all financial & identification columns remain identical during supersession
CREATE OR REPLACE FUNCTION trg_canonical_invoices_strict_immutability()
RETURNS TRIGGER AS $$
BEGIN
    IF (OLD.status = 'ACTIVE' AND (NEW.status = 'SUPERSEDED' OR NEW.status = 'CANCELLED')) THEN
        IF (NEW.status = 'SUPERSEDED' AND (NEW.superseded_by IS NULL OR NEW.superseded_by = OLD.id)) THEN
            RAISE EXCEPTION 'Supersession requires a valid distinct successor record ID.';
        END IF;

        IF ROW(OLD.tenant_id, OLD.source_record_id, OLD.supplier_gstin, OLD.invoice_number, OLD.invoice_date, 
               OLD.place_of_supply, OLD.taxable_value, OLD.cgst, OLD.sgst, OLD.utgst, 
               OLD.igst, OLD.cess, OLD.invoice_total, OLD.recipient_gstin, OLD.doc_type, 
               OLD.taxability, OLD.liability_mechanism, OLD.promoted_by, OLD.promoted_at, 
               OLD.version_number) 
           IS NOT DISTINCT FROM 
           ROW(NEW.tenant_id, NEW.source_record_id, NEW.supplier_gstin, NEW.invoice_number, NEW.invoice_date, 
               NEW.place_of_supply, NEW.taxable_value, NEW.cgst, NEW.sgst, NEW.utgst, 
               NEW.igst, NEW.cess, NEW.invoice_total, NEW.recipient_gstin, NEW.doc_type, 
               NEW.taxability, NEW.liability_mechanism, NEW.promoted_by, NEW.promoted_at, 
               NEW.version_number) THEN
            RETURN NEW;
        ELSE
            RAISE EXCEPTION 'Financial fields in canonical records are immutable. Mutating data during status transition is strictly forbidden.';
        END IF;
    END IF;
    RAISE EXCEPTION 'Canonical invoices are immutable append-only records. Direct updates are prohibited.';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_canonical_invoices_immutable
BEFORE UPDATE ON canonical_invoices
FOR EACH ROW EXECUTE FUNCTION trg_canonical_invoices_strict_immutability();

-- Reusable Prevent Delete Trigger for Append-Only Financial Logs
CREATE OR REPLACE FUNCTION trg_prevent_delete_immutable()
RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'Table % is strictly append-only. DELETE and TRUNCATE operations are forbidden.', TG_TABLE_NAME;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_canonical_invoices_nodelete
BEFORE DELETE ON canonical_invoices
FOR EACH ROW EXECUTE FUNCTION trg_prevent_delete_immutable();

CREATE TABLE canonical_invoice_events (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id VARCHAR(64) NOT NULL,
    canonical_id UUID NOT NULL,
    event_type VARCHAR(50) NOT NULL, -- PROMOTED, SUPERSEDED, CANCELLED, RECONCILED
    performed_by VARCHAR(64) NOT NULL,
    event_payload JSONB NOT NULL,
    timestamp TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT fk_event_canonical_composite FOREIGN KEY (tenant_id, canonical_id)
        REFERENCES canonical_invoices(tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT fk_event_actor_tenant FOREIGN KEY (tenant_id, performed_by)
        REFERENCES tenant_memberships(tenant_id, user_id) ON DELETE RESTRICT
);

CREATE TRIGGER trg_canonical_events_nodelete
BEFORE DELETE ON canonical_invoice_events
FOR EACH ROW EXECUTE FUNCTION trg_prevent_delete_immutable();

CREATE TRIGGER trg_document_audit_nodelete
BEFORE DELETE ON document_audit_log
FOR EACH ROW EXECUTE FUNCTION trg_prevent_delete_immutable();

CREATE TRIGGER trg_field_corrections_nodelete
BEFORE DELETE ON document_field_corrections
FOR EACH ROW EXECUTE FUNCTION trg_prevent_delete_immutable();

CREATE TABLE canonical_invoice_versions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id VARCHAR(64) NOT NULL,
    canonical_id UUID NOT NULL,
    version_number INTEGER NOT NULL,
    ledger_snapshot JSONB NOT NULL,
    change_reason TEXT NOT NULL,
    created_by VARCHAR(64) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_tenant_version_record UNIQUE (tenant_id, canonical_id, version_number),
    CONSTRAINT fk_version_canonical_composite FOREIGN KEY (tenant_id, canonical_id)
        REFERENCES canonical_invoices(tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT fk_version_creator_tenant FOREIGN KEY (tenant_id, created_by)
        REFERENCES tenant_memberships(tenant_id, user_id) ON DELETE RESTRICT
);

CREATE TABLE canonical_tax_summaries (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id VARCHAR(64) NOT NULL,
    canonical_id UUID NOT NULL,
    tax_rate NUMERIC(5, 2) NOT NULL,
    taxable_value NUMERIC(15, 2) NOT NULL,
    cgst NUMERIC(15, 2) NOT NULL,
    sgst NUMERIC(15, 2) NOT NULL,
    utgst NUMERIC(15, 2) NOT NULL,
    igst NUMERIC(15, 2) NOT NULL,
    cess NUMERIC(15, 2) NOT NULL,
    CONSTRAINT uq_tenant_rate_summary UNIQUE (tenant_id, canonical_id, tax_rate),
    CONSTRAINT fk_taxsummary_canonical_composite FOREIGN KEY (tenant_id, canonical_id)
        REFERENCES canonical_invoices(tenant_id, id) ON DELETE CASCADE
);

CREATE TABLE credit_debit_note_links (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id VARCHAR(64) NOT NULL,
    note_canonical_id UUID NOT NULL,
    original_canonical_id UUID,
    original_invoice_number VARCHAR(50) NOT NULL,
    original_invoice_date DATE,
    original_supplier_gstin CHAR(15) NOT NULL,
    reason_code VARCHAR(30) NOT NULL, -- 01_SALES_RETURN, 02_POST_SALE_DISCOUNT, 03_DEFICIENCY_IN_SERVICE, 04_CORRECTION
    match_status VARCHAR(30) NOT NULL DEFAULT 'UNLINKED', -- UNLINKED, LINKED_AUTOMATIC, LINKED_MANUAL, DISPUTED
    matched_by VARCHAR(64),
    matched_at TIMESTAMPTZ,
    CONSTRAINT uq_note_original_link UNIQUE (note_canonical_id, original_invoice_number, original_supplier_gstin),
    CONSTRAINT fk_note_canonical_composite FOREIGN KEY (tenant_id, note_canonical_id)
        REFERENCES canonical_invoices(tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT fk_original_canonical_composite FOREIGN KEY (tenant_id, original_canonical_id)
        REFERENCES canonical_invoices(tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT fk_matcher_tenant FOREIGN KEY (tenant_id, matched_by)
        REFERENCES tenant_memberships(tenant_id, user_id) ON DELETE RESTRICT
);
```

---

## 4. Complete Row-Level Security (RLS) Specification

To enforce complete multi-tenant isolation, Row-Level Security is enabled and forced on **every tenant-owned table**, without exception:

```sql
-- 1. Enable and Force RLS Across Every Tenant Table
ALTER TABLE tenant_memberships ENABLE ROW LEVEL SECURITY;
ALTER TABLE tenant_memberships FORCE ROW LEVEL SECURITY;

ALTER TABLE documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE documents FORCE ROW LEVEL SECURITY;

ALTER TABLE document_records ENABLE ROW LEVEL SECURITY;
ALTER TABLE document_records FORCE ROW LEVEL SECURITY;

ALTER TABLE document_record_lines ENABLE ROW LEVEL SECURITY;
ALTER TABLE document_record_lines FORCE ROW LEVEL SECURITY;

ALTER TABLE document_line_tax_components ENABLE ROW LEVEL SECURITY;
ALTER TABLE document_line_tax_components FORCE ROW LEVEL SECURITY;

ALTER TABLE document_field_candidates ENABLE ROW LEVEL SECURITY;
ALTER TABLE document_field_candidates FORCE ROW LEVEL SECURITY;

ALTER TABLE document_field_corrections ENABLE ROW LEVEL SECURITY;
ALTER TABLE document_field_corrections FORCE ROW LEVEL SECURITY;

ALTER TABLE document_record_tax_components ENABLE ROW LEVEL SECURITY;
ALTER TABLE document_record_tax_components FORCE ROW LEVEL SECURITY;

ALTER TABLE document_validation_issues ENABLE ROW LEVEL SECURITY;
ALTER TABLE document_validation_issues FORCE ROW LEVEL SECURITY;

ALTER TABLE document_audit_log ENABLE ROW LEVEL SECURITY;
ALTER TABLE document_audit_log FORCE ROW LEVEL SECURITY;

ALTER TABLE canonical_invoices ENABLE ROW LEVEL SECURITY;
ALTER TABLE canonical_invoices FORCE ROW LEVEL SECURITY;

ALTER TABLE canonical_invoice_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE canonical_invoice_events FORCE ROW LEVEL SECURITY;

ALTER TABLE canonical_invoice_versions ENABLE ROW LEVEL SECURITY;
ALTER TABLE canonical_invoice_versions FORCE ROW LEVEL SECURITY;

ALTER TABLE canonical_tax_summaries ENABLE ROW LEVEL SECURITY;
ALTER TABLE canonical_tax_summaries FORCE ROW LEVEL SECURITY;

ALTER TABLE credit_debit_note_links ENABLE ROW LEVEL SECURITY;
ALTER TABLE credit_debit_note_links FORCE ROW LEVEL SECURITY;

-- 2. Define Tenant Isolation Policies
CREATE POLICY tenant_memberships_policy ON tenant_memberships FOR ALL TO gst_app_user
    USING (tenant_id = current_setting('app.current_tenant_id', true))
    WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));

CREATE POLICY tenant_documents_policy ON documents FOR ALL TO gst_app_user
    USING (tenant_id = current_setting('app.current_tenant_id', true))
    WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));

CREATE POLICY tenant_records_policy ON document_records FOR ALL TO gst_app_user
    USING (tenant_id = current_setting('app.current_tenant_id', true))
    WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));

CREATE POLICY tenant_lines_policy ON document_record_lines FOR ALL TO gst_app_user
    USING (tenant_id = current_setting('app.current_tenant_id', true))
    WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));

CREATE POLICY tenant_linetaxcomp_policy ON document_line_tax_components FOR ALL TO gst_app_user
    USING (tenant_id = current_setting('app.current_tenant_id', true))
    WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));

CREATE POLICY tenant_candidates_policy ON document_field_candidates FOR ALL TO gst_app_user
    USING (tenant_id = current_setting('app.current_tenant_id', true))
    WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));

CREATE POLICY tenant_corrections_policy ON document_field_corrections FOR ALL TO gst_app_user
    USING (tenant_id = current_setting('app.current_tenant_id', true))
    WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));

CREATE POLICY tenant_taxcomp_policy ON document_record_tax_components FOR ALL TO gst_app_user
    USING (tenant_id = current_setting('app.current_tenant_id', true))
    WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));

CREATE POLICY tenant_valissues_policy ON document_validation_issues FOR ALL TO gst_app_user
    USING (tenant_id = current_setting('app.current_tenant_id', true))
    WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));

CREATE POLICY tenant_auditlog_policy ON document_audit_log FOR ALL TO gst_app_user
    USING (tenant_id = current_setting('app.current_tenant_id', true))
    WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));

CREATE POLICY tenant_canonical_policy ON canonical_invoices FOR ALL TO gst_app_user
    USING (tenant_id = current_setting('app.current_tenant_id', true))
    WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));

CREATE POLICY tenant_canevents_policy ON canonical_invoice_events FOR ALL TO gst_app_user
    USING (tenant_id = current_setting('app.current_tenant_id', true))
    WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));

CREATE POLICY tenant_canversions_policy ON canonical_invoice_versions FOR ALL TO gst_app_user
    USING (tenant_id = current_setting('app.current_tenant_id', true))
    WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));

CREATE POLICY tenant_cantaxsum_policy ON canonical_tax_summaries FOR ALL TO gst_app_user
    USING (tenant_id = current_setting('app.current_tenant_id', true))
    WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));

CREATE POLICY tenant_cdnlinks_policy ON credit_debit_note_links FOR ALL TO gst_app_user
    USING (tenant_id = current_setting('app.current_tenant_id', true))
    WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));

-- 3. Grants and Revocations
GRANT CONNECT ON DATABASE gst_copilot TO gst_app_user;
GRANT USAGE ON SCHEMA public TO gst_app_user;
GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA public TO gst_app_user;
REVOKE DELETE, TRUNCATE ON canonical_invoices, canonical_invoice_events, document_audit_log, document_field_corrections FROM gst_app_user;
```

### Transaction-Scoped Parameterized Context Hook
In Python (SQLAlchemy asyncpg), tenant context is set **at the start of every transaction**:

```python
async with session_factory() as session:
    async with session.begin():
        # Parameterized set_config call with is_local=True (transaction-scoped)
        await session.execute(
            text("SELECT set_config('app.current_tenant_id', :tenant_id, true)"),
            {"tenant_id": authenticated_user.tenant_id}
        )
        # All queries within this transaction block are strictly bounded by RLS
        result = await session.execute(...)
```

#### Security Boundaries & Defense-in-Depth Limitations
- **RLS Limitation Disclosure:** A PostgreSQL custom setting (`app.current_tenant_id`) provides defense-in-depth within a trusted application context. It does not replace application parameterization. If an attacker achieves arbitrary SQL injection under the application role, they could theoretically execute `set_config('app.current_tenant_id', victim_id, true)`.
- **Mitigation:** The application database role (`gst_app_user`) has `NOSUPERUSER`, `NOBYPASSRLS`, cannot alter settings globally, and cannot execute DDL. Tenant IDs are verified against cryptographically signed JWT tokens before every transaction.

---

## 5. GSTR-2B Source Document Data Model

GSTR-2B is a static monthly auto-drafted Input Tax Credit (ITC) statement generated by the GST Portal based on suppliers' GSTR-1, GSTR-5, and GSTR-6 filings, as well as ICEGATE import data. It is not interchangeable with standard tax invoices or purchase registers.

### GSTR-2B Section Taxonomy

```python
class GSTR2BSection(str, Enum):
    B2B = "B2B"          # Inward supplies from registered persons (Table 3 Part A I)
    B2BA = "B2BA"        # Amendments to B2B supplies (Table 3 Part A II)
    CDNR = "CDNR"        # Credit/debit notes from registered persons (Table 3 Part A III)
    CDNRA = "CDNRA"      # Amendments to credit/debit notes (Table 3 Part A IV)
    ISD = "ISD"          # Input Service Distributor credit (Table 3 Part A V)
    ISDA = "ISDA"        # Amendments to ISD credit (Table 3 Part A VI)
    IMPG = "IMPG"        # Import of goods from overseas via ICEGATE (Table 3 Part A VII)
    IMPGSEZ = "IMPGSEZ"  # Import of goods from SEZ units/developers (Table 3 Part A VIII)
    ECO = "ECO"          # Supplies under Section 9(5) (Electronic Commerce Operator)
```

### Portal ITC Flags & Ineligibility Governance
Each GSTR-2B record contains portal-level flags:
- `itc_available`: `YES` | `NO`
- `itc_ineligibility_reason`: e.g. `SECTION_17_5_BLOCKED`, `SUPPLIER_GSTR1_FILED_AFTER_CUTOFF`, `POS_RECIPIENT_STATE_MISMATCH`, `RULE_38_BANKING`.
- `supplier_filing_date`: Date the supplier filed GSTR-1.
- `gstr1_period`: Tax period of the supplier's GSTR-1.
- GSTR-2B records marked with `itc_available == "NO"` are mapped directly to GSTR-3B Table 4(D)(2) (Ineligible ITC) or held in review rather than entering Table 4(A)(5).

---

## 6. Document Review & Four-Eyes Approval Workflow

### 6.1 State Machine

```mermaid
stateDiagram-v2
    [*] --> UPLOADED: Authenticated Upload (JWT)
    UPLOADED --> EXTRACTION_COMPLETE: Asynchronous Parser Worker
    
    EXTRACTION_COMPLETE --> VALIDATING: Automated Rules Engine
    
    VALIDATING --> VALIDATED: Zero Errors & Zero Warnings
    VALIDATING --> NEEDS_REVIEW: Incomplete Tax / Inferred POS / Math Discrepancy / Sec 16(4) Flag
    
    NEEDS_REVIEW --> VALIDATING: Reviewer Overrides Field
    NEEDS_REVIEW --> SIGNED_OFF: Reviewer Certifies Extraction
    
    VALIDATED --> SIGNED_OFF: Reviewer Signs Off Evidence
    
    SIGNED_OFF --> APPROVED: Authorized Accountant Approval
    NEEDS_REVIEW --> REJECTED: User Marks Void / Duplicate
    
    APPROVED --> [*]: Ready for Phase 1B Canonical Promotion
    REJECTED --> [*]
```

### 6.2 Four-Eyes Governance Standards
1. **Production Mode (Enterprise Default):**
   - **Reviewer Sign-off (`/signoff`):** Performed by a user with role `REVIEWER` or `ACCOUNTANT`. Confirms OCR and table extraction matches visual document evidence.
   - **Accountant Approval (`/approve`):** Performed by a user with role `ACCOUNTANT` or `TENANT_ADMIN`. Authorizes statutory tax classification and financial figures.
   - **Enforced Segregation of Duties:** `signed_off_by != approved_by`. The database check constraint `chk_four_eyes_distinct` aborts any update where both actors are identical.
2. **Development / Sandbox Mode:**
   - Single-user approval is permitted **only** when `APP_ENV = "local"` or `"ci"`. Every single-user approval logs an explicit audit flag `single_user_dev_approval = True`.

---

## 7. Revised API Contracts for Phase 1A

### A. Document Upload
`POST /api/v1/documents/upload`
- **Headers:** `Authorization: Bearer <JWT>`
- **Content-Type:** `multipart/form-data`
- **Request:** `file` (binary) + `doc_category`
- **Response (HTTP 202 Accepted):**
  ```json
  {
    "document_id": "9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d",
    "file_name": "apr2026_purchase_register.xlsx",
    "file_hash_sha256": "4a5e1e53b47c0b8929bb0d845e2a9b23b169db83789a421422ab8e8e7784b8f2",
    "processing_status": "UPLOADED",
    "record_count": 0,
    "tenant_id": "tenant_corp_01",
    "created_at": "2026-11-02T15:30:00Z"
  }
  ```

### B. Document Records Listing (Multi-Record View)
`GET /api/v1/documents/{document_id}/records?page=1&size=50`
- **Headers:** `Authorization: Bearer <JWT>`
- **Response (HTTP 200 OK):**
  ```json
  {
    "document_id": "9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d",
    "total_records": 45,
    "page": 1,
    "records": [
      {
        "record_id": "a1b2c3d4-e5f6-4a7b-8c9d-0e1f2a3b4c5d",
        "record_index": 1,
        "source_section": "BOOKS_ROW",
        "record_category": "TAX_INVOICE",
        "processing_status": "NEEDS_REVIEW",
        "supplier_gstin": "27AAPFU0939F1ZV",
        "invoice_number": "INV-2026-042",
        "overall_confidence": 0.9520,
        "critical_issues": 1,
        "warning_issues": 1
      }
    ]
  }
  ```

### C. Detailed Record Inspection
`GET /api/v1/documents/{document_id}/records/{record_id}`
- **Headers:** `Authorization: Bearer <JWT>`
- **Response (HTTP 200 OK):** Returns line items, 5-dimension tax treatment, component-wise tax status (`EXTRACTED_NON_ZERO`, `EXTRACTED_ZERO`, `LEGALLY_ZERO`, `MISSING_OR_UNREADABLE`), `computed_tax_estimate` (if applicable), and validation issues.

### D. Field Overrides (Record Level and Line Level)
- `POST /api/v1/documents/{document_id}/records/{record_id}/override`: Edits record-level candidate values, logs audit event into `document_field_corrections`, resets status to `VALIDATING`.
- `POST /api/v1/documents/{document_id}/records/{record_id}/lines/{line_number}/override`: Edits line-level candidate values (HSN, taxable, rate, tax amounts), logs audit event into `document_field_corrections`, recalculates record totals, and resets status to `VALIDATING`.

### E. Reviewer Sign-Off
`POST /api/v1/documents/{document_id}/records/{record_id}/signoff`
- **Headers:** `Authorization: Bearer <JWT>`
- **Response (HTTP 200 OK):** Reviewer signs off extraction evidence. Sets status to `SIGNED_OFF`.

### F. Authorized Approval
`POST /api/v1/documents/{document_id}/records/{record_id}/approve`
- **Headers:** `Authorization: Bearer <JWT>`
- **Precondition:** `processing_status == "SIGNED_OFF"` and `signed_off_by != current_user.id` (in production).
- **Response (HTTP 200 OK):** Sets status to `APPROVED`, populates `approved_snapshot`, and freezes financial values. Record is ready for Phase 1B canonical promotion.

---

## 8. Secure Storage Architecture & File Armor

### 8.1 Storage Isolation Specifications
- **Private Encrypted Object Store:** MinIO (local dev / test) and S3 (production) enforce AES-256 server-side encryption (SSE-S3 or customer KMS). Direct file URLs are forbidden; clients receive short-lived (15-minute TTL) presigned URLs generated after verifying JWT tenant membership.
- **RAM-Backed `/tmp` tmpfs:** Sized to $64\,\text{MB}$ strictly for in-flight multipart streaming buffers. Files are unlinked immediately after hash calculation and S3 upload.

### 8.2 File Armor & Parsing Limits
1. **Quarantine & Malware Scan:** Uploaded files enter a temporary quarantine bucket. In production, a ClamAV scanner daemon inspects files before processing.
2. **PDF Parser Sandboxing:** `pypdf` runs headless with JavaScript action execution disabled and external URL fetches blocked. (Note: Disabling JS is an interpreter setting, not a complete sanitizer; files remain quarantined during parsing).
3. **Excel Decompression Bomb Protection:**
   - Maximum uncompressed expanded size: $25\,\text{MB}$.
   - Maximum ZIP entry count: $500$ entries.
   - Maximum compression ratio: $10:1$.
   - Maximum single entry size: $5\,\text{MB}$.
   - Maximum XML entity depth: $100$.
   - Execution timeout: $5.0$ seconds; memory cap: $128\,\text{MB}$.
   - Password-protected or encrypted workbooks are immediately rejected with HTTP 422.

---

## 9. Testing Strategy & Benchmark Design

### 9.1 Starter 220-Document Benchmark Structure

| Dataset Slice | Count | Composition & Test Scenarios | Evaluation Gate |
| :--- | :--- | :--- | :--- |
| **Clean Digital Invoices** | 50 | Vector ERP PDFs (SAP, Tally, Zoho, Oracle). | Field extraction precision $\ge 98\%$, recall $\ge 98\%$. |
| **Scanned Invoices** | 50 | Real-world scans (200-300 DPI, varied typography). | OCR token accuracy, line-item alignment. |
| **Noisy & Skewed Invoices** | 30 | Rotated (5° to 45°), low contrast, mobile camera photos. | Preprocessor deskewing, fallback handling. |
| **Partial & Incomplete Invoices**| 30 | Missing dates, occluded tax heads, missing POS. | 100% routed to `NEEDS_REVIEW` (zero silent guessing). |
| **Arithmetic & Statutory Errors**| 30 | $Taxable + Taxes \ne Total$, $CGST \ne SGST$, wrong rate. | 100% detection rate by statutory rules engine. |
| **Section 34 Credit / Debit Notes**| 30 | Notes referencing original invoices, negative adjustments.| Original reference extracted; classified correctly. |

### 9.2 Benchmark Methodology & Caveats
- **Template Holdout Split:** The 220-document corpus is split by vendor/template (70% train/tune, 30% holdout) with layout fingerprinting to prevent template leakage.
- **Statistical Reality:** A 0.00% observed False Acceptance Rate (FAR) in 220 documents provides initial engineering validation, but does **not** prove zero real-world risk. All benchmark results report Wilson 95% score confidence intervals.
- **Negative Testing Gate:** 100% of unapproved, incomplete, tampered, or cross-tenant records must fail promotion attempts.

---

## 10. Phase 1A Implementation Milestones

```mermaid
flowchart LR
    M10["Milestone 1.0<br/>Multi-Tenant DB Schema,<br/>RLS & MinIO Storage"] --> M11["Milestone 1.1<br/>Multi-Record Ingestion<br/>& File Armor"]
    M11 --> M12["Milestone 1.2<br/>Line-Level OCR &<br/>Candidate Extraction"]
    M12 --> M13["Milestone 1.3<br/>5-Dimension Tax &<br/>POS Rules Engine"]
    M13 --> M14["Milestone 1.4<br/>Review Workspace API<br/>& Four-Eyes Sign-Off"]
```

- **Milestone 1.0 (Auth, Multi-Tenant Database & Storage Foundation):**
  - Schema migrations for `tenants`, `users`, `tenant_memberships`, `documents`, `document_records`, `document_record_lines`, `document_line_tax_components`, `document_field_candidates`, `document_field_corrections`, `document_record_tax_components`, `document_validation_issues`, `document_audit_log`, RLS policies on all tables, and immutability triggers.
  - MinIO client setup with encrypted buckets and presigned URL generator.
- **Milestone 1.1 (Multi-Record Ingestion Pipeline):**
  - Magic-byte file sniffer, MIME validator, and Excel/PDF decompression bounds.
  - Multi-record splitters for Excel (`.xlsx`), CSV, and multi-page batch PDFs.
- **Milestone 1.2 (Line-Level OCR & Candidate Field Extractor):**
  - `pypdf` text extractor + local Tesseract fallback.
  - Line-item parsing into `document_record_lines` and `document_line_tax_components` with bounding boxes.
- **Milestone 1.3 (Statutory Rules & Estimation Engine):**
  - 5-dimension tax classification model (Taxability, Liability, Supplier, Context, Route).
  - Component-wise tax tracking (`EXTRACTED_ZERO`, `LEGALLY_ZERO`, `MISSING_OR_UNREADABLE`).
  - POS decision engine and separate `computed_tax_estimate` generator.
- **Milestone 1.4 (Review Workspace API & Four-Eyes Sign-Off):**
  - Record-level and line-level field override endpoints (`/override`) with audit logging.
  - Separation of Reviewer sign-off (`/signoff`) and Accountant approval (`/approve`).
  - Terminal handoff to Phase 1B canonical promotion.

---

## 11. Statutory Questions Requiring Qualified Practitioner Alignment

1. **Bill-to / Ship-to Place of Supply Interpretation (Sec 10(1)(b)):**
   - When a purchase invoice specifies a Buyer in State A (e.g. Karnataka `29`) and a Consignee Address in State B (e.g. Maharashtra `27`), should the automated validator reject an IGST charge if the supplier is in Karnataka?
   - *Requires corporate policy on multi-branch logistics.*
2. **Reverse Charge Mechanism (RCM) Inward Tax Validation:**
   - Inward RCM supplies show ₹0.00 tax collected by the supplier. How should the document extraction engine validate that the recipient's downstream liability is correctly flagged for payment in cash and claim under GSTR-3B Table 4(A)(3)?
3. **De Minimis Commercial Rounding Thresholds:**
   - Section 170 of the CGST Act authorizes rounding to the nearest rupee. Across multi-line invoices with differing HSN rates, rounding differences can accumulate up to ₹5.00. What is the approved maximum rounding tolerance threshold before a document must be held in `NEEDS_REVIEW`?
4. **Section 16(4) Annual Return Cutoff Determination:**
   - How should the system verify whether the relevant annual return (GSTR-9) for a previous financial year has already been furnished, to compute whether the earlier of 30th November or the annual return filing date applies?

---

## 12. Implementation Readiness Checklist

- [x] Decoupled 5-dimension tax treatment model without silent defaults.
- [x] Explicit `EXTRACTED_ZERO` tax component tracking.
- [x] Complete candidate-to-approved data separation (`document_field_candidates`, `document_field_corrections`, `document_record_tax_components`, `document_line_tax_components`).
- [x] Approved record snapshot immutability (`approved_snapshot JSONB` + `trg_document_records_freeze`).
- [x] Database-level `CHECK` constraints enforcing Four-Eyes separation and statutory completeness on approval.
- [x] Composite tenant-aware foreign keys across all parent-child and user relationships.
- [x] Explicit PostgreSQL RLS policies on ALL 15 tenant-owned tables and transaction-scoped parameterized `set_config` hook.
- [x] Canonical immutability trigger enforcing row comparison on all financial and identification columns.
- [x] `BEFORE DELETE` triggers and permission revocations on immutable financial tables.
- [x] Line-level granularity (`document_record_lines`, `document_line_tax_components`) and line override API.
- [x] GSTR-2B section modeling (B2B, B2BA, CDNR, CDNRA, ISD, IMPG, IMPGSEZ, ECO) with portal ITC availability columns.
- [x] Four-Eyes review and approval workflow with enforced separation of roles.
- [x] Excel decompression bomb limits and PDF sandboxing.
- [x] Clear Phase 1A / Phase 1B milestone boundary.
