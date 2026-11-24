"""Phase 1A Document Intelligence Architecture & Customs Ledger (Proposed Baseline v3.5).

Revision ID: 0007
Revises: 0006
Create Date: 2026-11-23
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 0. Preserve existing RAG documents table by renaming to statutory_documents
    op.execute("ALTER TABLE documents RENAME TO statutory_documents;")
    op.execute(
        "ALTER TABLE statutory_documents RENAME CONSTRAINT uq_documents_doc_id TO "
        "uq_statutory_documents_doc_id;"
    )

    # 1. Statutory Reference Registries (duty_head_registry, rule_versions, applicability, uom)
    op.execute(r"""-- ============================================================================
-- 1B. Statutory Reference Registries (AUD-14-002 / AUD-14-011 / AUD-14-013)
-- ============================================================================
-- These tables are migration-seeded reference data. There is no runtime write
-- path for gst_app_user. Unknown codes are rejected by foreign key.

-- Dedicated NOLOGIN role that owns the ledger-writing procedures.
-- It exists so that ledger writes can be SECURITY DEFINER while the rest of the
-- runtime remains least-privilege (AUD-14-003 / AUD-14-023).
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'gst_ledger_writer') THEN
        CREATE ROLE gst_ledger_writer WITH NOLOGIN NOSUPERUSER NOINHERIT NOCREATEDB NOCREATEROLE NOBYPASSRLS;
    END IF;
END $$;

-- Migration-time only: gst_migrator must be a member of the writer role to hand
-- ownership of the SECURITY DEFINER ledger functions to it (AUD-14-003).
GRANT gst_ledger_writer TO gst_migrator;

CREATE TABLE duty_head_registry (
    duty_code VARCHAR(40) PRIMARY KEY,
    legacy_alias VARCHAR(30),
    duty_class VARCHAR(30) NOT NULL CHECK (duty_class IN ('GST', 'GST_CESS', 'CUSTOMS_DUTY', 'CUSTOMS_SURCHARGE', 'CUSTOMS_CESS', 'TRADE_REMEDY', 'RESIDUAL')),
    statutory_instrument TEXT NOT NULL,
    is_supported_phase_1a BOOLEAN NOT NULL,
    legal_verification_state VARCHAR(30) NOT NULL CHECK (legal_verification_state IN (
        'DESIGNED', 'SPECIFIED', 'STATICALLY_REVIEWED', 'LEGAL_VERIFICATION_PENDING', 'UNRESOLVED',
        'VERIFIED_APPLICABLE'
    )), -- Code-level design status only (AUD-15-022). Never consulted by the approval gate;
        -- the gate reads the per-rule state below and the tenant aggregate.
    CONSTRAINT chk_duty_code_width CHECK (char_length(duty_code) BETWEEN 3 AND 40),
    CONSTRAINT chk_legacy_alias_unique UNIQUE (legacy_alias)
);

CREATE TABLE duty_head_rule_versions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id VARCHAR(64) NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
    duty_code VARCHAR(40) NOT NULL REFERENCES duty_head_registry(duty_code) ON DELETE RESTRICT,
    version_number INTEGER NOT NULL CHECK (version_number >= 1),
    effective_from DATE NOT NULL,
    effective_to DATE,
    rate_basis VARCHAR(20) NOT NULL CHECK (rate_basis IN ('AD_VALOREM', 'SPECIFIC', 'COMPOUND', 'NOT_APPLICABLE')),
    rate_value NUMERIC(12, 6),
    base_components TEXT[] NOT NULL DEFAULT '{}',
    exclusion_components TEXT[] NOT NULL DEFAULT '{}',
    notification_ref VARCHAR(120),
    gazette_ref TEXT,
    verification_status VARCHAR(30) NOT NULL CHECK (verification_status IN (
        'DESIGNED', 'SPECIFIED', 'STATICALLY_REVIEWED', 'LEGAL_VERIFICATION_PENDING', 'UNRESOLVED',
        'VERIFIED_APPLICABLE'
    )),
    reviewed_by VARCHAR(64),                       -- Internal static reviewer (never legal sign-off).
    reviewed_at TIMESTAMPTZ,
    legal_opinion_ref TEXT,                        -- AUD-15-004: formal legal opinion identifier.
    legal_opinion_date DATE,
    legal_verifier_id TEXT,                        -- External counsel / named legal reviewer.
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_rule_version UNIQUE (tenant_id, duty_code, version_number),
    CONSTRAINT uq_rule_version_id UNIQUE (tenant_id, id),
    CONSTRAINT chk_rule_effective_window CHECK (effective_to IS NULL OR effective_to >= effective_from),
    CONSTRAINT chk_rule_amount_requires_rate CHECK (rate_basis = 'NOT_APPLICABLE' OR rate_value IS NOT NULL),
    CONSTRAINT chk_rule_verified_requires_evidence CHECK (
        verification_status <> 'STATICALLY_REVIEWED' OR (gazette_ref IS NOT NULL AND reviewed_by IS NOT NULL)
    ),
    -- AUD-15-004: only a formal legal opinion may satisfy the statutory gate.
    -- Internal static review (reviewed_by/gazette_ref) is deliberately insufficient.
    CONSTRAINT chk_rule_legal_opinion_required CHECK (
        verification_status <> 'VERIFIED_APPLICABLE'
        OR (legal_opinion_ref IS NOT NULL AND legal_opinion_date IS NOT NULL AND legal_verifier_id IS NOT NULL)
    ),
    CONSTRAINT fk_rule_reviewer_tenant FOREIGN KEY (tenant_id, reviewed_by)
        REFERENCES tenant_memberships(tenant_id, user_id) ON DELETE RESTRICT
);

CREATE TABLE customs_duty_applicability (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id VARCHAR(64) NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
    hsn_prefix VARCHAR(8) NOT NULL,
    duty_code VARCHAR(40) NOT NULL REFERENCES duty_head_registry(duty_code) ON DELETE RESTRICT,
    rule_version_id UUID NOT NULL,
    applicability VARCHAR(30) NOT NULL CHECK (applicability IN (
        'APPLICABLE', 'VERIFIED_ZERO', 'NOT_APPLICABLE', 'EXEMPT_BY_NOTIFICATION'
    )),
    notification_entry VARCHAR(120),
    effective_from DATE NOT NULL,
    effective_to DATE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_hsn_duty_window UNIQUE (tenant_id, hsn_prefix, duty_code, effective_from),
    CONSTRAINT chk_applicability_window CHECK (effective_to IS NULL OR effective_to >= effective_from),
    CONSTRAINT fk_applicability_rule FOREIGN KEY (tenant_id, rule_version_id)
        REFERENCES duty_head_rule_versions(tenant_id, id) ON DELETE RESTRICT
);

CREATE TABLE unit_of_measure (
    uom_code VARCHAR(10) PRIMARY KEY,
    dimension VARCHAR(10) NOT NULL CHECK (dimension IN ('MASS', 'VOLUME', 'COUNT')),
    factor_to_canonical NUMERIC(18, 6) NOT NULL CHECK (factor_to_canonical > 0),
    canonical_uom VARCHAR(10) NOT NULL,
    precision_scale INTEGER NOT NULL DEFAULT 6 CHECK (precision_scale BETWEEN 0 AND 6),
    source TEXT NOT NULL,
    verification_state VARCHAR(30) NOT NULL CHECK (verification_state IN (
        'DESIGNED', 'SPECIFIED', 'STATICALLY_REVIEWED', 'UNRESOLVED'
    )),
    CONSTRAINT fk_uom_canonical FOREIGN KEY (canonical_uom) REFERENCES unit_of_measure(uom_code) DEFERRABLE INITIALLY DEFERRED
);
""")

    # 2. Tenant Legal State & Aggregate Functions
    op.execute(r"""-- ----------------------------------------------------------------------------
-- Tenant-scoped aggregate legal state (AUD-15-022)
-- ----------------------------------------------------------------------------
-- The registry is global (one row per duty code); rule versions are tenant-scoped.
-- A single global aggregate would therefore be wrong: one tenant's pending rule
-- must not degrade another tenant's state, and one tenant's opinion must not
-- upgrade another's. The aggregate is consequently keyed by (tenant_id, duty_code).
-- Semantics: weakest (least verified) state across every rule version that tenant
-- holds for the duty head, including superseded versions. This is deliberately
-- conservative: one unreviewed historical version blocks approval for that head
-- until it is itself legally verified or removed under migration control.
-- The approval gate reads this table, not the view.
CREATE OR REPLACE FUNCTION fn_legal_state_rank(p_state TEXT)
RETURNS INTEGER
LANGUAGE sql
IMMUTABLE
AS $$
    SELECT CASE p_state
        WHEN 'VERIFIED_APPLICABLE'        THEN 0
        WHEN 'STATICALLY_REVIEWED'        THEN 1
        WHEN 'SPECIFIED'                  THEN 2
        WHEN 'DESIGNED'                   THEN 3
        WHEN 'LEGAL_VERIFICATION_PENDING' THEN 4
        ELSE 5
    END;
$$;

CREATE TABLE duty_head_tenant_legal_state (
    tenant_id VARCHAR(64) NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
    duty_code VARCHAR(40) NOT NULL REFERENCES duty_head_registry(duty_code) ON DELETE RESTRICT,
    aggregate_state VARCHAR(30) NOT NULL CHECK (aggregate_state IN (
        'DESIGNED', 'SPECIFIED', 'STATICALLY_REVIEWED', 'LEGAL_VERIFICATION_PENDING', 'UNRESOLVED',
        'VERIFIED_APPLICABLE'
    )),
    computed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT pk_tenant_duty_legal_state PRIMARY KEY (tenant_id, duty_code)
);

-- Recomputes one (tenant, duty head) aggregate. A head with no rule versions
-- resolves to UNRESOLVED, so a missing row can never be read as verified.
CREATE OR REPLACE FUNCTION fn_refresh_tenant_legal_state(
    p_tenant_id VARCHAR(64),
    p_duty_code VARCHAR(40)
) RETURNS VOID
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
DECLARE
    v_rank  INTEGER;
    v_state VARCHAR(30);
BEGIN
    SELECT COALESCE(MIN(fn_legal_state_rank(verification_status)), 5)
    INTO v_rank
    FROM duty_head_rule_versions
    WHERE tenant_id = p_tenant_id AND duty_code = p_duty_code;

    v_state := CASE v_rank
        WHEN 0 THEN 'VERIFIED_APPLICABLE'
        WHEN 1 THEN 'STATICALLY_REVIEWED'
        WHEN 2 THEN 'SPECIFIED'
        WHEN 3 THEN 'DESIGNED'
        WHEN 4 THEN 'LEGAL_VERIFICATION_PENDING'
        ELSE 'UNRESOLVED'
    END;

    INSERT INTO duty_head_tenant_legal_state (tenant_id, duty_code, aggregate_state, computed_at)
    VALUES (p_tenant_id, p_duty_code, v_state, NOW())
    ON CONFLICT (tenant_id, duty_code)
    DO UPDATE SET aggregate_state = EXCLUDED.aggregate_state, computed_at = EXCLUDED.computed_at;
END;
$$;

CREATE OR REPLACE FUNCTION trg_duty_head_rule_versions_sync_state()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        PERFORM fn_refresh_tenant_legal_state(NEW.tenant_id, NEW.duty_code);
    ELSIF TG_OP = 'DELETE' THEN
        PERFORM fn_refresh_tenant_legal_state(OLD.tenant_id, OLD.duty_code);
    ELSE
        IF (OLD.tenant_id, OLD.duty_code) IS DISTINCT FROM (NEW.tenant_id, NEW.duty_code) THEN
            PERFORM fn_refresh_tenant_legal_state(OLD.tenant_id, OLD.duty_code);
        END IF;
        PERFORM fn_refresh_tenant_legal_state(NEW.tenant_id, NEW.duty_code);
    END IF;
    RETURN NULL;
END;
$$;

CREATE TRIGGER trg_duty_head_rule_versions_sync_state
AFTER INSERT OR UPDATE OF tenant_id, duty_code, verification_status OR DELETE ON duty_head_rule_versions
FOR EACH ROW EXECUTE FUNCTION trg_duty_head_rule_versions_sync_state();

-- Read-only diagnostic view over the aggregate. security_invoker means the
-- caller needs SELECT on both underlying tables; the caller is additionally
-- constrained by the RLS policies on those tables.
CREATE VIEW v_duty_head_legal_state WITH (security_invoker = true) AS
SELECT s.tenant_id, s.duty_code, r.duty_class, s.aggregate_state, s.computed_at
FROM duty_head_tenant_legal_state s
JOIN duty_head_registry r ON r.duty_code = s.duty_code;
""")

    # 3. Tenant Annual Returns Registry
    op.execute(r"""CREATE TABLE tenant_gstin_annual_returns (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id VARCHAR(64) NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
    recipient_gstin CHAR(15) NOT NULL,
    financial_year CHAR(7) NOT NULL, -- e.g. '2023-24'
    return_type VARCHAR(10) NOT NULL DEFAULT 'GSTR9', -- 'GSTR9', 'GSTR9C', 'GSTR4'
    filing_date DATE NOT NULL,
    arn CHAR(15) NOT NULL,
    verification_source VARCHAR(30) NOT NULL, -- 'GSTN_PORTAL_API', 'OFFICIAL_ARN_RECEIPT'
    verification_status VARCHAR(30) NOT NULL DEFAULT 'VERIFIED', -- 'VERIFIED', 'DISPUTED'
    verified_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    verified_by VARCHAR(64) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_tenant_return_id UNIQUE (tenant_id, id),
    CONSTRAINT uq_tenant_gstin_fy_return UNIQUE (tenant_id, recipient_gstin, financial_year, return_type),
    CONSTRAINT chk_valid_fy_format CHECK (financial_year ~ '^\d{4}-\d{2}$'),
    CONSTRAINT chk_valid_return_type CHECK (return_type IN ('GSTR9', 'GSTR9C', 'GSTR4')),
    CONSTRAINT fk_return_verifier_tenant FOREIGN KEY (tenant_id, verified_by)
        REFERENCES tenant_memberships(tenant_id, user_id) ON DELETE RESTRICT
);
""")

    # 4. Physical Document Master & Versions
    op.execute(r"""-- ============================================================================
-- 2. Physical Document Master
-- ============================================================================

CREATE TABLE documents (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id VARCHAR(64) NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
    file_name VARCHAR(255) NOT NULL,
    file_hash_sha256 CHAR(64) NOT NULL,
    storage_uri VARCHAR(512) NOT NULL,
    storage_backend VARCHAR(20) NOT NULL DEFAULT 'MINIO',
    s3_version_id VARCHAR(128), -- Explicit S3/MinIO Object Version ID for immutable object retention and legal hold binding (AUD-07-006)
    mime_type VARCHAR(100) NOT NULL,
    byte_size INTEGER NOT NULL,
    doc_category VARCHAR(30) NOT NULL, -- TAX_INVOICE, CREDIT_NOTE, DEBIT_NOTE, BILL_OF_ENTRY, ISD_INVOICE, RCM_SELF_INVOICE, PURCHASE_REGISTER, GSTR2B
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

-- Immutable Source-Document Version Chain (AUD-14-015 / AUD-14-022)
-- Re-extraction or amendment creates a new version; the prior version is never rewritten.
CREATE TABLE document_versions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id VARCHAR(64) NOT NULL,
    document_id UUID NOT NULL,
    version_number INTEGER NOT NULL CHECK (version_number >= 1),
    content_sha256 CHAR(64) NOT NULL,
    s3_version_id VARCHAR(128),
    source VARCHAR(20) NOT NULL CHECK (source IN ('UPLOAD', 'REEXTRACTION', 'AMENDMENT')),
    supersedes_version_id UUID,
    received_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    CONSTRAINT uq_tenant_document_version_id UNIQUE (tenant_id, id),
    CONSTRAINT uq_tenant_document_version UNIQUE (tenant_id, document_id, version_number),
    CONSTRAINT fk_document_version_document FOREIGN KEY (tenant_id, document_id)
        REFERENCES documents(tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT fk_document_version_supersedes FOREIGN KEY (tenant_id, supersedes_version_id)
        REFERENCES document_versions(tenant_id, id) ON DELETE RESTRICT
);

CREATE UNIQUE INDEX uq_document_active_version
    ON document_versions (tenant_id, document_id)
    WHERE is_active = TRUE;

-- Versions are immutable evidence. The only permitted update is deactivating the
-- current version in the same transaction that inserts its successor (AUD-14-015).
CREATE OR REPLACE FUNCTION trg_document_versions_guard()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
BEGIN
    IF TG_OP IN ('DELETE', 'TRUNCATE') THEN
        RAISE EXCEPTION 'GS003_AUTHORIZATION_FAILURE: document versions are immutable and cannot be deleted'
            USING ERRCODE = '42501';
    END IF;
    IF (to_jsonb(NEW) - 'is_active') IS DISTINCT FROM (to_jsonb(OLD) - 'is_active') THEN
        RAISE EXCEPTION 'GS003_AUTHORIZATION_FAILURE: only is_active may change on a document version; insert a new version'
            USING ERRCODE = '42501';
    END IF;
    IF OLD.is_active = FALSE AND NEW.is_active = TRUE THEN
        RAISE EXCEPTION 'GS003_AUTHORIZATION_FAILURE: a superseded document version cannot be reactivated'
            USING ERRCODE = '42501';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_document_versions_guard
BEFORE UPDATE ON document_versions
FOR EACH ROW EXECUTE FUNCTION trg_document_versions_guard();

CREATE TRIGGER trg_document_versions_no_delete
BEFORE DELETE ON document_versions
FOR EACH ROW EXECUTE FUNCTION trg_document_versions_guard();

CREATE TRIGGER trg_document_versions_no_truncate
BEFORE TRUNCATE ON document_versions
FOR EACH STATEMENT EXECUTE FUNCTION trg_document_versions_guard();""")

    # 5. Document Records & Child Lines
    op.execute(r"""-- ============================================================================
-- 3. Document Records (Multi-Record Invoices, Credit Notes, GSTR-2B Sections)
-- ============================================================================

CREATE TABLE document_records (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id VARCHAR(64) NOT NULL,
    document_id UUID NOT NULL,
    source_document_version_id UUID,                -- Immutable evidence version (AUD-14-015 / AUD-14-022)
    record_index INTEGER NOT NULL DEFAULT 0,
    source_section VARCHAR(30) NOT NULL DEFAULT 'DEFAULT', -- B2B, B2BA, CDNR, CDNRA, ISD, ISDA, IMPG, IMPGA, IMPGSEZ, IMPGSEZA, ECO, BOOKS_ROW
    record_category VARCHAR(30) NOT NULL, -- TAX_INVOICE, CREDIT_NOTE, DEBIT_NOTE, BILL_OF_ENTRY, ISD_DISTRIBUTION, RCM_SELF_INVOICE
    processing_status VARCHAR(30) NOT NULL DEFAULT 'EXTRACTED',
    -- EXTRACTED, VALIDATING, VALIDATED, NEEDS_REVIEW, SIGNED_OFF, APPROVED, DUPLICATE_REVIEW, REJECTED
    overall_confidence NUMERIC(5, 4),

    -- Candidate Financial & Identification Identifiers (Nullable until confirmed)
    supplier_gstin CHAR(15),
    recipient_gstin CHAR(15), -- Nullable for unregistered B2C recipients
    invoice_number VARCHAR(50),
    invoice_date DATE,
    financial_year CHAR(7) NOT NULL, -- Deterministic statutory attribution (e.g. '2023-24') (DATA-014)
    place_of_supply CHAR(2),  -- Nullable for unresolved POS

    -- Foreign Currency Commercial Debt Liability (FEMA / EDPMS Invoicing)
    foreign_currency_code VARCHAR(3),               -- Foreign currency ISO code (e.g. 'USD', 'EUR', 'GBP')
    foreign_currency_amount NUMERIC(15, 2),         -- Invoice value payable to overseas supplier
    exchange_rate NUMERIC(12, 6),                   -- CBIC notified exchange rate under Section 14(3)(a) Customs Act
    exchange_rate_source VARCHAR(120),              -- Notification / reference for the rate used
    exchange_rate_date DATE,

    -- Customs Bill of Entry Attributes & Multi-Duty Architecture
    -- assessable_value is CLEARANCE-LEVEL: the Section 14 assessable value of THIS Bill of Entry
    -- (direct import or ex-bond clearance). It is never the consignment-level value.
    port_code CHAR(6),                              -- 6-character Indian Customs Port Code (e.g. 'INNSA1')
    boe_number VARCHAR(30),                          -- Bill of Entry Number
    boe_date DATE,                                   -- Bill of Entry Date
    assessable_value NUMERIC(15, 2),                -- s.14 assessable value of this clearance
    basic_customs_duty NUMERIC(15, 2),              -- Basic Customs Duty (Section 12 Customs Act)
    agriculture_infra_cess NUMERIC(15, 2),          -- AIDC (Finance Act 2021 s.124; NULL if unextracted)
    anti_dumping_duty NUMERIC(15, 2),               -- Anti-Dumping Duty (CTA 1975 s.9A; NULL if unextracted)
    safeguard_duty NUMERIC(15, 2),                  -- Safeguard Duty (CTA 1975 s.8B; NULL if unextracted)
    countervailing_duty NUMERIC(15, 2),             -- Countervailing Duty (CTA 1975 s.9; NULL if unextracted)
    social_welfare_surcharge NUMERIC(15, 2),        -- SWS (Finance Act 2018 s.110; resolved via duty rule version, not hardcoded)
    national_calamity_contingent_duty NUMERIC(15, 2), -- NCCD (Finance Act 2001 s.136; NULL if unextracted)
    other_statutory_customs_levies NUMERIC(15, 2),  -- Unsupported in Phase 1A: any non-zero value BLOCKS approval (AUD-14-005)
    commercial_port_terminal_charges NUMERIC(15, 2),-- Commercial handling/port charges (EXCLUDED from statutory base; capitalized in landed cost)
    customs_other_charges NUMERIC(15, 2),           -- Miscellaneous fees (excluded from statutory base; NULL if unextracted)
    customs_igst_taxable_base NUMERIC(15, 2),       -- Section 3(7)/3(8A) CTA valuation base (NOT a tax amount)
    igst NUMERIC(15, 2),                            -- THE canonical import IGST amount (consumed as ITC under GSTR-3B Table 4(A)(1))
    customs_compensation_cess NUMERIC(15, 2),       -- GST compensation cess paid at port (creditable; NULL if unextracted)
    total_customs_duty_payable NUMERIC(15, 2),      -- ICEGATE challan outlay (all duties + IGST + cess)
    total_landed_cost NUMERIC(15, 2),               -- Inventory acquisition cost (assessable + non-creditable duties + commercial charges)

    -- Bill of Entry Explicit Total Semantics & Provenance Discriminator
    boe_total_semantic_type VARCHAR(30),            -- 'ICEGATE_DUTY_OUTLAY', 'ASSESSABLE_VALUE', 'FOREIGN_COMMERCIAL_DEBT', 'TOTAL_LANDED_COST', 'UNKNOWN_OR_AMBIGUOUS'
    boe_total_source_document VARCHAR(50),          -- 'ICEGATE_DUTY_CHALLAN', 'GSTR_2B_IMPG', 'COMMERCIAL_INVOICE', 'ERP_GRN_VOUCHER'
    boe_total_provenance_verified BOOLEAN NOT NULL DEFAULT FALSE, -- Fails closed; TRUE only after reviewer verification
    boe_total_candidate_id UUID,                        -- Procedural link to document_field_candidates(id) (circular FK avoidance)
    boe_total_source_page INTEGER,                      -- 1-based page number on source document
    boe_total_bounding_box JSONB,                       -- Bounding box coordinates [ymin, xmin, ymax, xmax]
    boe_total_verified_by UUID,                         -- User ID who verified provenance (composite FK below)
    boe_total_verified_at TIMESTAMPTZ,                  -- Timestamp of provenance verification
    boe_total_verification_decision VARCHAR(20) CHECK (
        boe_total_verification_decision IS NULL OR boe_total_verification_decision IN ('ACCEPTED', 'CORRECTED', 'REJECTED')
    ),

    -- Section 3(8A) CTA Warehoused Goods Clearance
    -- The consignment entity is authoritative for consignment-level quantities; this record carries
    -- only clearance-level evidence. No cached previously-cleared or remaining quantity is stored here.
    is_warehoused_goods_sale BOOLEAN NOT NULL DEFAULT FALSE,
    consignment_id UUID,                            -- Composite FK to customs_bonded_consignments(tenant_id, id)
    consignment_version_id UUID,                    -- Assessment version used for this clearance (AUD-14-022)
    in_bond_transaction_value NUMERIC(15, 2),       -- Attributed transaction value T_ex under Section 3(8A)
    allocation_method VARCHAR(30) CHECK (
        allocation_method IS NULL OR allocation_method IN ('EXACT_SALE_LOT', 'PRO_RATA_ENGINEERING', 'MANUAL_REVIEW_DETERMINED')
    ),
    into_bond_boe_number VARCHAR(30),               -- Original Into-Bond Bill of Entry Number (Section 59)
    into_bond_boe_date DATE,                        -- Original Into-Bond Bill of Entry Date
    into_bond_port_code CHAR(6),                    -- Original Into-Bond Port Code
    warehousing_clearance_type VARCHAR(20) NOT NULL DEFAULT 'DIRECT_HOME_CONSUMPTION', -- 'DIRECT_HOME_CONSUMPTION', 'INTO_BOND', 'EX_BOND_FULL', 'EX_BOND_PARTIAL'
    cleared_quantity NUMERIC(18, 6),                -- Declared quantity cleared by this BoE (evidence input; ledger row is authoritative)
    quantity_uom VARCHAR(10),                       -- Declared UoM (resolved against unit_of_measure)
    canonical_cleared_quantity NUMERIC(18, 6),      -- Normalized to the consignment canonical UoM
    last_sale_invoice_number VARCHAR(50),           -- In-bond commercial invoice number of last sale (denormalized evidence)
    last_sale_invoice_date DATE,                    -- Date of last in-bond sale invoice
    last_sale_seller_name VARCHAR(150),             -- Seller in final in-bond transaction
    in_bond_sale_chain_depth INTEGER NOT NULL DEFAULT 0, -- Number of successive in-bond transactions in chain

    -- Section 18 Customs Act Provisional Assessment Lifecycle
    provisional_assessment_status VARCHAR(20) NOT NULL DEFAULT 'FINAL', -- 'FINAL', 'PROVISIONAL', 'FINALIZED'
    provisional_pd_bond_reference VARCHAR(100),     -- Provisional Duty bond reference
    final_assessment_order_number VARCHAR(100),     -- Final assessment order number under Section 18(2)
    final_assessment_date DATE,                     -- Date of Section 18(2) final order
    differential_duty_amount NUMERIC(15, 2),        -- Differential duty payable/refundable upon finalization (NULL if not determined)

    -- GSTR-2B Portal-Specific Attributes & Recipient Statutory Review
    gstr2b_itc_available VARCHAR(5),       -- 'YES' | 'NO' (Portal-level filing status)
    gstr2b_ineligibility_reason TEXT,     -- e.g. 'SECTION_16_4_CUTOFF', 'POS_RECIPIENT_STATE_MISMATCH'
    supplier_filing_date DATE,
    gstr1_filing_period CHAR(7),           -- 'MM-YYYY'
    original_invoice_number VARCHAR(50),   -- for B2BA / CDNRA amendments
    original_invoice_date DATE,
    recipient_itc_eligibility VARCHAR(35) DEFAULT 'PENDING_REVIEW', -- ELIGIBLE, INELIGIBLE_SEC_17_5, INELIGIBLE_NON_BUSINESS, COMMON_CREDIT_RULE_42_43, PENDING_REVIEW

    -- Section 16(4) Statutory Annual Return Filing History & Provenance
    recipient_gstr9_return_id UUID,                                 -- Normalized FK to tenant_gstin_annual_returns (REL-002)
    recipient_gstr9_filed_date DATE,
    recipient_gstr9_filing_status VARCHAR(30) DEFAULT 'UNVERIFIED', -- 'VERIFIED_FILED', 'VERIFIED_NOT_FILED', 'UNVERIFIED'
    recipient_gstr9_arn CHAR(15),                                   -- 15-character statutory Application Reference Number
    recipient_gstr9_verified_at TIMESTAMPTZ,
    recipient_gstr9_verified_by VARCHAR(64),

    -- Section 16(5) & Section 16(6) Statutory Relief Provenance (CBIC Circular 237/31/2024-GST)
    cancellation_order_date DATE,                                   -- Statutory cancellation order date
    effective_cancellation_date DATE,                               -- Effective cancellation date (prospective or retrospective)
    revocation_order_date DATE,                                     -- Date of statutory revocation cancellation order
    revocation_order_number VARCHAR(50),                            -- Official revocation proceeding order identifier
    revocation_restoration_effective_date DATE,                     -- Effective date of GSTIN registration restoration
    section_39_claim_filing_date DATE,                              -- Date of filing Section 39 return claiming the ITC

    -- Section 36 Accounts Retention, Dispute Proviso & Storage Legal Holds
    statutory_retention_due_date DATE,                              -- Section 44 annual return due date for this FY + 72 months
    is_under_dispute_or_proceeding BOOLEAN NOT NULL DEFAULT FALSE,  -- True if subject to appeal/proceeding/investigation
    proceeding_reference TEXT,                                      -- Appeal / Tribunal / Court case reference number
    disposal_order_date DATE,                                       -- Date of final disposal of proceeding/appeal (NULL if pending)
    retention_until_date DATE,                                      -- NULL if dispute pending (indefinite hold); otherwise Max(due_date, disposal+1yr)
    disposal_order_number VARCHAR(100),                             -- Official judgment/order reference
    disposal_proceeding_authority VARCHAR(100),                     -- Authority passing order (Appellate Authority, Tribunal, High Court)
    disposal_order_pdf_sha256 CHAR(64),                             -- SHA-256 of certified disposal order document
    disposal_verified_by VARCHAR(64),                               -- Legal counsel / Tenant Admin user ID verifying disposal
    disposal_verified_at TIMESTAMPTZ,                               -- Verification timestamp

    -- 5-Dimension Tax Structure (NO SILENT DEFAULTS; NULL if unverified)
    taxability VARCHAR(30),
    liability_mechanism VARCHAR(30),
    supplier_status VARCHAR(30),
    supply_context VARCHAR(30),
    tax_payment_route VARCHAR(30),

    -- Verified Financial Totals & Commercial Round-Off (NO financial column carries a zero default)
    taxable_value NUMERIC(15, 2),
    cgst NUMERIC(15, 2),
    sgst NUMERIC(15, 2),
    utgst NUMERIC(15, 2),
    cess NUMERIC(15, 2),
    extracted_round_off NUMERIC(5, 2),                              -- Source-stated commercial round-off line item
    calculated_residual NUMERIC(5, 2),                              -- Deterministic difference: invoice_total - (taxable + taxes + other)
    round_off NUMERIC(5, 2),                                        -- Source-backed approved round-off (bounded ±1.00); NULL if absent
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
    approval_idempotency_key VARCHAR(64),                           -- Client-supplied key; unique per tenant (AUD-14-006)
    approval_request_hash CHAR(71),                                 -- 'sha256:' + 64 hex chars; detects key reuse with different intent
    -- AUD-15-007: the only free-text field writable while a record is in
    -- DUPLICATE_REVIEW. It records why the record was routed there.
    duplicate_review_notes TEXT,

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_tenant_record_id UNIQUE (tenant_id, id),
    CONSTRAINT uq_doc_record UNIQUE (document_id, record_index),
    CONSTRAINT chk_doc_record_financial_year CHECK (financial_year ~ '^\d{4}-\d{2}$'),
    CONSTRAINT chk_doc_record_processing_status CHECK (processing_status IN (
        'EXTRACTED', 'VALIDATING', 'VALIDATED', 'NEEDS_REVIEW', 'SIGNED_OFF', 'APPROVED', 'DUPLICATE_REVIEW', 'REJECTED'
    )),
    CONSTRAINT chk_doc_record_provisional_status CHECK (provisional_assessment_status IN ('FINAL', 'PROVISIONAL', 'FINALIZED')),
    -- AUD-15-007: DUPLICATE_REVIEW is reachable only with a recorded reason.
    -- The runtime has no UPDATE privilege on duplicate_review_notes, so the
    -- only writer of that state is sp_route_document_record_to_duplicate_review.
    CONSTRAINT chk_duplicate_review_requires_notes CHECK (
        processing_status <> 'DUPLICATE_REVIEW' OR duplicate_review_notes IS NOT NULL
    ),
    CONSTRAINT chk_doc_record_commercial_round_off CHECK (round_off IS NULL OR (round_off >= -1.00 AND round_off <= 1.00)),
    CONSTRAINT chk_doc_record_extracted_round_off CHECK (extracted_round_off IS NULL OR (extracted_round_off >= -1.00 AND extracted_round_off <= 1.00)),
    CONSTRAINT chk_doc_record_boe_semantic_type CHECK (
        boe_total_semantic_type IS NULL OR boe_total_semantic_type IN (
            'ICEGATE_DUTY_OUTLAY', 'ASSESSABLE_VALUE', 'FOREIGN_COMMERCIAL_DEBT', 'TOTAL_LANDED_COST', 'UNKNOWN_OR_AMBIGUOUS'
        )
    ),
    CONSTRAINT chk_doc_record_warehousing_type CHECK (
        warehousing_clearance_type IN ('DIRECT_HOME_CONSUMPTION', 'INTO_BOND', 'EX_BOND_FULL', 'EX_BOND_PARTIAL')
    ),
    -- AUD-14-019: mutually consistent clearance-type combinations. No combination may bypass valuation.
    CONSTRAINT chk_clearance_type_consistency CHECK (
        (warehousing_clearance_type = 'DIRECT_HOME_CONSUMPTION'
            AND is_warehoused_goods_sale = FALSE
            AND consignment_id IS NULL
            AND cleared_quantity IS NULL)
        OR (warehousing_clearance_type = 'INTO_BOND'
            AND is_warehoused_goods_sale = FALSE
            AND consignment_id IS NULL
            AND cleared_quantity IS NULL)
        OR (warehousing_clearance_type IN ('EX_BOND_FULL', 'EX_BOND_PARTIAL')
            AND is_warehoused_goods_sale = TRUE
            AND consignment_id IS NOT NULL
            AND cleared_quantity IS NOT NULL AND cleared_quantity > 0)
    ),
    CONSTRAINT chk_exbond_requires_transaction_value CHECK (
        is_warehoused_goods_sale = FALSE OR in_bond_transaction_value IS NOT NULL
    ),
    CONSTRAINT chk_cleared_quantity_requires_uom CHECK (
        cleared_quantity IS NULL OR quantity_uom IS NOT NULL
    ),
    CONSTRAINT chk_boe_excludes_domestic_taxes CHECK (
        record_category <> 'BILL_OF_ENTRY' OR (
            (cgst IS NULL OR cgst = 0.00) AND
            (sgst IS NULL OR sgst = 0.00) AND
            (utgst IS NULL OR utgst = 0.00)
        )
    ),
    CONSTRAINT fk_record_document_composite FOREIGN KEY (tenant_id, document_id)
        REFERENCES documents(tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT fk_record_document_version FOREIGN KEY (tenant_id, source_document_version_id)
        REFERENCES document_versions(tenant_id, id) ON DELETE RESTRICT,
    -- fk_record_consignment and fk_record_consignment_version are added by ALTER TABLE
    -- after the customs consignment tables are created (forward-reference ordering).
    CONSTRAINT fk_record_quantity_uom FOREIGN KEY (quantity_uom)
        REFERENCES unit_of_measure(uom_code) ON DELETE RESTRICT,
    CONSTRAINT fk_record_recipient_gstr9 FOREIGN KEY (tenant_id, recipient_gstr9_return_id)
        REFERENCES tenant_gstin_annual_returns(tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT fk_record_reviewer_tenant FOREIGN KEY (tenant_id, reviewed_by)
        REFERENCES tenant_memberships(tenant_id, user_id) ON DELETE RESTRICT,
    CONSTRAINT fk_record_signoff_tenant FOREIGN KEY (tenant_id, signed_off_by)
        REFERENCES tenant_memberships(tenant_id, user_id) ON DELETE RESTRICT,
    CONSTRAINT fk_record_approver_tenant FOREIGN KEY (tenant_id, approved_by)
        REFERENCES tenant_memberships(tenant_id, user_id) ON DELETE RESTRICT,
    CONSTRAINT fk_record_boe_verifier_tenant FOREIGN KEY (tenant_id, boe_total_verified_by)
        REFERENCES tenant_memberships(tenant_id, user_id) ON DELETE RESTRICT,
    CONSTRAINT fk_record_gstr9_verifier_tenant FOREIGN KEY (tenant_id, recipient_gstr9_verified_by)
        REFERENCES tenant_memberships(tenant_id, user_id) ON DELETE RESTRICT,
    CONSTRAINT fk_record_disposal_verifier_tenant FOREIGN KEY (tenant_id, disposal_verified_by)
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
            approved_snapshot IS NOT NULL AND
            signed_off_by != approved_by AND
            approved_at >= signed_off_at AND
            approval_idempotency_key IS NOT NULL AND
            approval_request_hash IS NOT NULL
        )
    ),
    CONSTRAINT chk_approved_record_statutory_complete CHECK (
        processing_status != 'APPROVED' OR (
            taxability IS NOT NULL AND taxability != 'UNRESOLVED' AND
            liability_mechanism IS NOT NULL AND liability_mechanism != 'UNRESOLVED' AND
            supplier_status IS NOT NULL AND supplier_status != 'UNRESOLVED' AND
            supply_context IS NOT NULL AND supply_context != 'UNRESOLVED' AND
            tax_payment_route IS NOT NULL AND tax_payment_route != 'UNRESOLVED' AND
            taxable_value IS NOT NULL AND
            invoice_total IS NOT NULL AND
            -- Document-type specific mandatory identity & duty attributes
            (
                (record_category IN ('TAX_INVOICE', 'CREDIT_NOTE', 'DEBIT_NOTE') AND
                 supplier_gstin IS NOT NULL AND invoice_number IS NOT NULL AND
                 invoice_date IS NOT NULL AND place_of_supply IS NOT NULL)
                OR
                (record_category = 'BILL_OF_ENTRY' AND
                 port_code IS NOT NULL AND boe_number IS NOT NULL AND
                 boe_date IS NOT NULL AND assessable_value IS NOT NULL AND
                 basic_customs_duty IS NOT NULL AND
                 social_welfare_surcharge IS NOT NULL AND
                 customs_igst_taxable_base IS NOT NULL AND igst IS NOT NULL AND
                 total_customs_duty_payable IS NOT NULL AND
                 boe_total_semantic_type IS NOT NULL AND boe_total_semantic_type != 'UNKNOWN_OR_AMBIGUOUS' AND
                 boe_total_provenance_verified = TRUE AND
                 boe_total_candidate_id IS NOT NULL AND
                 boe_total_verified_by IS NOT NULL AND
                 source_document_version_id IS NOT NULL AND
                 (cgst IS NULL OR cgst = 0.00) AND (sgst IS NULL OR sgst = 0.00) AND (utgst IS NULL OR utgst = 0.00) AND
                 (is_warehoused_goods_sale = FALSE OR (
                     in_bond_transaction_value IS NOT NULL AND
                     allocation_method IS NOT NULL AND
                     (warehousing_clearance_type NOT IN ('EX_BOND_FULL', 'EX_BOND_PARTIAL') OR (
                         consignment_id IS NOT NULL AND
                         consignment_version_id IS NOT NULL AND
                         cleared_quantity IS NOT NULL AND cleared_quantity > 0.000000 AND
                         canonical_cleared_quantity IS NOT NULL AND canonical_cleared_quantity > 0.000000
                     ))
                 )))
                OR
                (record_category = 'RCM_SELF_INVOICE' AND
                 invoice_number IS NOT NULL AND invoice_date IS NOT NULL AND
                 liability_mechanism = 'REVERSE_CHARGE')
                OR
                (record_category = 'ISD_DISTRIBUTION' AND
                 supplier_gstin IS NOT NULL AND invoice_number IS NOT NULL AND
                 invoice_date IS NOT NULL)
            )
        )
    )
);

-- Provenance auto-invalidation (AUD-14-015). Any change to a decisive BoE total
-- input invalidates a prior verification unless the same UPDATE re-verifies it.
CREATE OR REPLACE FUNCTION trg_document_records_invalidate_provenance()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
BEGIN
    IF (NEW.invoice_total              IS DISTINCT FROM OLD.invoice_total
        OR NEW.boe_total_semantic_type IS DISTINCT FROM OLD.boe_total_semantic_type
        OR NEW.source_document_version_id IS DISTINCT FROM OLD.source_document_version_id
        OR NEW.total_customs_duty_payable IS DISTINCT FROM OLD.total_customs_duty_payable
        OR NEW.assessable_value        IS DISTINCT FROM OLD.assessable_value)
       AND NEW.boe_total_provenance_verified IS NOT DISTINCT FROM OLD.boe_total_provenance_verified THEN
        NEW.boe_total_provenance_verified := FALSE;
        NEW.boe_total_candidate_id := NULL;
        NEW.boe_total_verified_by := NULL;
        NEW.boe_total_verified_at := NULL;
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_document_records_invalidate_provenance
BEFORE UPDATE ON document_records
FOR EACH ROW EXECUTE FUNCTION trg_document_records_invalidate_provenance();

-- Idempotency key uniqueness: one approval decision per client request key (AUD-14-006)
CREATE UNIQUE INDEX uq_record_approval_idempotency
    ON document_records (tenant_id, approval_idempotency_key)
    WHERE approval_idempotency_key IS NOT NULL;

-- Fast lookup of live allocations by source record (diagnostics only; ledger is authoritative)
CREATE INDEX idx_record_consignment ON document_records (tenant_id, consignment_id)
    WHERE consignment_id IS NOT NULL;

-- Trigger to Enforce Four-Eyes Role Authorization, State Transitions, and Identity Binding on document_records (DATA-005 Hardened)
CREATE OR REPLACE FUNCTION trg_document_records_verify_four_eyes_authorization()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
DECLARE
    v_signoff_role VARCHAR(30);
    v_signoff_status VARCHAR(20);
    v_approver_role VARCHAR(30);
    v_approver_status VARCHAR(20);
    v_auth_user VARCHAR(64);
BEGIN
    v_auth_user := current_setting('app.authenticated_user_id', true);

    -- 1. Validate Sign-Off transition, role, and actor binding
    IF NEW.processing_status = 'SIGNED_OFF' THEN
        IF TG_OP = 'INSERT' THEN
            RAISE EXCEPTION 'Document record % cannot be inserted directly into SIGNED_OFF status.', NEW.id;
        END IF;

        IF OLD.processing_status NOT IN ('VALIDATED', 'NEEDS_REVIEW') THEN
            RAISE EXCEPTION 'Invalid status transition: Document record % can only transition to SIGNED_OFF from VALIDATED or NEEDS_REVIEW (current: %)',
                            NEW.id, OLD.processing_status;
        END IF;

        IF NEW.signed_off_by IS NULL OR NEW.signed_off_at IS NULL THEN
            RAISE EXCEPTION 'Document record % cannot transition to SIGNED_OFF without verified signed_off_by and signed_off_at.', NEW.id;
        END IF;

        IF v_auth_user IS NULL OR NEW.signed_off_by IS DISTINCT FROM v_auth_user THEN
            RAISE EXCEPTION 'Identity mismatch: signed_off_by % does not match authenticated session identity %',
                            NEW.signed_off_by, v_auth_user;
        END IF;

        SELECT role, status INTO v_signoff_role, v_signoff_status
        FROM tenant_memberships
        WHERE tenant_id = NEW.tenant_id AND user_id = NEW.signed_off_by;

        IF v_signoff_role IS NULL OR v_signoff_status != 'ACTIVE' OR
           v_signoff_role NOT IN ('REVIEWER', 'ACCOUNTANT', 'TENANT_ADMIN') THEN
            RAISE EXCEPTION 'Four-Eyes Violation: Sign-off user % in tenant % must be an ACTIVE member with REVIEWER, ACCOUNTANT, or TENANT_ADMIN role (found role: %, status: %).',
                            NEW.signed_off_by, NEW.tenant_id, v_signoff_role, v_signoff_status;
        END IF;
    END IF;

    -- 2. Validate Approval transition, role, actor binding, and sign-off immutability
    IF NEW.processing_status = 'APPROVED' THEN
        IF TG_OP = 'INSERT' THEN
            RAISE EXCEPTION 'Document record % cannot be inserted directly into APPROVED status.', NEW.id;
        END IF;

        IF OLD.processing_status != 'SIGNED_OFF' THEN
            RAISE EXCEPTION 'Invalid status transition: Document record % can only transition to APPROVED from SIGNED_OFF status (attempted from %)',
                            NEW.id, OLD.processing_status;
        END IF;

        IF NEW.approved_by IS NULL OR NEW.approved_at IS NULL THEN
            RAISE EXCEPTION 'Document record % cannot transition to APPROVED without verified approved_by and approved_at.', NEW.id;
        END IF;

        IF v_auth_user IS NULL OR NEW.approved_by IS DISTINCT FROM v_auth_user THEN
            RAISE EXCEPTION 'Identity mismatch: approved_by % does not match authenticated session identity %',
                            NEW.approved_by, v_auth_user;
        END IF;

        -- Strict immutability of sign-off identity and timestamp during approval
        IF NEW.signed_off_by IS DISTINCT FROM OLD.signed_off_by OR NEW.signed_off_at IS DISTINCT FROM OLD.signed_off_at THEN
            RAISE EXCEPTION 'Four-Eyes Tampering Violation: signed_off_by and signed_off_at cannot be altered during approval on record %', NEW.id;
        END IF;

        IF NEW.signed_off_by = NEW.approved_by THEN
            RAISE EXCEPTION 'Four-Eyes Separation Violation: Sign-off user % and Approver % cannot be the same individual on record %.',
                            NEW.signed_off_by, NEW.approved_by, NEW.id;
        END IF;

        IF NEW.approved_at < NEW.signed_off_at THEN
            RAISE EXCEPTION 'Chronological violation: approved_at (%) cannot precede signed_off_at (%) on record %',
                            NEW.approved_at, NEW.signed_off_at, NEW.id;
        END IF;

        SELECT role, status INTO v_approver_role, v_approver_status
        FROM tenant_memberships
        WHERE tenant_id = NEW.tenant_id AND user_id = NEW.approved_by;

        IF v_approver_role IS NULL OR v_approver_status != 'ACTIVE' OR
           v_approver_role NOT IN ('ACCOUNTANT', 'TENANT_ADMIN') THEN
            RAISE EXCEPTION 'Four-Eyes Violation: Approver user % in tenant % must be an ACTIVE member with ACCOUNTANT or TENANT_ADMIN role (found role: %, status: %).',
                            NEW.approved_by, NEW.tenant_id, v_approver_role, v_approver_status;
        END IF;
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_document_records_four_eyes_check
BEFORE INSERT OR UPDATE ON document_records
FOR EACH ROW EXECUTE FUNCTION trg_document_records_verify_four_eyes_authorization();

-- ============================================================================
-- Document-Type Validation Matrix & Child Line Verification (DATA-008 Hardened)
-- Verifies child line existence, confirms non-null tax values, reconciles individual
-- tax heads against mathematically bounded line rounding, and cross-checks arithmetic balance.
--
-- Document-Type Validation Matrix:
-- 1. TAX_INVOICE: Mandatory lines (>=1); line taxable, rate, taxes non-null/confirmed; zero tolerance on taxable;
--    per-head tax reconciliation bounded by line-count paise rounding (N * 0.005); opposite heads legally zero.
-- 2. CREDIT_NOTE: Mandatory lines (>=1); original invoice reference required; negative/positive adjustment validation.
-- 3. DEBIT_NOTE: Mandatory lines (>=1); original invoice reference required; tax upward adjustment validation.
-- 4. BILL_OF_ENTRY: Mandatory customs lines (>=1); port_code, boe_number, boe_date required; no domestic supplier GSTIN;
--    IGST + Cess only; CGST/SGST/UTGST strictly legally zero (0.00).
-- 5. RCM_SELF_INVOICE: Mandatory lines (>=1); recipient is tenant; supplier unregistered/URP; reverse charge flagged.
-- 6. ISD_DISTRIBUTION: No commercial HSN item lines. Distributes input service credit to recipient branch GSTINs
--    under Section 20 / Rule 39. Validated via distribution schedule; approved without document_record_lines.
--
-- Concurrency Lock Ordering & Deadlock Elimination:
-- - Parent update transaction exclusively locks parent row (UPDATE document_records).
-- - Child mutation triggers (trg_child_records_lock_and_verify_parent_approval) acquire FOR SHARE on parent row.
-- - Strict Parent -> Child lock acquisition direction mathematically eliminates deadlocks between approvals and child DML.
-- ============================================================================""")

    # 6. Child Line Validation & Bill of Entry Approval Validator
    op.execute(r"""
CREATE OR REPLACE FUNCTION trg_document_records_validate_child_lines_on_approval()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
DECLARE
    v_line_count INTEGER;
    v_n_cgst INTEGER;
    v_n_sgst INTEGER;
    v_n_utgst INTEGER;
    v_n_igst INTEGER;
    v_n_cess INTEGER;
    v_null_tax_count INTEGER;
    v_invalid_boe_tax INTEGER;
    v_sum_taxable NUMERIC(15, 2);
    v_sum_cgst NUMERIC(15, 2);
    v_sum_sgst NUMERIC(15, 2);
    v_sum_utgst NUMERIC(15, 2);
    v_sum_igst NUMERIC(15, 2);
    v_sum_cess NUMERIC(15, 2);
    v_calc_total NUMERIC(15, 2);
    v_g_cgst INTEGER;
    v_g_sgst INTEGER;
    v_g_utgst INTEGER;
    v_g_igst INTEGER;
    v_g_cess INTEGER;
    v_bound_cgst NUMERIC(15, 4);
    v_bound_sgst NUMERIC(15, 4);
    v_bound_utgst NUMERIC(15, 4);
    v_bound_igst NUMERIC(15, 4);
    v_bound_cess NUMERIC(15, 4);
    v_max_total_bound NUMERIC(15, 4);
    v_diff_cgst NUMERIC(15, 2);
    v_diff_sgst NUMERIC(15, 2);
    v_diff_utgst NUMERIC(15, 2);
    v_diff_igst NUMERIC(15, 2);
    v_diff_cess NUMERIC(15, 2);
    v_sws_base NUMERIC(15, 2);
    v_sec_3_8_baseline NUMERIC(15, 2);
    v_apportionment_ratio NUMERIC(15, 6);
    v_t_ex NUMERIC(15, 2);
    v_expected_igst_base NUMERIC(15, 2);
    v_expected_duty_payable NUMERIC(15, 2);
    v_non_creditable_duties NUMERIC(15, 2);
    v_expected_landed_cost NUMERIC(15, 2);
    v_unresolved_duty_count INTEGER;
    v_sale_count INTEGER;
    v_last_sale_count INTEGER;
    v_unverified_sale_count INTEGER;
    v_last_sale_inr NUMERIC(15, 2);
    v_last_sale_qty NUMERIC(15, 4);
    v_last_sale_uom VARCHAR(10);
    v_candidate_exists BOOLEAN;
    v_consignment_id UUID;
    v_into_qty NUMERIC(15, 4);
    v_prev_cleared_ledger NUMERIC(15, 4);
    v_consignment_status VARCHAR(20);
    v_missing_mandatory_duties TEXT[];
BEGIN
    -- Only validate when transitioning into APPROVED status
    IF NEW.processing_status = 'APPROVED' AND (TG_OP = 'INSERT' OR OLD.processing_status IS DISTINCT FROM 'APPROVED') THEN

        -- 1. ISD Distribution Validation (Excluded from commercial HSN line-item checking)
        IF NEW.record_category = 'ISD_DISTRIBUTION' THEN
            -- ISD documents distribute common input service credit to recipient units under Section 20 / Rule 39.
            -- They do not bill sales of goods/services and have no commercial HSN/SAC lines.
            IF NEW.supplier_gstin IS NULL OR NEW.invoice_number IS NULL OR NEW.invoice_date IS NULL OR NEW.invoice_total IS NULL THEN
                RAISE EXCEPTION 'ISD distribution validation failure: Record % requires supplier_gstin, invoice_number, invoice_date, and total distributed credit.', NEW.id;
            END IF;
            -- Approval is permitted without document_record_lines for ISD_DISTRIBUTION
            RETURN NEW;
        END IF;

        -- 2. Line-Backed Commercial Categories: TAX_INVOICE, CREDIT_NOTE, DEBIT_NOTE, BILL_OF_ENTRY, RCM_SELF_INVOICE
        IF NEW.record_category IN ('TAX_INVOICE', 'CREDIT_NOTE', 'DEBIT_NOTE', 'BILL_OF_ENTRY', 'RCM_SELF_INVOICE') THEN

            -- Query child lines
            SELECT
                COUNT(*),
                -- Applicable line counts (N_h) for line rounding bound derivation (BUG-12-001 Hardened)
                COUNT(*) FILTER (WHERE cgst IS NOT NULL AND (cgst != 0.00 OR (tax_rate > 0.00 AND (igst IS NULL OR igst = 0.00)))),
                COUNT(*) FILTER (WHERE sgst IS NOT NULL AND (sgst != 0.00 OR (tax_rate > 0.00 AND (igst IS NULL OR igst = 0.00)))),
                COUNT(*) FILTER (WHERE utgst IS NOT NULL AND (utgst != 0.00 OR (tax_rate > 0.00 AND (igst IS NULL OR igst = 0.00)))),
                COUNT(*) FILTER (WHERE igst IS NOT NULL AND (igst != 0.00 OR (tax_rate > 0.00 AND (cgst IS NULL OR cgst = 0.00) AND (sgst IS NULL OR sgst = 0.00) AND (utgst IS NULL OR utgst = 0.00)))),
                COUNT(*) FILTER (WHERE cess IS NOT NULL AND (cess != 0.00 OR EXISTS (
                    SELECT 1 FROM public.document_line_tax_components ltc
                    WHERE ltc.tenant_id = document_record_lines.tenant_id
                      AND ltc.record_id = document_record_lines.record_id
                      AND ltc.line_number = document_record_lines.line_number
                      AND ltc.component_type = 'CESS'
                      AND (ltc.confirmed_amount != 0.00 OR ltc.tax_rate > 0.00)
                ))),
                COUNT(*) FILTER (WHERE taxable_value IS NULL OR tax_rate IS NULL OR
                                       cgst IS NULL OR sgst IS NULL OR utgst IS NULL OR igst IS NULL OR cess IS NULL),
                COUNT(*) FILTER (WHERE NEW.record_category = 'BILL_OF_ENTRY' AND
                                       ((cgst IS NOT NULL AND cgst != 0.00) OR
                                        (sgst IS NOT NULL AND sgst != 0.00) OR
                                        (utgst IS NOT NULL AND utgst != 0.00))),
                COALESCE(SUM(taxable_value), 0.00),
                COALESCE(SUM(cgst), 0.00),
                COALESCE(SUM(sgst), 0.00),
                COALESCE(SUM(utgst), 0.00),
                COALESCE(SUM(igst), 0.00),
                COALESCE(SUM(cess), 0.00)
            INTO v_line_count,
                 v_n_cgst, v_n_sgst, v_n_utgst, v_n_igst, v_n_cess,
                 v_null_tax_count, v_invalid_boe_tax,
                 v_sum_taxable, v_sum_cgst, v_sum_sgst, v_sum_utgst, v_sum_igst, v_sum_cess
            FROM public.document_record_lines
            WHERE tenant_id = NEW.tenant_id AND record_id = NEW.id;

            -- Line Existence Check
            IF v_line_count = 0 THEN
                RAISE EXCEPTION 'Line item validation failure: Record % of category % requires at least one child line item before approval (DATA-008).',
                                NEW.id, NEW.record_category;
            END IF;

            -- Unresolved NULL Tax Head Check (In draft extractions, NULLs are preserved for review; approval requires resolution)
            IF v_null_tax_count > 0 THEN
                RAISE EXCEPTION 'Line item validation failure: Record % has % line(s) with unresolved NULL tax heads. All line-item taxes must be confirmed or verified zero prior to approval.',
                                NEW.id, v_null_tax_count;
            END IF;

            -- Bill of Entry Inapplicable Tax Heads Check (Customs imports only attract IGST + Cess; CGST/SGST/UTGST are legally zero)
            IF v_invalid_boe_tax > 0 THEN
                RAISE EXCEPTION 'Bill of Entry validation failure: Record % has line items charging CGST, SGST, or UTGST. Imports under Customs law only attract IGST and GST Compensation Cess.',
                                NEW.id;
            END IF;

            -- Exact Taxable Value Reconciliation (Zero Tolerance: Header Taxable must equal Sum of Line Taxable)
            IF NEW.taxable_value IS NOT NULL AND (NEW.taxable_value - v_sum_taxable) != 0.00 THEN
                RAISE EXCEPTION 'Reconciliation discrepancy on taxable value: header % vs line sum % (diff: %). Taxable value must match exactly with zero tolerance.',
                                NEW.taxable_value, v_sum_taxable, (NEW.taxable_value - v_sum_taxable);
            END IF;

            -- Query distinct active tax rate groups per tax head for multi-rate rounding bound derivation (BUG-12-001 Hardened)
            SELECT
                COUNT(DISTINCT tax_rate) FILTER (WHERE cgst IS NOT NULL AND (cgst != 0.00 OR (tax_rate > 0.00 AND (igst IS NULL OR igst = 0.00)))),
                COUNT(DISTINCT tax_rate) FILTER (WHERE sgst IS NOT NULL AND (sgst != 0.00 OR (tax_rate > 0.00 AND (igst IS NULL OR igst = 0.00)))),
                COUNT(DISTINCT tax_rate) FILTER (WHERE utgst IS NOT NULL AND (utgst != 0.00 OR (tax_rate > 0.00 AND (igst IS NULL OR igst = 0.00)))),
                COUNT(DISTINCT tax_rate) FILTER (WHERE igst IS NOT NULL AND (igst != 0.00 OR (tax_rate > 0.00 AND (cgst IS NULL OR cgst = 0.00) AND (sgst IS NULL OR sgst = 0.00) AND (utgst IS NULL OR utgst = 0.00)))),
                COUNT(DISTINCT tax_rate) FILTER (WHERE cess IS NOT NULL AND (cess != 0.00 OR EXISTS (
                    SELECT 1 FROM public.document_line_tax_components ltc
                    WHERE ltc.tenant_id = document_record_lines.tenant_id
                      AND ltc.record_id = document_record_lines.record_id
                      AND ltc.line_number = document_record_lines.line_number
                      AND ltc.component_type = 'CESS'
                      AND (ltc.confirmed_amount != 0.00 OR ltc.tax_rate > 0.00)
                )))
            INTO v_g_cgst, v_g_sgst, v_g_utgst, v_g_igst, v_g_cess
            FROM public.document_record_lines
            WHERE tenant_id = NEW.tenant_id AND record_id = NEW.id;

            -- Multi-rate per-tax-head rounding theoretical bounds: (N_h + G_h) * 0.005 (BUG-12-001 Hardened)
            -- Inactive heads (N_h = 0) receive strictly zero tolerance (0.00)
            v_bound_cgst := CASE WHEN v_n_cgst > 0 THEN (v_n_cgst + GREATEST(v_g_cgst, 1))::NUMERIC * 0.005 ELSE 0.00 END;
            v_bound_sgst := CASE WHEN v_n_sgst > 0 THEN (v_n_sgst + GREATEST(v_g_sgst, 1))::NUMERIC * 0.005 ELSE 0.00 END;
            v_bound_utgst := CASE WHEN v_n_utgst > 0 THEN (v_n_utgst + GREATEST(v_g_utgst, 1))::NUMERIC * 0.005 ELSE 0.00 END;
            v_bound_igst := CASE WHEN v_n_igst > 0 THEN (v_n_igst + GREATEST(v_g_igst, 1))::NUMERIC * 0.005 ELSE 0.00 END;
            v_bound_cess := CASE WHEN v_n_cess > 0 THEN (v_n_cess + GREATEST(v_g_cess, 1))::NUMERIC * 0.005 ELSE 0.00 END;

            -- Independent Per-Head Tax Reconciliation
            v_diff_cgst := abs(COALESCE(NEW.cgst, 0.00) - v_sum_cgst);
            IF v_diff_cgst > 0.00 THEN
                IF v_diff_cgst > v_bound_cgst THEN
                    RAISE EXCEPTION 'Unexplained tax discrepancy on CGST: header % vs line sum % (diff: % exceeds theoretical rounding bound ±% for % applicable line(s) across % rate group(s)) on record %',
                                    NEW.cgst, v_sum_cgst, v_diff_cgst, v_bound_cgst, v_n_cgst, v_g_cgst, NEW.id;
                END IF;
            END IF;

            v_diff_sgst := abs(COALESCE(NEW.sgst, 0.00) - v_sum_sgst);
            IF v_diff_sgst > 0.00 THEN
                IF v_diff_sgst > v_bound_sgst THEN
                    RAISE EXCEPTION 'Unexplained tax discrepancy on SGST: header % vs line sum % (diff: % exceeds theoretical rounding bound ±% for % applicable line(s) across % rate group(s)) on record %',
                                    NEW.sgst, v_sum_sgst, v_diff_sgst, v_bound_sgst, v_n_sgst, v_g_sgst, NEW.id;
                END IF;
            END IF;

            v_diff_utgst := abs(COALESCE(NEW.utgst, 0.00) - v_sum_utgst);
            IF v_diff_utgst > 0.00 THEN
                IF v_diff_utgst > v_bound_utgst THEN
                    RAISE EXCEPTION 'Unexplained tax discrepancy on UTGST: header % vs line sum % (diff: % exceeds theoretical rounding bound ±% for % applicable line(s) across % rate group(s)) on record %',
                                    NEW.utgst, v_sum_utgst, v_diff_utgst, v_bound_utgst, v_n_utgst, v_g_utgst, NEW.id;
                END IF;
            END IF;

            v_diff_igst := abs(COALESCE(NEW.igst, 0.00) - v_sum_igst);
            IF v_diff_igst > 0.00 THEN
                IF v_diff_igst > v_bound_igst THEN
                    RAISE EXCEPTION 'Unexplained tax discrepancy on IGST: header % vs line sum % (diff: % exceeds theoretical rounding bound ±% for % applicable line(s) across % rate group(s)) on record %',
                                    NEW.igst, v_sum_igst, v_diff_igst, v_bound_igst, v_n_igst, v_g_igst, NEW.id;
                END IF;
            END IF;

            v_diff_cess := abs(COALESCE(NEW.cess, 0.00) - v_sum_cess);
            IF v_diff_cess > 0.00 THEN
                IF v_diff_cess > v_bound_cess THEN
                    RAISE EXCEPTION 'Unexplained tax discrepancy on CESS: header % vs line sum % (diff: % exceeds theoretical rounding bound ±% for % applicable line(s) across % rate group(s)) on record %',
                                    NEW.cess, v_sum_cess, v_diff_cess, v_bound_cess, v_n_cess, v_g_cess, NEW.id;
                END IF;
            END IF;

                        -- Customs Bill of Entry Statutory Valuation & Duty Cross-Check
            -- Delegated to fn_validate_customs_boe_approval (defined immediately after this function).
            -- AUD-14-001: this branch is reachable only through the attached approval trigger
            -- trg_document_records_validate_child_lines_on_approval (BEFORE UPDATE OF processing_status).
            IF NEW.record_category = 'BILL_OF_ENTRY' THEN
                PERFORM fn_validate_customs_boe_approval(NEW, v_sum_igst, v_sum_cess);
            END IF;
        END IF;

    END IF;

    RETURN NEW;
END;
$$;

-- ============================================================================
-- Customs Bill of Entry Approval Validator (AUD-14-001 / 004 / 005 / 006 / 007 /
-- 008 / 010 / 011 / 013 / 014 / 017 / 018 / 019 / 020 / 022 / 023)
-- SECURITY INVOKER: executes with the invoking role's privileges. It may read
-- reference and evidence tables but it may NOT write the ledger directly; the
-- single write path is fn_ledger_append_clearance (SECURITY DEFINER).
-- ============================================================================

CREATE OR REPLACE FUNCTION fn_convert_quantity(
    p_quantity NUMERIC,
    p_from_uom VARCHAR,
    p_to_uom VARCHAR
) RETURNS NUMERIC
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
DECLARE
    v_from_dim VARCHAR(10);
    v_to_dim   VARCHAR(10);
    v_from_factor NUMERIC(18, 6);
    v_to_factor   NUMERIC(18, 6);
BEGIN
    IF p_quantity IS NULL OR p_from_uom IS NULL OR p_to_uom IS NULL THEN
        RAISE EXCEPTION 'GS005_REVIEW_REQUIRED: quantity conversion requires non-null quantity and both units'
            USING ERRCODE = 'P0001';
    END IF;

    IF p_from_uom = p_to_uom THEN
        RETURN p_quantity;
    END IF;

    SELECT dimension, factor_to_canonical INTO v_from_dim, v_from_factor
    FROM unit_of_measure WHERE uom_code = p_from_uom;
    SELECT dimension, factor_to_canonical INTO v_to_dim, v_to_factor
    FROM unit_of_measure WHERE uom_code = p_to_uom;

    IF v_from_dim IS NULL OR v_to_dim IS NULL OR v_from_dim <> v_to_dim THEN
        RAISE EXCEPTION 'GS005_REVIEW_REQUIRED: unsupported unit conversion % -> %', p_from_uom, p_to_uom
            USING ERRCODE = 'P0001';
    END IF;

    RETURN round((p_quantity * v_from_factor) / v_to_factor, 6);
END;
$$;

-- Evidence-backed applicability resolver. Returns one row per registered duty code
-- that is relevant to a Bill of Entry. An applicability decision whose governing
-- rule is not legally verified is returned as LEGAL_VERIFICATION_PENDING.
CREATE OR REPLACE FUNCTION fn_resolve_customs_duty_applicability(
    p_tenant_id VARCHAR,
    p_hsn VARCHAR,
    p_on_date DATE
) RETURNS TABLE (
    duty_code VARCHAR(40),
    applicability VARCHAR(30),
    rule_version_id UUID,
    verification_status VARCHAR(30)
)
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
BEGIN
    RETURN QUERY
    SELECT
        r.duty_code,
        COALESCE(a.applicability, 'UNRESOLVED')::VARCHAR(30) AS applicability,
        a.rule_version_id,
        COALESCE(rv.verification_status, 'UNRESOLVED')::VARCHAR(30) AS verification_status
    FROM duty_head_registry r
    LEFT JOIN LATERAL (
        SELECT ca.applicability, ca.rule_version_id
        FROM customs_duty_applicability ca
        WHERE ca.tenant_id = p_tenant_id
          AND ca.duty_code = r.duty_code
          AND COALESCE(p_hsn, '') LIKE ca.hsn_prefix || '%'
          AND ca.effective_from <= p_on_date
          AND (ca.effective_to IS NULL OR ca.effective_to >= p_on_date)
        ORDER BY char_length(ca.hsn_prefix) DESC, ca.effective_from DESC
        LIMIT 1
    ) a ON TRUE
    LEFT JOIN duty_head_rule_versions rv
      ON rv.id = a.rule_version_id
     AND rv.tenant_id = p_tenant_id
    WHERE r.duty_code IN (
        'BASIC_CUSTOMS_DUTY', 'SOCIAL_WELFARE_SURCHARGE', 'AGRICULTURE_INFRA_CESS',
        'ANTI_DUMPING_DUTY', 'SAFEGUARD_DUTY', 'COUNTERVAILING_DUTY',
        'NATIONAL_CALAMITY_CONTINGENT_DUTY', 'IGST', 'GST_COMPENSATION_CESS'
    );
END;
$$;

CREATE OR REPLACE FUNCTION fn_validate_customs_boe_approval(
    p_rec public.document_records,
    p_sum_igst NUMERIC,
    p_sum_cess NUMERIC
) RETURNS void
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
DECLARE
    v_duty            TEXT;
    v_hsn             VARCHAR(10);
    v_app             RECORD;
    v_unresolved      TEXT[] := '{}';
    v_missing         TEXT[] := '{}';
    v_bad_codes       TEXT[];
    v_sws_components  TEXT[];
    v_sws_status      VARCHAR(30);
    v_sws_basis       VARCHAR(20);
    v_sws_rate        NUMERIC(12, 6);
    v_sws_app         VARCHAR(30);
    v_sws_rule_version_id UUID;
    v_sws_base        NUMERIC(15, 2);
    v_sws_expected    NUMERIC(15, 2);
    v_base_comp       TEXT;
    v_base_amount     NUMERIC(15, 2);
    v_v8              NUMERIC(15, 2);
    v_cons_v8         NUMERIC(15, 2);
    v_apportioned     NUMERIC(15, 2);
    v_ratio           NUMERIC(15, 6);
    v_expected_base   NUMERIC(15, 2);
    v_expected_duty   NUMERIC(15, 2);
    v_landed          NUMERIC(15, 2);
    v_noncred         NUMERIC(15, 2);
    v_consignment     RECORD;
    v_version         RECORD;
    v_sale            RECORD;
    v_into_qty        NUMERIC(18, 6);
    v_into_uom        VARCHAR(10);
    v_cleared_eff     NUMERIC(18, 6);
    v_sale_consumed   NUMERIC(18, 6);
    v_sale_remaining  NUMERIC(18, 6);
    v_total_sold      NUMERIC(18, 6);
    v_qty             NUMERIC(18, 6);
    v_t_ex            NUMERIC(15, 2);
    v_tolerance       NUMERIC(15, 2) := 0.01;
    v_ok              BOOLEAN;
BEGIN
    -- 0. Clearance-type consistency (defence in depth; the DDL constraint is primary).
    IF p_rec.warehousing_clearance_type IN ('EX_BOND_FULL', 'EX_BOND_PARTIAL')
       AND (p_rec.is_warehoused_goods_sale IS NOT TRUE OR p_rec.consignment_id IS NULL) THEN
        RAISE EXCEPTION 'GS001_VALIDATION_FAILURE: ex-bond clearance % requires is_warehoused_goods_sale = TRUE and consignment_id',
            p_rec.id USING ERRCODE = 'P0001';
    END IF;

    -- 1. Unsupported statutory levy policy (AUD-14-005).
    IF p_rec.other_statutory_customs_levies IS NOT NULL
       AND p_rec.other_statutory_customs_levies <> 0.00 THEN
        RAISE EXCEPTION 'GS001_UNSUPPORTED_LEVY: BoE % declares other_statutory_customs_levies = % which Phase 1A does not support',
            p_rec.id, p_rec.other_statutory_customs_levies USING ERRCODE = 'P0001';
    END IF;

    -- 2. Registry membership of every recorded component (AUD-14-002).
    SELECT array_agg(tc.component_type ORDER BY tc.component_type)
    INTO v_bad_codes
    FROM document_record_tax_components tc
    WHERE tc.tenant_id = p_rec.tenant_id AND tc.record_id = p_rec.id
      AND NOT EXISTS (SELECT 1 FROM duty_head_registry r WHERE r.duty_code = tc.component_type);

    IF v_bad_codes IS NOT NULL AND array_length(v_bad_codes, 1) > 0 THEN
        RAISE EXCEPTION 'GS001_VALIDATION_FAILURE: BoE % has unregistered duty codes: %',
            p_rec.id, array_to_string(v_bad_codes, ', ') USING ERRCODE = 'P0001';
    END IF;

    -- 3. Applicability resolution (AUD-14-013 / AUD-14-014).
    SELECT l.hsn_sac INTO v_hsn
    FROM document_record_lines l
    WHERE l.tenant_id = p_rec.tenant_id AND l.record_id = p_rec.id
    ORDER BY l.line_number
    LIMIT 1;

    -- 3a. Statutory gate (AUD-15-004 / AUD-15-022). A duty head may only produce an
    --     approved amount when BOTH conditions hold:
    --       (a) the resolved governing rule version is VERIFIED_APPLICABLE, and
    --       (b) the tenant aggregate for that duty head is VERIFIED_APPLICABLE.
    --     Internal static review (STATICALLY_REVIEWED) and every lesser state are
    --     insufficient. A missing aggregate row counts as UNRESOLVED (fail-closed).
    FOR v_app IN
        SELECT * FROM fn_resolve_customs_duty_applicability(
            p_rec.tenant_id, v_hsn, COALESCE(p_rec.boe_date, CURRENT_DATE))
    LOOP
        IF v_app.applicability <> 'NOT_APPLICABLE'
           AND (v_app.verification_status IS DISTINCT FROM 'VERIFIED_APPLICABLE'
                OR (SELECT st.aggregate_state
                    FROM duty_head_tenant_legal_state st
                    WHERE st.tenant_id = p_rec.tenant_id
                      AND st.duty_code = v_app.duty_code)
                   IS DISTINCT FROM 'VERIFIED_APPLICABLE') THEN
            v_unresolved := array_append(v_unresolved, v_app.duty_code);
        END IF;
    END LOOP;

    IF array_length(v_unresolved, 1) > 0 THEN
        -- Deliberate fail-closed behaviour: an unverified statutory rule may not produce an approved amount.
        RAISE EXCEPTION 'GS004_LEGAL_APPLICABILITY_UNRESOLVED: governing rule not legally verified for duty head(s): % on BoE %',
            array_to_string(v_unresolved, ', '), p_rec.id USING ERRCODE = 'P0001';
    END IF;

    -- 4. Mandatory component presence (AUD-14-005).
    FOREACH v_duty IN ARRAY ARRAY['BASIC_CUSTOMS_DUTY', 'SOCIAL_WELFARE_SURCHARGE', 'IGST']::TEXT[]
    LOOP
        IF NOT EXISTS (
            SELECT 1 FROM document_record_tax_components tc
            WHERE tc.tenant_id = p_rec.tenant_id AND tc.record_id = p_rec.id
              AND tc.component_type = v_duty
              AND tc.status IN ('CONFIRMED_NON_ZERO', 'VERIFIED_ZERO', 'NOT_APPLICABLE', 'ROUNDED_TO_ZERO')
        ) THEN
            v_missing := array_append(v_missing, v_duty);
        END IF;
    END LOOP;

    IF array_length(v_missing, 1) > 0 THEN
        RAISE EXCEPTION 'GS001_VALIDATION_FAILURE: BoE % missing confirmed mandatory component(s): %',
            p_rec.id, array_to_string(v_missing, ', ') USING ERRCODE = 'P0001';
    END IF;

    -- 5. No component may remain unverified.
    IF EXISTS (
        SELECT 1 FROM document_record_tax_components tc
        WHERE tc.tenant_id = p_rec.tenant_id AND tc.record_id = p_rec.id
          AND tc.status IN ('MISSING_UNVERIFIED', 'EXTRACTED', 'UNRESOLVED')
    ) THEN
        RAISE EXCEPTION 'GS001_VALIDATION_FAILURE: BoE % has duty components in an unverified state',
            p_rec.id USING ERRCODE = 'P0001';
    END IF;

    -- 6. Null-safe header/component reconciliation (AUD-14-020).
    IF EXISTS (
        SELECT 1
        FROM (VALUES
            ('BASIC_CUSTOMS_DUTY', p_rec.basic_customs_duty),
            ('SOCIAL_WELFARE_SURCHARGE', p_rec.social_welfare_surcharge),
            ('IGST', p_rec.igst)
        ) AS m(code, header_amount)
        WHERE NOT EXISTS (
            SELECT 1 FROM document_record_tax_components tc
            WHERE tc.tenant_id = p_rec.tenant_id AND tc.record_id = p_rec.id
              AND tc.component_type = m.code
              AND tc.confirmed_amount IS NOT NULL
              AND m.header_amount IS NOT NULL
              AND abs(tc.confirmed_amount - m.header_amount) <= v_tolerance
        )
    ) THEN
        RAISE EXCEPTION 'GS001_VALIDATION_FAILURE: BoE % mandatory component does not reconcile with its header field (NULL is a failure)',
            p_rec.id USING ERRCODE = 'P0001';
    END IF;

    -- 7. Optional typed duties must reconcile when the header is non-zero.
    IF EXISTS (
        SELECT 1 FROM (VALUES
            ('AGRICULTURE_INFRA_CESS', p_rec.agriculture_infra_cess),
            ('ANTI_DUMPING_DUTY',      p_rec.anti_dumping_duty),
            ('SAFEGUARD_DUTY',         p_rec.safeguard_duty),
            ('COUNTERVAILING_DUTY',    p_rec.countervailing_duty),
            ('NATIONAL_CALAMITY_CONTINGENT_DUTY', p_rec.national_calamity_contingent_duty),
            ('GST_COMPENSATION_CESS',  p_rec.customs_compensation_cess)
        ) AS h(code, amount)
        WHERE h.amount IS NOT NULL AND h.amount <> 0.00
          AND NOT EXISTS (
              SELECT 1 FROM document_record_tax_components tc
              WHERE tc.tenant_id = p_rec.tenant_id AND tc.record_id = p_rec.id
                AND tc.component_type = h.code
                AND tc.status = 'CONFIRMED_NON_ZERO'
                AND abs(tc.confirmed_amount - h.amount) <= v_tolerance
          )
    ) THEN
        RAISE EXCEPTION 'GS001_VALIDATION_FAILURE: BoE % has a non-zero typed duty without a matching confirmed component',
            p_rec.id USING ERRCODE = 'P0001';
    END IF;

    -- 8. SWS computed from the resolved rule version (AUD-15-006).
    --    Rate, basis and base components come only from registry data. There is
    --    no hardcoded percentage, no implicit default and no interpretation of
    --    an unsupported rate basis.
    --    The applicability row is resolved through the same HSN/date resolver
    --    used by the statutory gate, so the SWS branch and the gate can never
    --    disagree about which rule is effective.
    --    A base_components entry is either a duty code recorded in
    --    document_record_tax_components or the sentinel 'ASSESSABLE_VALUE',
    --    which maps to document_records.assessable_value.
    SELECT r.applicability, r.rule_version_id
    INTO v_sws_app, v_sws_rule_version_id
    FROM fn_resolve_customs_duty_applicability(
        p_rec.tenant_id, v_hsn, COALESCE(p_rec.boe_date, CURRENT_DATE)) r
    WHERE r.duty_code = 'SOCIAL_WELFARE_SURCHARGE';

    IF v_sws_rule_version_id IS NOT NULL THEN
        SELECT rv.verification_status, rv.rate_basis, rv.rate_value, rv.base_components
        INTO v_sws_status, v_sws_basis, v_sws_rate, v_sws_components
        FROM duty_head_rule_versions rv
        WHERE rv.tenant_id = p_rec.tenant_id AND rv.id = v_sws_rule_version_id;
    END IF;

    IF v_sws_rule_version_id IS NULL THEN
        -- No rule at all: the only admissible record is one that asserts SWS
        -- does not apply. Anything else is unresolved, not zero.
        IF NOT EXISTS (
            SELECT 1 FROM document_record_tax_components tc
            WHERE tc.tenant_id = p_rec.tenant_id AND tc.record_id = p_rec.id
              AND tc.component_type = 'SOCIAL_WELFARE_SURCHARGE'
              AND tc.status = 'NOT_APPLICABLE'
        ) THEN
            RAISE EXCEPTION 'GS004_LEGAL_APPLICABILITY_UNRESOLVED: SWS rule not resolved for HSN/date on BoE %',
                p_rec.id USING ERRCODE = 'P0001';
        END IF;
    ELSIF v_sws_app IN ('NOT_APPLICABLE', 'EXEMPT_BY_NOTIFICATION') THEN
        IF p_rec.social_welfare_surcharge IS NOT NULL
           AND p_rec.social_welfare_surcharge <> 0.00 THEN
            RAISE EXCEPTION 'GS001_VALIDATION_FAILURE: SWS amount is recorded although the resolved rule says NOT_APPLICABLE on BoE %',
                p_rec.id USING ERRCODE = 'P0001';
        END IF;
        IF NOT EXISTS (
            SELECT 1 FROM document_record_tax_components tc
            WHERE tc.tenant_id = p_rec.tenant_id AND tc.record_id = p_rec.id
              AND tc.component_type = 'SOCIAL_WELFARE_SURCHARGE'
              AND tc.status IN ('NOT_APPLICABLE', 'VERIFIED_ZERO', 'ROUNDED_TO_ZERO')
        ) THEN
            RAISE EXCEPTION 'GS001_VALIDATION_FAILURE: SWS component contradicts a NOT_APPLICABLE rule on BoE %',
                p_rec.id USING ERRCODE = 'P0001';
        END IF;
    ELSE
        IF v_sws_app NOT IN ('APPLICABLE', 'VERIFIED_ZERO') THEN
            RAISE EXCEPTION 'GS004_LEGAL_APPLICABILITY_UNRESOLVED: SWS applicability % is not a computable state on BoE %',
                v_sws_app, p_rec.id USING ERRCODE = 'P0001';
        END IF;
        IF v_sws_app = 'VERIFIED_ZERO' AND v_sws_rate IS DISTINCT FROM 0 THEN
            RAISE EXCEPTION 'GS004_LEGAL_APPLICABILITY_UNRESOLVED: SWS applicability is VERIFIED_ZERO but the rule rate is % on BoE %',
                v_sws_rate, p_rec.id USING ERRCODE = 'P0001';
        END IF;
        IF v_sws_status <> 'VERIFIED_APPLICABLE' THEN
            RAISE EXCEPTION 'GS004_LEGAL_APPLICABILITY_UNRESOLVED: SWS governing rule is % on BoE %',
                v_sws_status, p_rec.id USING ERRCODE = 'P0001';
        END IF;
        IF v_sws_basis <> 'AD_VALOREM' OR v_sws_rate IS NULL THEN
            RAISE EXCEPTION 'GS004_LEGAL_APPLICABILITY_UNRESOLVED: SWS rate basis %/rate % is unsupported; no arithmetic is inferred on BoE %',
                v_sws_basis, v_sws_rate, p_rec.id USING ERRCODE = 'P0001';
        END IF;
        IF v_sws_components IS NULL OR cardinality(v_sws_components) = 0 THEN
            RAISE EXCEPTION 'GS004_LEGAL_APPLICABILITY_UNRESOLVED: SWS rule declares no base components on BoE %',
                p_rec.id USING ERRCODE = 'P0001';
        END IF;

        v_sws_base := 0.00;
        FOREACH v_base_comp IN ARRAY v_sws_components LOOP
            IF v_base_comp = 'ASSESSABLE_VALUE' THEN
                IF p_rec.assessable_value IS NULL THEN
                    RAISE EXCEPTION 'GS004_LEGAL_APPLICABILITY_UNRESOLVED: SWS base component ASSESSABLE_VALUE is null on BoE %',
                        p_rec.id USING ERRCODE = 'P0001';
                END IF;
                v_sws_base := v_sws_base + p_rec.assessable_value;
            ELSE
                v_base_amount := NULL;
                SELECT tc.confirmed_amount INTO v_base_amount
                FROM document_record_tax_components tc
                WHERE tc.tenant_id = p_rec.tenant_id AND tc.record_id = p_rec.id
                  AND tc.component_type = v_base_comp
                  AND tc.status = 'CONFIRMED_NON_ZERO';
                IF v_base_amount IS NULL THEN
                    IF EXISTS (
                        SELECT 1 FROM document_record_tax_components tc
                        WHERE tc.tenant_id = p_rec.tenant_id AND tc.record_id = p_rec.id
                          AND tc.component_type = v_base_comp
                          AND tc.status IN ('VERIFIED_ZERO', 'ROUNDED_TO_ZERO')
                    ) THEN
                        v_base_amount := 0.00;
                    ELSE
                        RAISE EXCEPTION 'GS004_LEGAL_APPLICABILITY_UNRESOLVED: SWS base component % is missing or unconfirmed on BoE %',
                            v_base_comp, p_rec.id USING ERRCODE = 'P0001';
                    END IF;
                END IF;
                v_sws_base := v_sws_base + v_base_amount;
            END IF;
        END LOOP;

        v_sws_expected := round(v_sws_base * v_sws_rate / 100, 2);

        IF p_rec.social_welfare_surcharge IS NULL
           OR abs(p_rec.social_welfare_surcharge - v_sws_expected) > v_tolerance THEN
            RAISE EXCEPTION 'GS001_VALIDATION_FAILURE: SWS header % does not equal rule-computed % (base %, rate %) on BoE %',
                p_rec.social_welfare_surcharge, v_sws_expected, v_sws_base, v_sws_rate, p_rec.id USING ERRCODE = 'P0001';
        END IF;
        IF NOT EXISTS (
            SELECT 1 FROM document_record_tax_components tc
            WHERE tc.tenant_id = p_rec.tenant_id AND tc.record_id = p_rec.id
              AND tc.component_type = 'SOCIAL_WELFARE_SURCHARGE'
              AND tc.confirmed_amount = p_rec.social_welfare_surcharge
        ) THEN
            RAISE EXCEPTION 'GS001_VALIDATION_FAILURE: SWS component/header mismatch on BoE %',
                p_rec.id USING ERRCODE = 'P0001';
        END IF;
    END IF;

    -- 9. Section 3(8) clearance-level baseline (excludes IGST and GST cess).
    v_v8 := COALESCE(p_rec.assessable_value, 0.00)
          + COALESCE(p_rec.basic_customs_duty, 0.00)
          + COALESCE(p_rec.agriculture_infra_cess, 0.00)
          + COALESCE(p_rec.anti_dumping_duty, 0.00)
          + COALESCE(p_rec.safeguard_duty, 0.00)
          + COALESCE(p_rec.countervailing_duty, 0.00)
          + COALESCE(p_rec.social_welfare_surcharge, 0.00)
          + COALESCE(p_rec.national_calamity_contingent_duty, 0.00);

    -- 10. Independent line-sum check (zero tolerance).
    IF p_rec.assessable_value IS NOT NULL AND (
        SELECT COALESCE(SUM(taxable_value), 0.00) FROM document_record_lines
        WHERE tenant_id = p_rec.tenant_id AND record_id = p_rec.id
    ) <> p_rec.assessable_value THEN
        RAISE EXCEPTION 'GS001_VALIDATION_FAILURE: assessable_value % does not equal line sum on BoE %',
            p_rec.assessable_value, p_rec.id USING ERRCODE = 'P0001';
    END IF;

    -- 11. Ex-bond branch: serialized lock, ceiling, sale attribution, ledger write.
    --     The approval path reads the cumulative ceiling, so it must take the same
    --     advisory lock as fn_ledger_append_clearance before that read (AUD-15-002).
    IF p_rec.is_warehoused_goods_sale THEN
        IF p_rec.consignment_id IS NULL THEN
            RAISE EXCEPTION 'GS001_VALIDATION_FAILURE: ex-bond BoE % has no consignment', p_rec.id
                USING ERRCODE = 'P0001';
        END IF;
        PERFORM fn_assert_ledger_transaction_context();
        PERFORM pg_advisory_xact_lock(fn_ledger_lock_key(p_rec.tenant_id, p_rec.consignment_id));

        SELECT c.*
        INTO v_consignment
        FROM customs_bonded_consignments c
        WHERE c.tenant_id = p_rec.tenant_id AND c.id = p_rec.consignment_id;

        IF v_consignment.id IS NULL THEN
            RAISE EXCEPTION 'GS001_VALIDATION_FAILURE: consignment % not found for BoE %',
                p_rec.consignment_id, p_rec.id USING ERRCODE = 'P0001';
        END IF;

        SELECT * INTO v_version
        FROM customs_bonded_consignment_versions v
        WHERE v.tenant_id = p_rec.tenant_id
          AND v.id = p_rec.consignment_version_id
          AND v.consignment_id = p_rec.consignment_id;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'GS001_VALIDATION_FAILURE: consignment version % not found on BoE %',
                p_rec.consignment_version_id, p_rec.id USING ERRCODE = 'P0001';
        END IF;
        IF v_version.assessment_status = 'SUPERSEDED' THEN
            RAISE EXCEPTION 'GS001_VALIDATION_FAILURE: consignment version % is superseded; a clearance must reference the current version on BoE %',
                p_rec.consignment_version_id, p_rec.id USING ERRCODE = 'P0001';
        END IF;

        v_into_qty := v_version.quantity;
        v_into_uom := v_version.canonical_uom;

        v_qty := fn_convert_quantity(p_rec.cleared_quantity, p_rec.quantity_uom, v_into_uom);

        IF p_rec.canonical_cleared_quantity IS NOT NULL
           AND p_rec.canonical_cleared_quantity <> v_qty THEN
            RAISE EXCEPTION 'GS001_VALIDATION_FAILURE: canonical_cleared_quantity % disagrees with converted quantity % on BoE %',
                p_rec.canonical_cleared_quantity, v_qty, p_rec.id USING ERRCODE = 'P0001';
        END IF;

        SELECT COALESCE(SUM(quantity_signed), 0.000000) INTO v_cleared_eff
        FROM v_consignment_effective_clearance
        WHERE tenant_id = p_rec.tenant_id AND consignment_id = p_rec.consignment_id;

        IF v_cleared_eff + v_qty > v_into_qty THEN
            RAISE EXCEPTION 'GS001_VALIDATION_FAILURE: BOE_WAREHOUSING_QUANTITY_EXCEEDED: clearance % plus previously allocated % exceeds deposited % on BoE %',
                v_qty, v_cleared_eff, v_into_qty, p_rec.id USING ERRCODE = 'P0001';
        END IF;

        SELECT COALESCE(SUM(fn_convert_quantity(s.sold_quantity, s.quantity_uom, v_into_uom)), 0.000000)
        INTO v_total_sold
        FROM document_warehousing_sales s
        WHERE s.tenant_id = p_rec.tenant_id AND s.consignment_id = p_rec.consignment_id
          AND s.sale_status = 'VERIFIED';

        IF v_total_sold = 0.000000 THEN
            RAISE EXCEPTION 'GS005_REVIEW_REQUIRED: no verified sale exists for consignment % on BoE %',
                p_rec.consignment_id, p_rec.id USING ERRCODE = 'P0001';
        END IF;

        IF v_cleared_eff + v_qty > v_total_sold THEN
            RAISE EXCEPTION 'GS005_REVIEW_REQUIRED: MIXED_SOLD_UNSOLD_CLEARANCE: clearance % plus prior % exceeds verified sold quantity % on BoE %',
                v_qty, v_cleared_eff, v_total_sold, p_rec.id USING ERRCODE = 'P0001';
        END IF;

        SELECT s.*, fn_convert_quantity(s.sold_quantity, s.quantity_uom, v_into_uom) AS sold_canonical
        INTO v_sale
        FROM document_warehousing_sales s
        WHERE s.tenant_id = p_rec.tenant_id AND s.consignment_id = p_rec.consignment_id
          AND s.sale_status = 'VERIFIED' AND s.is_last_transaction = TRUE
        LIMIT 1;

        IF NOT FOUND THEN
            RAISE EXCEPTION 'GS005_REVIEW_REQUIRED: AMBIGUOUS_SALE_ATTRIBUTION: no verified last sale on consignment %',
                p_rec.consignment_id USING ERRCODE = 'P0001';
        END IF;

        SELECT COALESCE(SUM(quantity_signed), 0.000000) INTO v_sale_consumed
        FROM v_consignment_effective_clearance
        WHERE tenant_id = p_rec.tenant_id AND sale_id = v_sale.id;

        v_sale_remaining := v_sale.sold_canonical - v_sale_consumed;

        IF v_qty > v_sale_remaining THEN
            RAISE EXCEPTION 'GS005_REVIEW_REQUIRED: SALE_QUANTITY_EXCEEDED_REVIEW: clearance % exceeds remaining last-sale quantity % on BoE %',
                v_qty, v_sale_remaining, p_rec.id USING ERRCODE = 'P0001';
        END IF;

        IF v_qty = v_sale_remaining AND p_rec.allocation_method <> 'EXACT_SALE_LOT' THEN
            RAISE EXCEPTION 'GS001_VALIDATION_FAILURE: exact-lot clearance requires allocation_method = EXACT_SALE_LOT on BoE %',
                p_rec.id USING ERRCODE = 'P0001';
        END IF;
        IF v_qty < v_sale_remaining AND p_rec.allocation_method <> 'PRO_RATA_ENGINEERING' THEN
            RAISE EXCEPTION 'GS001_VALIDATION_FAILURE: proportional clearance requires allocation_method = PRO_RATA_ENGINEERING on BoE %',
                p_rec.id USING ERRCODE = 'P0001';
        END IF;

        v_t_ex := round(v_sale.inr_equivalent_amount * (v_qty / v_sale.sold_canonical), 2);

        IF p_rec.in_bond_transaction_value IS NULL
           OR abs(p_rec.in_bond_transaction_value - v_t_ex) > v_tolerance THEN
            RAISE EXCEPTION 'GS001_VALIDATION_FAILURE: in_bond_transaction_value % does not match attributed T_ex % on BoE %',
                p_rec.in_bond_transaction_value, v_t_ex, p_rec.id USING ERRCODE = 'P0001';
        END IF;

        -- Engineering apportionment cross-check (derived; never the primary base).
        v_ratio := round(v_qty / v_into_qty, 6);

        SELECT COALESCE(SUM(CASE WHEN d.duty_code NOT IN ('IGST', 'GST_COMPENSATION_CESS')
                                 THEN d.confirmed_amount ELSE 0.00 END), 0.00)
               + v_version.cif_assessable_value
        INTO v_cons_v8
        FROM customs_consignment_duty_components d
        WHERE d.tenant_id = p_rec.tenant_id
          AND d.consignment_version_id = v_version.id;

        v_apportioned := round(v_cons_v8 * v_ratio, 2);

        IF p_rec.provisional_assessment_status = 'FINAL'
           AND abs(v_apportioned - v_v8) > 1.00 THEN
            RAISE EXCEPTION 'GS005_REVIEW_REQUIRED: apportioned consignment baseline % differs from clearance baseline % by more than 1.00 on BoE %',
                v_apportioned, v_v8, p_rec.id USING ERRCODE = 'P0001';
        END IF;

        v_expected_base := GREATEST(v_v8, v_t_ex);

        -- The ledger row is NOT written here. A BEFORE trigger still sees the
        -- pre-update tuple, so the APPROVED record and its final financial
        -- values do not yet exist in the table. The AFTER trigger
        -- trg_document_records_append_clearance_on_approval performs the write
        -- after the row is persisted; append then re-reads the stored record
        -- and derives every financial value itself (AUD-15-001). The checks
        -- above still fail the approval early, under the same lock.
    ELSE
        v_expected_base := v_v8;
    END IF;

    IF p_rec.customs_igst_taxable_base IS NULL
       OR p_rec.customs_igst_taxable_base <> v_expected_base THEN
        RAISE EXCEPTION 'GS001_VALIDATION_FAILURE: customs_igst_taxable_base % does not equal statutory base % on BoE %',
            p_rec.customs_igst_taxable_base, v_expected_base, p_rec.id USING ERRCODE = 'P0001';
    END IF;

    -- 12. ICEGATE duty outlay and landed cost.
    v_expected_duty := COALESCE(p_rec.basic_customs_duty, 0.00)
                     + COALESCE(p_rec.agriculture_infra_cess, 0.00)
                     + COALESCE(p_rec.anti_dumping_duty, 0.00)
                     + COALESCE(p_rec.safeguard_duty, 0.00)
                     + COALESCE(p_rec.countervailing_duty, 0.00)
                     + COALESCE(p_rec.social_welfare_surcharge, 0.00)
                     + COALESCE(p_rec.national_calamity_contingent_duty, 0.00)
                     + COALESCE(p_rec.igst, 0.00)
                     + COALESCE(p_rec.customs_compensation_cess, 0.00);

    IF p_rec.total_customs_duty_payable IS NULL
       OR abs(p_rec.total_customs_duty_payable - v_expected_duty) > v_tolerance THEN
        RAISE EXCEPTION 'GS001_VALIDATION_FAILURE: total_customs_duty_payable % does not equal duty outlay % on BoE %',
            p_rec.total_customs_duty_payable, v_expected_duty, p_rec.id USING ERRCODE = 'P0001';
    END IF;

    v_noncred := COALESCE(p_rec.basic_customs_duty, 0.00)
               + COALESCE(p_rec.agriculture_infra_cess, 0.00)
               + COALESCE(p_rec.anti_dumping_duty, 0.00)
               + COALESCE(p_rec.safeguard_duty, 0.00)
               + COALESCE(p_rec.countervailing_duty, 0.00)
               + COALESCE(p_rec.social_welfare_surcharge, 0.00)
               + COALESCE(p_rec.national_calamity_contingent_duty, 0.00);
    v_landed := COALESCE(p_rec.assessable_value, 0.00) + v_noncred
              + COALESCE(p_rec.commercial_port_terminal_charges, 0.00);

    IF p_rec.total_landed_cost IS NULL
       OR abs(p_rec.total_landed_cost - v_landed) > 1.00 THEN
        RAISE EXCEPTION 'GS001_VALIDATION_FAILURE: total_landed_cost % does not reconcile with computed % on BoE %',
            p_rec.total_landed_cost, v_landed, p_rec.id USING ERRCODE = 'P0001';
    END IF;

    -- 13. Structural provenance (AUD-14-015 / AUD-14-016 / AUD-14-017).
    IF p_rec.boe_total_semantic_type IS NULL
       OR p_rec.boe_total_semantic_type = 'UNKNOWN_OR_AMBIGUOUS'
       OR p_rec.boe_total_provenance_verified IS NOT TRUE
       OR p_rec.boe_total_candidate_id IS NULL
       OR p_rec.boe_total_verified_by IS NULL
       OR p_rec.source_document_version_id IS NULL THEN
        RAISE EXCEPTION 'GS006_PROVENANCE_UNRESOLVED: BoE % lacks a verified semantic total and provenance chain',
            p_rec.id USING ERRCODE = 'P0001';
    END IF;

    SELECT EXISTS (
        SELECT 1 FROM document_field_candidates fc
        WHERE fc.id = p_rec.boe_total_candidate_id
          AND fc.tenant_id = p_rec.tenant_id
          AND fc.record_id = p_rec.id
          AND fc.field_name = 'invoice_total'
          AND fc.verification_decision = 'ACCEPTED'
          AND fc.document_version_id = p_rec.source_document_version_id
    ) INTO v_ok;
    IF NOT v_ok THEN
        RAISE EXCEPTION 'GS006_PROVENANCE_UNRESOLVED: candidate % is not an accepted invoice_total candidate for BoE %',
            p_rec.boe_total_candidate_id, p_rec.id USING ERRCODE = 'P0001';
    END IF;

    SELECT EXISTS (
        SELECT 1 FROM tenant_memberships tm
        WHERE tm.tenant_id = p_rec.tenant_id AND tm.user_id = p_rec.boe_total_verified_by
          AND tm.status = 'ACTIVE'
    ) INTO v_ok;
    IF NOT v_ok THEN
        RAISE EXCEPTION 'GS003_AUTHORIZATION_FAILURE: provenance verifier % is not an active tenant member',
            p_rec.boe_total_verified_by USING ERRCODE = 'P0001';
    END IF;

    SELECT EXISTS (
        SELECT 1 FROM document_versions dv
        WHERE dv.id = p_rec.source_document_version_id
          AND dv.tenant_id = p_rec.tenant_id AND dv.document_id = p_rec.document_id
    ) INTO v_ok;
    IF NOT v_ok THEN
        RAISE EXCEPTION 'GS006_PROVENANCE_UNRESOLVED: source document version % does not belong to record %',
            p_rec.source_document_version_id, p_rec.id USING ERRCODE = 'P0001';
    END IF;

    -- 14. Semantic total reconciliation.
    CASE p_rec.boe_total_semantic_type
        WHEN 'ICEGATE_DUTY_OUTLAY' THEN
            IF p_rec.invoice_total IS NULL OR abs(p_rec.invoice_total - v_expected_duty) > v_tolerance THEN
                RAISE EXCEPTION 'GS001_VALIDATION_FAILURE: invoice_total designated ICEGATE_DUTY_OUTLAY does not match duty outlay on BoE %',
                    p_rec.id USING ERRCODE = 'P0001';
            END IF;
        WHEN 'ASSESSABLE_VALUE' THEN
            IF p_rec.invoice_total IS DISTINCT FROM p_rec.assessable_value THEN
                RAISE EXCEPTION 'GS001_VALIDATION_FAILURE: invoice_total designated ASSESSABLE_VALUE does not match assessable_value on BoE %',
                    p_rec.id USING ERRCODE = 'P0001';
            END IF;
        WHEN 'FOREIGN_COMMERCIAL_DEBT' THEN
            IF p_rec.foreign_currency_amount IS NULL OR p_rec.exchange_rate IS NULL
               OR p_rec.invoice_total IS NULL
               OR abs(p_rec.invoice_total - round(p_rec.foreign_currency_amount * p_rec.exchange_rate, 2)) > 1.00 THEN
                RAISE EXCEPTION 'GS001_VALIDATION_FAILURE: invoice_total designated FOREIGN_COMMERCIAL_DEBT does not match converted amount on BoE %',
                    p_rec.id USING ERRCODE = 'P0001';
            END IF;
        WHEN 'TOTAL_LANDED_COST' THEN
            IF p_rec.total_landed_cost IS NULL OR p_rec.invoice_total IS NULL
               OR abs(p_rec.invoice_total - p_rec.total_landed_cost) > 1.00 THEN
                RAISE EXCEPTION 'GS001_VALIDATION_FAILURE: invoice_total designated TOTAL_LANDED_COST does not match total_landed_cost on BoE %',
                    p_rec.id USING ERRCODE = 'P0001';
            END IF;
        ELSE
            RAISE EXCEPTION 'GS006_PROVENANCE_UNRESOLVED: unrecognized boe_total_semantic_type % on BoE %',
                p_rec.boe_total_semantic_type, p_rec.id USING ERRCODE = 'P0001';
    END CASE;

    RETURN;
END;
$$;

-- Trigger to Freeze Approved Records in document_records (DATA-001 / DATA-011 / AUD-07-002 Hardened)
CREATE OR REPLACE FUNCTION trg_document_records_freeze_on_approval()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
DECLARE
    v_test_record public.document_records%ROWTYPE;
BEGIN
    -- Absolute Terminal Freeze (DATA-001 / AUD-07-002 Hardened):
    -- Approved document records are finalized decisions.
    -- Once approved, records are strictly immutable across ALL columns.
    IF OLD.processing_status = 'APPROVED' THEN
        -- The ONLY permitted transition is from 'APPROVED' to 'DUPLICATE_REVIEW'
        -- initiated by sp_route_document_record_to_duplicate_review when a
        -- duplicate is detected.
        IF NEW.processing_status = 'DUPLICATE_REVIEW' THEN
            -- Full-row composite comparison: ensure EVERY column (present and future)
            -- maintains full-row logical field-level immutability compared to OLD,
            -- except for processing_status, duplicate_review_notes and updated_at.
            v_test_record := NEW;
            v_test_record.processing_status := OLD.processing_status;
            v_test_record.duplicate_review_notes := OLD.duplicate_review_notes;
            v_test_record.updated_at := OLD.updated_at;

            IF ROW(OLD.*) IS NOT DISTINCT FROM ROW(v_test_record.*) THEN
                RETURN NEW;
            ELSE
                RAISE EXCEPTION 'Approved document record % is strictly immutable. No modifications to financial, identity, statutory, customs, or audit fields are permitted during duplicate review routing.', OLD.id;
            END IF;
        ELSE
            RAISE EXCEPTION 'Approved document record % is strictly immutable and cannot be updated (current status: APPROVED, target status: %).',
                            OLD.id, NEW.processing_status;
        END IF;
    END IF;

    -- AUD-15-007: DUPLICATE_REVIEW allow-list. Only the notes, the status and
    -- updated_at may change. The transition guard independently restricts the
    -- target status to SIGNED_OFF or REJECTED; APPROVED is not reachable.
    IF OLD.processing_status = 'DUPLICATE_REVIEW' THEN
        v_test_record := NEW;
        v_test_record.processing_status := OLD.processing_status;
        v_test_record.duplicate_review_notes := OLD.duplicate_review_notes;
        v_test_record.updated_at := OLD.updated_at;

        IF ROW(OLD.*) IS NOT DISTINCT FROM ROW(v_test_record.*) THEN
            RETURN NEW;
        ELSE
            RAISE EXCEPTION 'Document record % is frozen in DUPLICATE_REVIEW; only duplicate_review_notes, processing_status and updated_at may change.', OLD.id;
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_document_records_freeze
BEFORE UPDATE ON document_records
FOR EACH ROW EXECUTE FUNCTION trg_document_records_freeze_on_approval();

-- Invariant 3: Approved records cannot be deleted (DATA-001 Hardened)
CREATE OR REPLACE FUNCTION trg_prevent_approved_record_delete()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
BEGIN
    IF OLD.processing_status = 'APPROVED' THEN
        RAISE EXCEPTION 'Audit violation: Deletion of approved document record % is strictly prohibited.', OLD.id;
    END IF;
    RETURN OLD;
END;
$$;

CREATE TRIGGER trg_document_records_nodelete_approved
BEFORE DELETE ON document_records
FOR EACH ROW EXECUTE FUNCTION trg_prevent_approved_record_delete();

-- ============================================================================
-- Concurrency-Safe Child Immutability Trigger (DATA-002 Hardening)
-- Locks the parent record with FOR SHARE to prevent race conditions with concurrent approval transactions
-- Fails closed if the parent document record does not exist.
-- ============================================================================

CREATE OR REPLACE FUNCTION trg_child_records_lock_and_verify_parent_approval()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
DECLARE
    v_record_id UUID;
    v_tenant_id VARCHAR(64);
    v_parent_status VARCHAR(30);
BEGIN
    IF TG_OP = 'DELETE' THEN
        v_record_id := OLD.record_id;
        v_tenant_id := OLD.tenant_id;
    ELSE
        v_record_id := NEW.record_id;
        v_tenant_id := NEW.tenant_id;
        -- Disallow reparenting or cross-tenant reassignment
        IF TG_OP = 'UPDATE' AND (OLD.record_id != NEW.record_id OR OLD.tenant_id != NEW.tenant_id) THEN
            RAISE EXCEPTION 'Reparenting or tenant reassignment of child items is strictly forbidden.';
        END IF;
    END IF;

    -- Acquire FOR SHARE lock on parent record to serialize against concurrent approval transactions
    SELECT processing_status INTO v_parent_status
    FROM public.document_records
    WHERE tenant_id = v_tenant_id AND id = v_record_id
    FOR SHARE;

    -- Fail-closed check: parent record MUST exist in the specified tenant
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Referential integrity violation: Parent document record % does not exist in tenant %', v_record_id, v_tenant_id;
    END IF;

    -- Concurrency-Safe Child Immutability Trigger (DATA-002 / AUD-07-007 Hardened)
    -- Locks the parent record with FOR SHARE to serialize against concurrent approval transactions.
    -- Blocks child record mutations if parent is in 'SIGNED_OFF', 'APPROVED', or 'DUPLICATE_REVIEW'.
    -- If a line override is required after sign-off, the parent record must be explicitly demoted to
    -- 'VALIDATING' via the authorized /override endpoint, ensuring a fresh four-eyes review cycle.
    IF v_parent_status IN ('SIGNED_OFF', 'APPROVED', 'DUPLICATE_REVIEW') THEN
        RAISE EXCEPTION 'Mutation rejected: Cannot % child records for parent document in % status (parent record %). Revert parent to VALIDATING via authorized override before modifying child lines.',
                        TG_OP, v_parent_status, v_record_id;
    END IF;

    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    ELSE
        RETURN NEW;
    END IF;
END;
$$ LANGUAGE plpgsql;""")

    # 7. Candidate Evidence & Structured Tax Components
    op.execute(r"""-- ============================================================================
-- 4. Candidate Extraction Evidence & Provenance
-- ============================================================================

CREATE TABLE document_field_candidates (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id VARCHAR(64) NOT NULL,
    record_id UUID NOT NULL,
    -- AUD-15-005: evidence is bound to the exact immutable source version that produced it.
    document_version_id UUID NOT NULL,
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
    -- AUD-15-005: explicit review lifecycle. PENDING is the only initial state;
    -- a decision cannot be overwritten, only superseded by a new candidate row.
    verification_decision VARCHAR(20) NOT NULL DEFAULT 'PENDING' CHECK (
        verification_decision IN ('PENDING', 'ACCEPTED', 'REJECTED', 'SUPERSEDED')
    ),
    verification_decided_by VARCHAR(64),
    verification_decided_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_tenant_field_candidate UNIQUE (tenant_id, id),
    CONSTRAINT fk_candidate_record_composite FOREIGN KEY (tenant_id, record_id)
        REFERENCES document_records(tenant_id, id) ON DELETE CASCADE,
    CONSTRAINT fk_candidate_document_version FOREIGN KEY (tenant_id, document_version_id)
        REFERENCES document_versions(tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT fk_candidate_decider_tenant FOREIGN KEY (tenant_id, verification_decided_by)
        REFERENCES tenant_memberships(tenant_id, user_id) ON DELETE RESTRICT,
    CONSTRAINT chk_candidate_decision_evidence CHECK (
        (verification_decision = 'PENDING'
            AND verification_decided_by IS NULL AND verification_decided_at IS NULL)
        OR (verification_decision <> 'PENDING'
            AND verification_decided_by IS NOT NULL AND verification_decided_at IS NOT NULL)
    )
);

CREATE TRIGGER trg_candidates_freeze_on_parent_approved
BEFORE INSERT OR UPDATE OR DELETE ON document_field_candidates
FOR EACH ROW EXECUTE FUNCTION trg_child_records_lock_and_verify_parent_approval();

-- Procedural Referential Integrity & Deletion Protection for boe_total_candidate_id (AUD-13-006 Hardened)
CREATE OR REPLACE FUNCTION trg_field_candidates_protect_verified_boe_candidate()
RETURNS TRIGGER AS $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM document_records r
        WHERE r.tenant_id = OLD.tenant_id
          AND r.boe_total_candidate_id = OLD.id
          AND r.boe_total_provenance_verified = TRUE
    ) THEN
        RAISE EXCEPTION 'Integrity violation: Cannot delete or reassign document_field_candidates row % because it is linked as verified boe_total_candidate_id on an active document_record.', OLD.id
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN OLD;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_protect_verified_boe_candidate
BEFORE DELETE OR UPDATE OF id, tenant_id ON document_field_candidates
FOR EACH ROW EXECUTE FUNCTION trg_field_candidates_protect_verified_boe_candidate();

-- AUD-15-005: candidate evidence is immutable; only the review decision advances,
-- and the candidate must be bound to a version of the record's own document.
CREATE OR REPLACE FUNCTION trg_candidates_immutable_evidence()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.verification_decision <> 'PENDING' THEN
            RAISE EXCEPTION 'GS006_PROVENANCE_UNRESOLVED: a candidate must start in PENDING'
                USING ERRCODE = 'P0001';
        END IF;
        IF NOT EXISTS (
            SELECT 1
            FROM document_records r
            JOIN document_versions v
              ON v.tenant_id = r.tenant_id AND v.document_id = r.document_id
            WHERE r.tenant_id = NEW.tenant_id
              AND r.id = NEW.record_id
              AND v.id = NEW.document_version_id
              AND (r.source_document_version_id IS NULL
                   OR r.source_document_version_id = NEW.document_version_id)
        ) THEN
            RAISE EXCEPTION 'GS001_VALIDATION_FAILURE: candidate version % does not belong to the record''s document',
                NEW.document_version_id USING ERRCODE = 'P0001';
        END IF;
        RETURN NEW;
    END IF;

    IF TG_OP = 'DELETE' THEN
        RETURN OLD;  -- parent-approval freeze is enforced by trg_candidates_freeze_on_parent_approved
    END IF;

    IF (to_jsonb(NEW) - 'verification_decision' - 'verification_decided_by' - 'verification_decided_at')
       IS DISTINCT FROM
       (to_jsonb(OLD) - 'verification_decision' - 'verification_decided_by' - 'verification_decided_at') THEN
        RAISE EXCEPTION 'GS006_PROVENANCE_UNRESOLVED: extracted candidate evidence is immutable'
            USING ERRCODE = 'P0001';
    END IF;

    IF NEW.verification_decision IS DISTINCT FROM OLD.verification_decision THEN
        IF NOT (
            (OLD.verification_decision = 'PENDING'
                AND NEW.verification_decision IN ('ACCEPTED', 'REJECTED'))
            OR (OLD.verification_decision IN ('ACCEPTED', 'REJECTED')
                AND NEW.verification_decision = 'SUPERSEDED')
        ) THEN
            RAISE EXCEPTION 'GS006_PROVENANCE_UNRESOLVED: illegal candidate decision transition % -> %',
                OLD.verification_decision, NEW.verification_decision USING ERRCODE = 'P0001';
        END IF;
    ELSIF NEW.verification_decided_by IS DISTINCT FROM OLD.verification_decided_by
       OR NEW.verification_decided_at IS DISTINCT FROM OLD.verification_decided_at THEN
        RAISE EXCEPTION 'GS006_PROVENANCE_UNRESOLVED: a recorded candidate decision cannot be rewritten'
            USING ERRCODE = 'P0001';
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_candidates_immutable_evidence
BEFORE INSERT OR UPDATE OR DELETE ON document_field_candidates
FOR EACH ROW EXECUTE FUNCTION trg_candidates_immutable_evidence();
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

-- Authoritative Hierarchy & Rollup Truth Rules (REL-001 Hardening):
-- 1. Line Items (document_record_lines) are the authoritative source of truth for computed taxes.
-- 2. Summary components (document_record_tax_components) preserve literal printed table summaries.
-- 3. Any discrepancy between sum(line_taxes) and summary components generates a LINE_HEADER_TAX_MISMATCH issue.
--
-- AUD-14-002 / AUD-14-011: component_type is a registry-controlled duty code, not a
-- 10-character enum. VARCHAR(40) matches duty_head_registry.duty_code so added
-- statutory heads (AIDC, NCCD, SWS, compensation cess) are not truncated.
-- AUD-14-019: the status vocabulary is closed and each status has amount invariants.
CREATE TABLE document_record_tax_components (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id VARCHAR(64) NOT NULL,
    record_id UUID NOT NULL,
    component_type VARCHAR(40) NOT NULL REFERENCES duty_head_registry(duty_code) ON DELETE RESTRICT,
    printed_amount_raw TEXT,
    normalized_amount NUMERIC(15, 2),
    confirmed_amount NUMERIC(15, 2),
    tax_rate NUMERIC(5, 2) NOT NULL CHECK (tax_rate >= 0.00 AND tax_rate <= 100.00),
    status VARCHAR(30) NOT NULL CHECK (status IN (
        'MISSING_UNVERIFIED',
        'EXTRACTED',
        'CONFIRMED_NON_ZERO',
        'VERIFIED_ZERO',
        'NOT_APPLICABLE',
        'ROUNDED_TO_ZERO',
        'UNRESOLVED'
    )),
    legal_rule_version_id UUID,
    evidence_reference TEXT,
    is_inferred BOOLEAN NOT NULL DEFAULT FALSE,
    inference_provenance TEXT,
    confirmed_by VARCHAR(64),
    confirmed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_tenant_tax_comp UNIQUE (tenant_id, record_id, component_type, tax_rate),
    CONSTRAINT chk_taxcomp_amount_nonnegative CHECK (
        normalized_amount IS NULL OR normalized_amount >= 0.00
    ),
    CONSTRAINT chk_taxcomp_amount_positive CHECK (
        confirmed_amount IS NULL OR confirmed_amount >= 0.00
    ),
    CONSTRAINT chk_taxcomp_status_amount_invariant CHECK (
        (status IN ('MISSING_UNVERIFIED', 'EXTRACTED', 'UNRESOLVED')
            AND confirmed_amount IS NULL)
        OR (status IN ('VERIFIED_ZERO', 'NOT_APPLICABLE', 'ROUNDED_TO_ZERO')
            AND confirmed_amount = 0.00)
        OR (status = 'CONFIRMED_NON_ZERO'
            AND confirmed_amount IS NOT NULL AND confirmed_amount <> 0.00)
    ),
    CONSTRAINT chk_taxcomp_confirmed_requires_reviewer CHECK (
        status <> 'CONFIRMED_NON_ZERO'
        OR (confirmed_by IS NOT NULL AND confirmed_at IS NOT NULL)
    ),
    CONSTRAINT chk_taxcomp_rounded_requires_source CHECK (
        status <> 'ROUNDED_TO_ZERO'
        OR (normalized_amount IS NOT NULL AND normalized_amount <> 0.00)
    ),
    CONSTRAINT fk_taxcomp_record_composite FOREIGN KEY (tenant_id, record_id)
        REFERENCES document_records(tenant_id, id) ON DELETE CASCADE,
    CONSTRAINT fk_taxcomp_confirmer_tenant FOREIGN KEY (tenant_id, confirmed_by)
        REFERENCES tenant_memberships(tenant_id, user_id) ON DELETE RESTRICT,
    CONSTRAINT fk_taxcomp_rule_version FOREIGN KEY (tenant_id, legal_rule_version_id)
        REFERENCES duty_head_rule_versions(tenant_id, id) ON DELETE RESTRICT
);

CREATE TRIGGER trg_recordtax_freeze_on_parent_approved
BEFORE INSERT OR UPDATE OR DELETE ON document_record_tax_components
FOR EACH ROW EXECUTE FUNCTION trg_child_records_lock_and_verify_parent_approval();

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
        REFERENCES document_records(tenant_id, id) ON DELETE CASCADE,
    -- REL-003: Preserve NULLs during extraction so partial/scanned invoices can be stored for human review.
    -- Parity and mutual exclusion checks apply only to extracted, non-null values.
    CONSTRAINT chk_doc_line_tax_mutual_exclusion CHECK (
        igst IS NULL OR igst = 0.00 OR (
            (cgst IS NULL OR cgst = 0.00) AND
            (sgst IS NULL OR sgst = 0.00) AND
            (utgst IS NULL OR utgst = 0.00)
        )
    ),
    CONSTRAINT chk_doc_line_sgst_utgst_mutual_exclusion CHECK (
        sgst IS NULL OR sgst = 0.00 OR utgst IS NULL OR utgst = 0.00
    ),
    CONSTRAINT chk_doc_line_cgst_parity_when_present CHECK (
        cgst IS NULL OR (
            (sgst IS NOT NULL AND cgst = sgst AND (utgst IS NULL OR utgst = 0.00)) OR
            (utgst IS NOT NULL AND cgst = utgst AND (sgst IS NULL OR sgst = 0.00)) OR
            (sgst IS NULL AND utgst IS NULL)
        )
    )
);

CREATE TRIGGER trg_lines_freeze_on_parent_approved
BEFORE INSERT OR UPDATE OR DELETE ON document_record_lines
FOR EACH ROW EXECUTE FUNCTION trg_child_records_lock_and_verify_parent_approval();

-- AUD-14-002 / AUD-14-019: same registry-controlled width and closed status
-- vocabulary as the header table. A 10-character column silently truncated
-- SOCIAL_WELFARE_SURCHARGE and GST_COMPENSATION_CESS in v3.3.
CREATE TABLE document_line_tax_components (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id VARCHAR(64) NOT NULL,
    record_id UUID NOT NULL,
    line_number INTEGER NOT NULL,
    component_type VARCHAR(40) NOT NULL REFERENCES duty_head_registry(duty_code) ON DELETE RESTRICT,
    printed_amount_raw TEXT,
    normalized_amount NUMERIC(15, 2),
    confirmed_amount NUMERIC(15, 2),
    tax_rate NUMERIC(5, 2) NOT NULL CHECK (tax_rate >= 0.00 AND tax_rate <= 100.00),
    status VARCHAR(30) NOT NULL CHECK (status IN (
        'MISSING_UNVERIFIED',
        'EXTRACTED',
        'CONFIRMED_NON_ZERO',
        'VERIFIED_ZERO',
        'NOT_APPLICABLE',
        'ROUNDED_TO_ZERO',
        'UNRESOLVED'
    )),
    legal_rule_version_id UUID,
    evidence_reference TEXT,
    is_inferred BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_tenant_line_tax_comp UNIQUE (tenant_id, record_id, line_number, component_type, tax_rate),
    CONSTRAINT chk_linetax_amount_nonnegative CHECK (
        normalized_amount IS NULL OR normalized_amount >= 0.00
    ),
    CONSTRAINT chk_linetax_amount_positive CHECK (
        confirmed_amount IS NULL OR confirmed_amount >= 0.00
    ),
    CONSTRAINT chk_linetax_status_amount_invariant CHECK (
        (status IN ('MISSING_UNVERIFIED', 'EXTRACTED', 'UNRESOLVED')
            AND confirmed_amount IS NULL)
        OR (status IN ('VERIFIED_ZERO', 'NOT_APPLICABLE', 'ROUNDED_TO_ZERO')
            AND confirmed_amount = 0.00)
        OR (status = 'CONFIRMED_NON_ZERO'
            AND confirmed_amount IS NOT NULL AND confirmed_amount <> 0.00)
    ),
    CONSTRAINT chk_linetax_rounded_requires_source CHECK (
        status <> 'ROUNDED_TO_ZERO'
        OR (normalized_amount IS NOT NULL AND normalized_amount <> 0.00)
    ),
    CONSTRAINT fk_linetaxcomp_line_composite FOREIGN KEY (tenant_id, record_id, line_number)
        REFERENCES document_record_lines(tenant_id, record_id, line_number) ON DELETE CASCADE,
    CONSTRAINT fk_linetax_rule_version FOREIGN KEY (tenant_id, legal_rule_version_id)
        REFERENCES duty_head_rule_versions(tenant_id, id) ON DELETE RESTRICT
);

CREATE TRIGGER trg_linetax_freeze_on_parent_approved
BEFORE INSERT OR UPDATE OR DELETE ON document_line_tax_components
FOR EACH ROW EXECUTE FUNCTION trg_child_records_lock_and_verify_parent_approval();
""")

    # 8. Customs Consignments, Versions, Allocations, Views, Ledger Locking & Functions
    op.execute(r"""-- ============================================================================
-- 6B. Into-Bond Consignments, Assessment Versions, Ex-Bond Allocation Ledger
-- AUD-14-001 / 004 / 007 / 009 / 010 / 012 / 016 / 017 / 018 / 022 / 023 / 028
-- ============================================================================
-- Design rules enforced here:
--   * The consignment entity stores identity only. No mutable cleared, remaining
--     or consumed quantity is cached on any table (AUD-14-012).
--   * Quantities, values and duty components live on immutable assessment
--     versions; a reassessment appends a version and supersedes the old one
--     (AUD-14-022).
--   * The clearance ledger is append-only. A correction is a compensating
--     REVERSAL row, never an UPDATE (AUD-14-003 / AUD-14-009).
--   * The only INSERT path for the ledger is fn_ledger_append_clearance, a
--     SECURITY DEFINER function owned by gst_ledger_writer (AUD-14-003).

-- Canonical Into-Bond Consignment Entity (Customs Act 1962 s.59 deposit)
CREATE TABLE customs_bonded_consignments (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id VARCHAR(64) NOT NULL,
    into_bond_record_id UUID,                       -- NULL when the deposit BoE was processed outside the system
    into_bond_boe_number VARCHAR(30) NOT NULL,
    into_bond_boe_date DATE NOT NULL,
    into_bond_port_code CHAR(6) NOT NULL,
    consignment_status VARCHAR(20) NOT NULL DEFAULT 'ACTIVE'
        CHECK (consignment_status IN ('ACTIVE', 'SUSPENDED', 'CANCELLED')),
    current_version_id UUID,                        -- set by the version-1 insert; advanced only by a superseding version
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by VARCHAR(64) NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_tenant_consignment_id UNIQUE (tenant_id, id),
    CONSTRAINT uq_tenant_into_bond_boe UNIQUE (tenant_id, into_bond_port_code, into_bond_boe_number, into_bond_boe_date),
    CONSTRAINT fk_consignment_record FOREIGN KEY (tenant_id, into_bond_record_id)
        REFERENCES document_records(tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT fk_consignment_created_by FOREIGN KEY (tenant_id, created_by)
        REFERENCES tenant_memberships(tenant_id, user_id) ON DELETE RESTRICT
);

-- Immutable Assessment Version. A reassessment never updates quantity or value
-- in place; it appends a new version and marks the prior one SUPERSEDED.
CREATE TABLE customs_bonded_consignment_versions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id VARCHAR(64) NOT NULL,
    consignment_id UUID NOT NULL,
    version_number INTEGER NOT NULL CHECK (version_number >= 1),
    assessment_status VARCHAR(20) NOT NULL DEFAULT 'PROVISIONAL'
        CHECK (assessment_status IN ('PROVISIONAL', 'FINAL', 'REASSESSED', 'SUPERSEDED')),
    quantity NUMERIC(18, 6) NOT NULL CHECK (quantity > 0.000000),
    canonical_uom VARCHAR(10) NOT NULL,
    original_quantity NUMERIC(18, 6),               -- as printed on the into-bond BoE; NULL when equal to canonical
    original_uom VARCHAR(10),                       -- as printed; NULL when equal to canonical
    cif_assessable_value NUMERIC(15, 2) NOT NULL CHECK (cif_assessable_value >= 0.00),
    source_boe_version_id UUID,                     -- document_versions.id of the into-bond BoE
    supersedes_version_id UUID,
    effective_from TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    evidence_sha256 CHAR(64) NOT NULL CHECK (char_length(evidence_sha256) = 64),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by VARCHAR(64) NOT NULL,
    CONSTRAINT uq_tenant_cons_version UNIQUE (tenant_id, consignment_id, version_number),
    CONSTRAINT uq_tenant_cons_version_id UNIQUE (tenant_id, id),
    CONSTRAINT uq_tenant_cons_version_scope UNIQUE (tenant_id, consignment_id, id),
    CONSTRAINT chk_cons_version_supersedes CHECK (supersedes_version_id IS NULL OR supersedes_version_id <> id),
    CONSTRAINT chk_cons_version_original_pair CHECK (
        (original_quantity IS NULL) = (original_uom IS NULL)
    ),
    CONSTRAINT fk_cons_version_consignment FOREIGN KEY (tenant_id, consignment_id)
        REFERENCES customs_bonded_consignments(tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT fk_cons_version_supersedes FOREIGN KEY (tenant_id, consignment_id, supersedes_version_id)
        REFERENCES customs_bonded_consignment_versions(tenant_id, consignment_id, id) ON DELETE RESTRICT,
    CONSTRAINT fk_cons_version_uom FOREIGN KEY (canonical_uom)
        REFERENCES unit_of_measure(uom_code) ON DELETE RESTRICT,
    CONSTRAINT fk_cons_version_original_uom FOREIGN KEY (original_uom)
        REFERENCES unit_of_measure(uom_code) ON DELETE RESTRICT,
    CONSTRAINT fk_cons_version_source_doc FOREIGN KEY (tenant_id, source_boe_version_id)
        REFERENCES document_versions(tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT fk_cons_version_created_by FOREIGN KEY (tenant_id, created_by)
        REFERENCES tenant_memberships(tenant_id, user_id) ON DELETE RESTRICT
);

-- Exactly one non-superseded version per consignment: the version new clearances must use.
CREATE UNIQUE INDEX uq_consignment_active_version
    ON customs_bonded_consignment_versions (tenant_id, consignment_id)
    WHERE assessment_status <> 'SUPERSEDED';

CREATE INDEX idx_cons_version_consignment
    ON customs_bonded_consignment_versions (tenant_id, consignment_id, version_number DESC);

ALTER TABLE customs_bonded_consignments
    ADD CONSTRAINT fk_consignment_current_version FOREIGN KEY (tenant_id, current_version_id)
        REFERENCES customs_bonded_consignment_versions(tenant_id, id) ON DELETE RESTRICT;

-- One row per HSN/additional-duty line on the into-bond BoE.
CREATE TABLE customs_consignment_lines (
    tenant_id VARCHAR(64) NOT NULL,
    consignment_version_id UUID NOT NULL,
    line_number INTEGER NOT NULL CHECK (line_number >= 1),
    hsn_code VARCHAR(8) NOT NULL CHECK (char_length(hsn_code) BETWEEN 4 AND 8),
    goods_description TEXT NOT NULL,
    line_quantity NUMERIC(18, 6) NOT NULL CHECK (line_quantity > 0.000000),
    quantity_uom VARCHAR(10) NOT NULL,
    assessable_value NUMERIC(15, 2) NOT NULL CHECK (assessable_value >= 0.00),
    PRIMARY KEY (tenant_id, consignment_version_id, line_number),
    CONSTRAINT fk_cons_line_version FOREIGN KEY (tenant_id, consignment_version_id)
        REFERENCES customs_bonded_consignment_versions(tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT fk_cons_line_uom FOREIGN KEY (quantity_uom)
        REFERENCES unit_of_measure(uom_code) ON DELETE RESTRICT
);

-- Duty heads as assessed on the into-bond BoE. duty_code is registry-constrained
-- and VARCHAR(40) so no supported code is silently truncated (AUD-14-002).
CREATE TABLE customs_consignment_duty_components (
    tenant_id VARCHAR(64) NOT NULL,
    consignment_version_id UUID NOT NULL,
    duty_code VARCHAR(40) NOT NULL,
    line_number INTEGER,                            -- NULL for header-level duties (e.g. SWS)
    confirmed_amount NUMERIC(15, 2) NOT NULL CHECK (confirmed_amount >= 0.00),
    rate_basis VARCHAR(20) CHECK (rate_basis IN ('AD_VALOREM', 'SPECIFIC', 'COMPOUND', 'NOT_APPLICABLE')),
    rate_value NUMERIC(12, 6),
    rule_version_id UUID,
    amount_origin VARCHAR(30) NOT NULL CHECK (amount_origin IN (
        'ASSESSED_ON_INTO_BOND_BOE', 'DERIVED_FROM_RULE', 'UNRESOLVED'
    )),
    verification_status VARCHAR(30) NOT NULL CHECK (verification_status IN (
        'DESIGNED', 'SPECIFIED', 'STATICALLY_REVIEWED', 'LEGAL_VERIFICATION_PENDING', 'UNRESOLVED'
    )),
    PRIMARY KEY (tenant_id, consignment_version_id, duty_code),
    CONSTRAINT fk_cons_duty_version FOREIGN KEY (tenant_id, consignment_version_id)
        REFERENCES customs_bonded_consignment_versions(tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT fk_cons_duty_registry FOREIGN KEY (duty_code)
        REFERENCES duty_head_registry(duty_code) ON DELETE RESTRICT,
    CONSTRAINT fk_cons_duty_line FOREIGN KEY (tenant_id, consignment_version_id, line_number)
        REFERENCES customs_consignment_lines(tenant_id, consignment_version_id, line_number) ON DELETE RESTRICT,
    CONSTRAINT fk_cons_duty_rule FOREIGN KEY (tenant_id, rule_version_id)
        REFERENCES duty_head_rule_versions(tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT chk_cons_duty_unresolved_requires_no_amount CHECK (
        verification_status <> 'UNRESOLVED' OR confirmed_amount = 0.00
    )
);

-- Immutable Ex-Bond Clearance Ledger.
-- Effective cleared quantity is derived: SUM(CLEARANCE) - SUM(REVERSAL).
-- allocation_kind REVERSAL copies the reversed row's quantity and points at it
-- through reverses_allocation_id; the two rows net to zero. Nothing is updated.
CREATE TABLE customs_clearance_allocations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id VARCHAR(64) NOT NULL,
    consignment_id UUID NOT NULL,
    consignment_version_id UUID NOT NULL,
    ex_bond_record_id UUID NOT NULL,
    sale_id UUID NOT NULL,
    allocation_kind VARCHAR(10) NOT NULL CHECK (allocation_kind IN ('CLEARANCE', 'REVERSAL')),
    reverses_allocation_id UUID,
    cleared_quantity NUMERIC(18, 6) NOT NULL CHECK (cleared_quantity > 0.000000),
    quantity_uom VARCHAR(10) NOT NULL,
    canonical_cleared_quantity NUMERIC(18, 6) NOT NULL CHECK (canonical_cleared_quantity > 0.000000),
    apportionment_ratio NUMERIC(18, 12) NOT NULL
        CHECK (apportionment_ratio > 0.000000000000 AND apportionment_ratio <= 1.000000000000),
    allocated_section_3_8_baseline NUMERIC(15, 2) NOT NULL CHECK (allocated_section_3_8_baseline >= 0.00),
    allocated_in_bond_transaction_value NUMERIC(15, 2) NOT NULL CHECK (allocated_in_bond_transaction_value >= 0.00),
    customs_igst_taxable_base NUMERIC(15, 2) NOT NULL CHECK (customs_igst_taxable_base >= 0.00),
    allocation_method VARCHAR(30) NOT NULL CHECK (allocation_method IN (
        'EXACT_SALE_LOT', 'PRO_RATA_ENGINEERING', 'MANUAL_REVIEW_DETERMINED'
    )),
    allocation_idempotency_key VARCHAR(160) NOT NULL,
    allocated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    allocated_by VARCHAR(64) NOT NULL,
    CONSTRAINT uq_tenant_clearance_allocation UNIQUE (tenant_id, id),
    CONSTRAINT uq_tenant_allocation_idempotency UNIQUE (tenant_id, allocation_idempotency_key),
    CONSTRAINT chk_allocation_reversal_shape CHECK (
        (allocation_kind = 'CLEARANCE' AND reverses_allocation_id IS NULL)
        OR
        (allocation_kind = 'REVERSAL' AND reverses_allocation_id IS NOT NULL)
    ),
    CONSTRAINT chk_allocation_reversal_differs CHECK (reverses_allocation_id IS NULL OR reverses_allocation_id <> id),
    CONSTRAINT fk_allocation_consignment FOREIGN KEY (tenant_id, consignment_id)
        REFERENCES customs_bonded_consignments(tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT fk_allocation_consignment_version FOREIGN KEY (tenant_id, consignment_version_id)
        REFERENCES customs_bonded_consignment_versions(tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT fk_allocation_ex_bond_record FOREIGN KEY (tenant_id, ex_bond_record_id)
        REFERENCES document_records(tenant_id, id) ON DELETE RESTRICT,
    -- fk_allocation_sale is added by ALTER TABLE after document_warehousing_sales
    -- is created (forward-reference ordering).
    CONSTRAINT fk_allocation_reverses FOREIGN KEY (tenant_id, reverses_allocation_id)
        REFERENCES customs_clearance_allocations(tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT fk_allocation_uom FOREIGN KEY (quantity_uom)
        REFERENCES unit_of_measure(uom_code) ON DELETE RESTRICT,
    CONSTRAINT fk_allocation_allocated_by FOREIGN KEY (tenant_id, allocated_by)
        REFERENCES tenant_memberships(tenant_id, user_id) ON DELETE RESTRICT
);

-- At most one CLEARANCE row per ex-bond BoE, permanently. Reversal does not free
-- the BoE for a second clearance: the reversal is a documented correction, and a
-- re-clearance requires a new document version and a new BoE record.
CREATE UNIQUE INDEX uq_tenant_ex_bond_live_allocation
    ON customs_clearance_allocations (tenant_id, ex_bond_record_id)
    WHERE allocation_kind = 'CLEARANCE';

-- At most one reversal per clearance row.
CREATE UNIQUE INDEX uq_tenant_allocation_single_reversal
    ON customs_clearance_allocations (tenant_id, reverses_allocation_id)
    WHERE reverses_allocation_id IS NOT NULL;

CREATE INDEX idx_allocations_consignment
    ON customs_clearance_allocations (tenant_id, consignment_id, allocation_kind);
CREATE INDEX idx_allocations_sale
    ON customs_clearance_allocations (tenant_id, sale_id, allocation_kind);

-- Consignment-scoped sale chain (AUD-14-010).
-- Consumption is NOT cached: it is derived from allocations that reference sale_id.
CREATE TABLE document_warehousing_sales (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id VARCHAR(64) NOT NULL,
    consignment_id UUID NOT NULL,
    consignment_version_id UUID NOT NULL,
    record_id UUID,                                 -- optional evidence link to the capturing document
    sale_sequence_number INTEGER NOT NULL CHECK (sale_sequence_number >= 1),
    sale_invoice_number VARCHAR(100) NOT NULL,
    sale_invoice_date DATE NOT NULL,
    seller_name VARCHAR(255) NOT NULL,
    seller_gstin VARCHAR(15),
    buyer_name VARCHAR(255) NOT NULL,
    buyer_gstin VARCHAR(15),
    sold_quantity NUMERIC(18, 6) NOT NULL CHECK (sold_quantity > 0.000000),
    quantity_uom VARCHAR(10) NOT NULL,
    sale_currency_code CHAR(3) NOT NULL DEFAULT 'INR',
    sale_amount NUMERIC(15, 2) NOT NULL CHECK (sale_amount > 0.00),
    exchange_rate NUMERIC(12, 4) NOT NULL DEFAULT 1.0000 CHECK (exchange_rate > 0.0000),
    inr_equivalent_amount NUMERIC(15, 2) NOT NULL CHECK (inr_equivalent_amount > 0.00),
    discount_or_rebate_amount NUMERIC(15, 2) NOT NULL CHECK (discount_or_rebate_amount >= 0.00),
    additional_consideration_amount NUMERIC(15, 2) NOT NULL CHECK (additional_consideration_amount >= 0.00),
    exchange_rate_source VARCHAR(80),
    exchange_rate_date DATE,
    source_document_version_id UUID,
    sale_status VARCHAR(25) NOT NULL DEFAULT 'PENDING_VERIFICATION' CHECK (sale_status IN (
        'PENDING_VERIFICATION', 'VERIFIED', 'SUPERSEDED', 'CANCELLED', 'DISPUTED'
    )),
    superseded_by_sale_id UUID,
    is_last_transaction BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by VARCHAR(64) NOT NULL,
    CONSTRAINT uq_tenant_warehousing_sale UNIQUE (tenant_id, id),
    CONSTRAINT uq_tenant_consignment_sale_seq UNIQUE (tenant_id, consignment_id, sale_sequence_number),
    CONSTRAINT chk_sale_supersede_differs CHECK (superseded_by_sale_id IS NULL OR superseded_by_sale_id <> id),
    CONSTRAINT chk_last_sale_is_verified CHECK (is_last_transaction = FALSE OR sale_status = 'VERIFIED'),
    CONSTRAINT chk_sale_foreign_currency_evidence CHECK (
        sale_currency_code = 'INR'
        OR (exchange_rate_source IS NOT NULL AND exchange_rate_date IS NOT NULL)
    ),
    CONSTRAINT fk_warehousing_sale_consignment FOREIGN KEY (tenant_id, consignment_id)
        REFERENCES customs_bonded_consignments(tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT fk_warehousing_sale_version FOREIGN KEY (tenant_id, consignment_version_id)
        REFERENCES customs_bonded_consignment_versions(tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT fk_warehousing_sale_record FOREIGN KEY (tenant_id, record_id)
        REFERENCES document_records(tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT fk_warehousing_sale_superseder FOREIGN KEY (tenant_id, superseded_by_sale_id)
        REFERENCES document_warehousing_sales(tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT fk_warehousing_sale_source_version FOREIGN KEY (tenant_id, source_document_version_id)
        REFERENCES document_versions(tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT fk_warehousing_sale_uom FOREIGN KEY (quantity_uom)
        REFERENCES unit_of_measure(uom_code) ON DELETE RESTRICT,
    CONSTRAINT fk_warehousing_sale_created_by FOREIGN KEY (tenant_id, created_by)
        REFERENCES tenant_memberships(tenant_id, user_id) ON DELETE RESTRICT
);

-- At most one verified last sale per consignment. A superseded/cancelled sale
-- cannot remain the last sale (AUD-14-010).
CREATE UNIQUE INDEX uq_tenant_consignment_last_sale
    ON document_warehousing_sales (tenant_id, consignment_id)
    WHERE is_last_transaction = TRUE AND sale_status = 'VERIFIED';
CREATE INDEX idx_warehousing_sales_consignment
    ON document_warehousing_sales (tenant_id, consignment_id, sale_status);

ALTER TABLE customs_clearance_allocations
    ADD CONSTRAINT fk_allocation_sale FOREIGN KEY (tenant_id, sale_id)
        REFERENCES document_warehousing_sales(tenant_id, id) ON DELETE RESTRICT;

-- Row-level signed ledger view. Positive rows are CLEARANCE, negative rows are
-- REVERSAL. Callers aggregate with SUM(quantity_signed).
CREATE VIEW v_consignment_effective_clearance
WITH (security_invoker = true) AS
SELECT
    a.tenant_id,
    a.id AS allocation_id,
    a.consignment_id,
    a.consignment_version_id,
    a.ex_bond_record_id,
    a.sale_id,
    a.allocation_kind,
    a.reverses_allocation_id,
    CASE WHEN a.allocation_kind = 'CLEARANCE'
         THEN a.canonical_cleared_quantity
         ELSE -a.canonical_cleared_quantity
    END AS quantity_signed
FROM customs_clearance_allocations a;

-- Derived consignment balance. No column stores cleared or remaining quantity.
CREATE VIEW v_consignment_balance
WITH (security_invoker = true) AS
SELECT
    c.tenant_id,
    c.id AS consignment_id,
    v.id AS consignment_version_id,
    v.quantity AS deposited_quantity,
    v.canonical_uom,
    COALESCE(SUM(e.quantity_signed), 0.000000) AS effective_cleared_quantity,
    v.quantity - COALESCE(SUM(e.quantity_signed), 0.000000) AS remaining_quantity,
    CASE WHEN v.quantity - COALESCE(SUM(e.quantity_signed), 0.000000) <= 0.000000
         THEN 'EXHAUSTED' ELSE 'AVAILABLE' END AS derived_balance_status
FROM customs_bonded_consignments c
JOIN customs_bonded_consignment_versions v
  ON v.tenant_id = c.tenant_id AND v.consignment_id = c.id
 AND v.assessment_status <> 'SUPERSEDED'
LEFT JOIN v_consignment_effective_clearance e
  ON e.tenant_id = c.tenant_id AND e.consignment_id = c.id
GROUP BY c.tenant_id, c.id, v.id, v.quantity, v.canonical_uom;

-- Derived sale consumption. A superseded sale contributes through the allocation
-- rows already booked against it; it is excluded from new attribution by the validator.
CREATE VIEW v_sale_effective_consumption
WITH (security_invoker = true) AS
SELECT
    s.tenant_id,
    s.id AS sale_id,
    s.consignment_id,
    s.sale_status,
    s.sold_quantity,
    s.quantity_uom,
    COALESCE(SUM(e.quantity_signed), 0.000000) AS effective_consumed_quantity
FROM document_warehousing_sales s
LEFT JOIN v_consignment_effective_clearance e
  ON e.tenant_id = s.tenant_id AND e.sale_id = s.id
GROUP BY s.tenant_id, s.id, s.consignment_id, s.sale_status, s.sold_quantity, s.quantity_uom;

-- ----------------------------------------------------------------------------
-- Ledger serialization contract (AUD-15-002 / AUD-15-003)
-- ----------------------------------------------------------------------------
-- Every path that reads or writes the ex-bond ledger for a consignment acquires
-- the same transaction-scoped advisory lock, derived deterministically from
-- (tenant_id, consignment_id). The derivation uses md5(), which is a stable
-- algorithm, rather than PostgreSQL's internal hash functions whose results may
-- change across major versions. The 128-bit UUID is folded into 64 bits by XOR
-- of its two halves, then mixed with a tenant namespace. A collision can only
-- over-serialise two unrelated consignments; it cannot merge their balances,
-- because every balance query is still filtered by tenant_id and consignment_id.
CREATE OR REPLACE FUNCTION fn_ledger_lock_key(
    p_tenant_id VARCHAR(64),
    p_consignment_id UUID
) RETURNS BIGINT
LANGUAGE sql
IMMUTABLE
AS $$
    SELECT
        ('x' || substr(md5('gst_copilot.ledger.v1:' || p_tenant_id), 1, 16))::bit(64)::BIGINT
        # ('x' || substr(replace(p_consignment_id::TEXT, '-', ''), 1, 16))::bit(64)::BIGINT
        # ('x' || substr(replace(p_consignment_id::TEXT, '-', ''), 17, 16))::bit(64)::BIGINT;
$$;

-- Ledger writes require READ COMMITTED. Under REPEATABLE READ the transaction
-- snapshot is fixed before the advisory lock is granted, so a waiting writer
-- could read a pre-lock ceiling and over-clear. READ COMMITTED gives each
-- statement a fresh snapshot after the lock is acquired.
CREATE OR REPLACE FUNCTION fn_assert_ledger_transaction_context()
RETURNS VOID
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
BEGIN
    IF lower(current_setting('transaction_isolation')) <> 'read committed' THEN
        RAISE EXCEPTION 'GS003_AUTHORIZATION_FAILURE: ledger writes require READ COMMITTED; current isolation is %',
            current_setting('transaction_isolation') USING ERRCODE = '42501';
    END IF;
    -- The caller may set a tighter timeout; otherwise bound the wait at 5 seconds.
    IF current_setting('lock_timeout') = '0' THEN
        PERFORM set_config('lock_timeout', '5s', true);
    END IF;
END;
$$;

-- ----------------------------------------------------------------------------
-- Ledger write path (AUD-14-003 / AUD-14-009 / AUD-14-023)
-- ----------------------------------------------------------------------------

-- The single INSERT path for CLEARANCE rows. SECURITY DEFINER with a fixed
-- search_path, owned by gst_ledger_writer, which has SELECT/INSERT on the
-- ledger and no UPDATE/DELETE. Idempotent on ex_bond_record_id.
CREATE OR REPLACE FUNCTION fn_ledger_append_clearance(
    p_tenant_id VARCHAR(64),
    p_consignment_id UUID,
    p_consignment_version_id UUID,
    p_ex_bond_record_id UUID,
    p_sale_id UUID,
    p_cleared_quantity NUMERIC,
    p_quantity_uom VARCHAR(10),
    p_allocation_method VARCHAR(30),
    p_allocated_by VARCHAR(64),
    p_identity_assertion JSONB
) RETURNS UUID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_existing customs_clearance_allocations%ROWTYPE;
    v_version customs_bonded_consignment_versions%ROWTYPE;
    v_sale document_warehousing_sales%ROWTYPE;
    v_rec RECORD;
    v_effective_cleared NUMERIC(18, 6);
    v_sale_consumed NUMERIC(18, 6);
    v_sale_sold_canonical NUMERIC(18, 6);
    v_canonical_qty NUMERIC(18, 6);
    v_ratio NUMERIC(18, 12);
    v_v8 NUMERIC(15, 2);
    v_t_ex NUMERIC(15, 2);
    v_cons_v8 NUMERIC(15, 2);
    v_expected_base NUMERIC(15, 2);
    v_tolerance NUMERIC(15, 2) := 0.01;
    v_idempotency_key VARCHAR(160);
    v_id UUID;
BEGIN
    -- Authority comes from the signed assertion, not from any GUC (AUD-15-015).
    -- The tenant GUC is checked only for transaction-context consistency: it
    -- governs RLS visibility and must agree with the signed tenant.
    IF p_tenant_id IS DISTINCT FROM current_setting('app.current_tenant_id', true) THEN
        RAISE EXCEPTION 'GS003_AUTHORIZATION_FAILURE: ledger tenant context does not match the transaction tenant'
            USING ERRCODE = '42501';
    END IF;
    PERFORM fn_assert_actor(p_tenant_id, p_allocated_by, p_identity_assertion);

    -- Serialize all ledger work for this consignment BEFORE any idempotency or
    -- ceiling read (AUD-15-002 / AUD-15-003). The advisory lock needs no table
    -- privilege, is transaction-scoped and is safe under PgBouncer transaction
    -- pooling; the session-scoped variant is forbidden.
    PERFORM fn_assert_ledger_transaction_context();
    PERFORM pg_advisory_xact_lock(fn_ledger_lock_key(p_tenant_id, p_consignment_id));

    PERFORM 1
    FROM customs_bonded_consignments
    WHERE tenant_id = p_tenant_id AND id = p_consignment_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'GS001_VALIDATION_FAILURE: consignment % not found', p_consignment_id
            USING ERRCODE = 'P0001';
    END IF;

    SELECT * INTO v_version
    FROM customs_bonded_consignment_versions
    WHERE tenant_id = p_tenant_id
      AND id = p_consignment_version_id
      AND consignment_id = p_consignment_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'GS001_VALIDATION_FAILURE: consignment version % does not belong to consignment %',
            p_consignment_version_id, p_consignment_id USING ERRCODE = 'P0001';
    END IF;
    IF v_version.assessment_status = 'SUPERSEDED' THEN
        RAISE EXCEPTION 'GS001_VALIDATION_FAILURE: consignment version % is superseded',
            p_consignment_version_id USING ERRCODE = 'P0001';
    END IF;

    -- AUD-15-001: every financial input is server-derived from the APPROVED
    -- BILL_OF_ENTRY record. The caller supplies identifiers, the claimed
    -- quantity/UoM/method and the actor assertion; claims are checked against
    -- the record, never used as the source of the financial value.
    SELECT tenant_id, id, record_category, processing_status, is_warehoused_goods_sale,
           consignment_id, consignment_version_id, cleared_quantity, quantity_uom,
           canonical_cleared_quantity, allocation_method, approved_by,
           provisional_assessment_status,
           assessable_value, basic_customs_duty, agriculture_infra_cess,
           anti_dumping_duty, safeguard_duty, countervailing_duty,
           social_welfare_surcharge, national_calamity_contingent_duty,
           in_bond_transaction_value, customs_igst_taxable_base
    INTO v_rec
    FROM document_records
    WHERE tenant_id = p_tenant_id AND id = p_ex_bond_record_id;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'GS001_VALIDATION_FAILURE: ex-bond record % not found', p_ex_bond_record_id
            USING ERRCODE = 'P0001';
    END IF;
    IF v_rec.processing_status <> 'APPROVED'
       OR v_rec.record_category <> 'BILL_OF_ENTRY'
       OR v_rec.is_warehoused_goods_sale IS NOT TRUE THEN
        RAISE EXCEPTION 'GS003_AUTHORIZATION_FAILURE: ledger append requires an APPROVED BILL_OF_ENTRY ex-bond record'
            USING ERRCODE = '42501';
    END IF;
    IF v_rec.consignment_id IS DISTINCT FROM p_consignment_id
       OR v_rec.consignment_version_id IS DISTINCT FROM p_consignment_version_id THEN
        RAISE EXCEPTION 'GS001_VALIDATION_FAILURE: record % is not bound to consignment % / version %',
            p_ex_bond_record_id, p_consignment_id, p_consignment_version_id USING ERRCODE = 'P0001';
    END IF;
    IF v_rec.approved_by IS DISTINCT FROM p_allocated_by THEN
        RAISE EXCEPTION 'GS003_AUTHORIZATION_FAILURE: ledger actor is not the record approver'
            USING ERRCODE = '42501';
    END IF;
    IF v_rec.allocation_method IS DISTINCT FROM p_allocation_method THEN
        RAISE EXCEPTION 'GS001_VALIDATION_FAILURE: allocation method is server-derived and must match the approved record'
            USING ERRCODE = 'P0001';
    END IF;
    IF v_rec.cleared_quantity IS NULL OR v_rec.cleared_quantity <= 0.000000
       OR p_cleared_quantity IS DISTINCT FROM v_rec.cleared_quantity
       OR p_quantity_uom IS DISTINCT FROM v_rec.quantity_uom THEN
        RAISE EXCEPTION 'GS001_VALIDATION_FAILURE: claimed quantity/UoM do not match the approved record'
            USING ERRCODE = 'P0001';
    END IF;

    v_canonical_qty := fn_convert_quantity(v_rec.cleared_quantity, v_rec.quantity_uom, v_version.canonical_uom);
    IF v_rec.canonical_cleared_quantity IS NOT NULL
       AND v_rec.canonical_cleared_quantity <> v_canonical_qty THEN
        RAISE EXCEPTION 'GS001_VALIDATION_FAILURE: canonical_cleared_quantity disagrees with the converted quantity'
            USING ERRCODE = 'P0001';
    END IF;

    v_ratio := round(v_canonical_qty / v_version.quantity, 6);
    IF v_ratio <= 0.000000 OR v_ratio > 1.000000 THEN
        RAISE EXCEPTION 'GS001_VALIDATION_FAILURE: derived apportionment ratio is out of range'
            USING ERRCODE = 'P0001';
    END IF;

    IF p_sale_id IS NULL THEN
        RAISE EXCEPTION 'GS001_VALIDATION_FAILURE: an ex-bond clearance requires a verified sale'
            USING ERRCODE = 'P0001';
    END IF;

    -- The consignment advisory lock already serializes every sale of this
    -- consignment; a second row lock would add no protection and would require
    -- UPDATE privilege on a table the writer only needs to read.
    SELECT * INTO v_sale
    FROM document_warehousing_sales
    WHERE tenant_id = p_tenant_id AND id = p_sale_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'GS001_VALIDATION_FAILURE: sale % not found', p_sale_id
            USING ERRCODE = 'P0001';
    END IF;
    IF v_sale.consignment_id <> p_consignment_id THEN
        RAISE EXCEPTION 'GS001_VALIDATION_FAILURE: sale % belongs to consignment %, not %',
            p_sale_id, v_sale.consignment_id, p_consignment_id USING ERRCODE = 'P0001';
    END IF;
    IF v_sale.sale_status <> 'VERIFIED' THEN
        RAISE EXCEPTION 'GS005_REVIEW_REQUIRED: sale % is not VERIFIED', p_sale_id
            USING ERRCODE = 'P0001';
    END IF;
    IF v_sale.is_last_transaction IS NOT TRUE THEN
        RAISE EXCEPTION 'GS005_REVIEW_REQUIRED: sale % is not the verified last transaction', p_sale_id
            USING ERRCODE = 'P0001';
    END IF;
    IF v_sale.discount_or_rebate_amount <> 0.00 OR v_sale.additional_consideration_amount <> 0.00 THEN
        RAISE EXCEPTION 'GS005_REVIEW_REQUIRED: sale % carries discounts or additional consideration; automatic attribution is disabled',
            p_sale_id USING ERRCODE = 'P0001';
    END IF;

    v_sale_sold_canonical := fn_convert_quantity(v_sale.sold_quantity, v_sale.quantity_uom, v_version.canonical_uom);
    IF v_sale_sold_canonical IS NULL OR v_sale_sold_canonical <= 0.000000 THEN
        RAISE EXCEPTION 'GS005_REVIEW_REQUIRED: sale % has no positive sold quantity', p_sale_id
            USING ERRCODE = 'P0001';
    END IF;

    -- Derived financial values (AUD-15-001). None of these is accepted from the caller.
    v_t_ex := round(v_sale.inr_equivalent_amount * (v_canonical_qty / v_sale_sold_canonical), 2);
    IF v_rec.in_bond_transaction_value IS NULL
       OR abs(v_rec.in_bond_transaction_value - v_t_ex) > v_tolerance THEN
        RAISE EXCEPTION 'GS001_VALIDATION_FAILURE: approved record in_bond_transaction_value does not match the derived T_ex'
            USING ERRCODE = 'P0001';
    END IF;

    v_v8 := COALESCE(v_rec.assessable_value, 0.00)
          + COALESCE(v_rec.basic_customs_duty, 0.00)
          + COALESCE(v_rec.agriculture_infra_cess, 0.00)
          + COALESCE(v_rec.anti_dumping_duty, 0.00)
          + COALESCE(v_rec.safeguard_duty, 0.00)
          + COALESCE(v_rec.countervailing_duty, 0.00)
          + COALESCE(v_rec.social_welfare_surcharge, 0.00)
          + COALESCE(v_rec.national_calamity_contingent_duty, 0.00);

    v_expected_base := GREATEST(v_v8, v_t_ex);
    IF v_rec.customs_igst_taxable_base IS NULL
       OR v_rec.customs_igst_taxable_base <> v_expected_base THEN
        RAISE EXCEPTION 'GS001_VALIDATION_FAILURE: approved record customs_igst_taxable_base does not equal the derived statutory base'
            USING ERRCODE = 'P0001';
    END IF;

    -- Engineering apportionment cross-check (derived; never the primary base).
    SELECT COALESCE(SUM(CASE WHEN d.duty_code NOT IN ('IGST', 'GST_COMPENSATION_CESS')
                             THEN d.confirmed_amount ELSE 0.00 END), 0.00)
           + v_version.cif_assessable_value
    INTO v_cons_v8
    FROM customs_consignment_duty_components d
    WHERE d.tenant_id = p_tenant_id
      AND d.consignment_version_id = v_version.id;

    IF v_rec.provisional_assessment_status = 'FINAL'
       AND abs(round(v_cons_v8 * v_ratio, 2) - v_v8) > 1.00 THEN
        RAISE EXCEPTION 'GS005_REVIEW_REQUIRED: apportioned consignment baseline differs from the clearance baseline by more than 1.00'
            USING ERRCODE = 'P0001';
    END IF;

    -- Idempotency is evaluated after derivation but before the ceiling checks,
    -- so a faithful replay returns the existing allocation rather than failing
    -- as an over-clearance (AUD-14-006).
    SELECT * INTO v_existing
    FROM customs_clearance_allocations
    WHERE tenant_id = p_tenant_id
      AND ex_bond_record_id = p_ex_bond_record_id
      AND allocation_kind = 'CLEARANCE';
    IF FOUND THEN
        IF EXISTS (
            SELECT 1 FROM customs_clearance_allocations r
            WHERE r.tenant_id = v_existing.tenant_id
              AND r.reverses_allocation_id = v_existing.id
        ) THEN
            RAISE EXCEPTION 'GS002_IDEMPOTENT_APPROVAL: ex-bond BoE % was reversed and cannot be cleared again; record a new BoE',
                p_ex_bond_record_id USING ERRCODE = 'P0001';
        END IF;
        IF v_existing.canonical_cleared_quantity = v_canonical_qty
           AND v_existing.consignment_version_id = p_consignment_version_id
           AND v_existing.apportionment_ratio = v_ratio
           AND v_existing.allocated_section_3_8_baseline = v_v8
           AND v_existing.allocated_in_bond_transaction_value = v_t_ex
           AND v_existing.customs_igst_taxable_base = v_expected_base
           AND v_existing.reverses_allocation_id IS NULL THEN
            RETURN v_existing.id;
        ELSE
            RAISE EXCEPTION 'GS001_VALIDATION_FAILURE: ex-bond BoE % already has a different live clearance', p_ex_bond_record_id
                USING ERRCODE = 'P0001';
        END IF;
    END IF;

    SELECT COALESCE(SUM(quantity_signed), 0.000000) INTO v_effective_cleared
    FROM v_consignment_effective_clearance
    WHERE tenant_id = p_tenant_id AND consignment_id = p_consignment_id;

    IF v_effective_cleared + v_canonical_qty > v_version.quantity THEN
        RAISE EXCEPTION 'GS001_VALIDATION_FAILURE: BOE_WAREHOUSING_QUANTITY_EXCEEDED: clearance % plus already cleared % exceeds deposited %',
            v_canonical_qty, v_effective_cleared, v_version.quantity USING ERRCODE = 'P0001';
    END IF;

    SELECT COALESCE(SUM(quantity_signed), 0.000000) INTO v_sale_consumed
    FROM v_consignment_effective_clearance
    WHERE tenant_id = p_tenant_id AND sale_id = p_sale_id;

    IF v_sale_consumed + v_canonical_qty > v_sale_sold_canonical THEN
        RAISE EXCEPTION 'GS005_REVIEW_REQUIRED: SALE_QUANTITY_EXCEEDED_REVIEW: clearance % plus already consumed % exceeds sold % on sale %',
            v_canonical_qty, v_sale_consumed, v_sale_sold_canonical, p_sale_id USING ERRCODE = 'P0001';
    END IF;

    v_idempotency_key := 'CLEARANCE:' || p_ex_bond_record_id::TEXT;

    INSERT INTO customs_clearance_allocations (
        tenant_id, consignment_id, consignment_version_id, ex_bond_record_id, sale_id,
        allocation_kind, reverses_allocation_id,
        cleared_quantity, quantity_uom, canonical_cleared_quantity,
        apportionment_ratio, allocated_section_3_8_baseline,
        allocated_in_bond_transaction_value, customs_igst_taxable_base,
        allocation_method, allocation_idempotency_key, allocated_by
    ) VALUES (
        p_tenant_id, p_consignment_id, p_consignment_version_id, p_ex_bond_record_id, p_sale_id,
        'CLEARANCE', NULL,
        v_rec.cleared_quantity, v_rec.quantity_uom, v_canonical_qty,
        v_ratio, v_v8,
        v_t_ex, v_expected_base,
        v_rec.allocation_method, v_idempotency_key, v_rec.approved_by
    ) RETURNING id INTO v_id;

    RETURN v_id;
END;
$$;

ALTER FUNCTION fn_ledger_append_clearance(VARCHAR, UUID, UUID, UUID, UUID, NUMERIC, VARCHAR, VARCHAR, VARCHAR, JSONB)
    OWNER TO gst_ledger_writer;

-- Compensating reversal. Append-only: never UPDATE the original row.
CREATE OR REPLACE PROCEDURE sp_ledger_reverse_clearance(
    p_tenant_id VARCHAR(64),
    p_allocation_id UUID,
    p_reversal_reason TEXT,
    p_reversed_by VARCHAR(64),
    p_identity_assertion JSONB
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_orig customs_clearance_allocations%ROWTYPE;
    v_consignment_id UUID;
    v_id UUID;
BEGIN
    IF p_tenant_id IS DISTINCT FROM current_setting('app.current_tenant_id', true) THEN
        RAISE EXCEPTION 'GS003_AUTHORIZATION_FAILURE: reversal tenant context mismatch'
            USING ERRCODE = '42501';
    END IF;
    -- Authority comes from the signed assertion, not from any GUC (AUD-15-015).
    PERFORM fn_assert_actor(p_tenant_id, p_reversed_by, p_identity_assertion);
    IF p_reversal_reason IS NULL OR btrim(p_reversal_reason) = '' THEN
        RAISE EXCEPTION 'GS001_VALIDATION_FAILURE: a reversal reason is mandatory'
            USING ERRCODE = 'P0001';
    END IF;

    PERFORM fn_assert_ledger_transaction_context();

    -- consignment_id is NOT NULL and immutable, so it can be read to derive the
    -- lock key. The advisory lock uses exactly the same derivation as the
    -- clearance path and is taken before the idempotency read (AUD-15-002).
    SELECT consignment_id INTO v_consignment_id
    FROM customs_clearance_allocations
    WHERE tenant_id = p_tenant_id AND id = p_allocation_id;

    IF v_consignment_id IS NULL THEN
        RAISE EXCEPTION 'GS001_VALIDATION_FAILURE: allocation % not found', p_allocation_id
            USING ERRCODE = 'P0001';
    END IF;

    PERFORM pg_advisory_xact_lock(fn_ledger_lock_key(p_tenant_id, v_consignment_id));

    SELECT * INTO v_orig
    FROM customs_clearance_allocations
    WHERE tenant_id = p_tenant_id AND id = p_allocation_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'GS001_VALIDATION_FAILURE: allocation % not found', p_allocation_id
            USING ERRCODE = 'P0001';
    END IF;
    IF v_orig.allocation_kind <> 'CLEARANCE' THEN
        RAISE EXCEPTION 'GS001_VALIDATION_FAILURE: only a CLEARANCE row can be reversed'
            USING ERRCODE = 'P0001';
    END IF;

    -- Idempotent: a second reversal request is a no-op.
    SELECT id INTO v_id
    FROM customs_clearance_allocations
    WHERE tenant_id = p_tenant_id AND reverses_allocation_id = p_allocation_id;
    IF FOUND THEN
        RETURN;
    END IF;

    INSERT INTO customs_clearance_allocations (
        tenant_id, consignment_id, consignment_version_id, ex_bond_record_id, sale_id,
        allocation_kind, reverses_allocation_id,
        cleared_quantity, quantity_uom, canonical_cleared_quantity,
        apportionment_ratio, allocated_section_3_8_baseline,
        allocated_in_bond_transaction_value, customs_igst_taxable_base,
        allocation_method, allocation_idempotency_key, allocated_by
    ) VALUES (
        v_orig.tenant_id, v_orig.consignment_id, v_orig.consignment_version_id,
        v_orig.ex_bond_record_id, v_orig.sale_id,
        'REVERSAL', v_orig.id,
        v_orig.cleared_quantity, v_orig.quantity_uom, v_orig.canonical_cleared_quantity,
        v_orig.apportionment_ratio, v_orig.allocated_section_3_8_baseline,
        v_orig.allocated_in_bond_transaction_value, v_orig.customs_igst_taxable_base,
        v_orig.allocation_method, 'REVERSAL:' || v_orig.id::TEXT, p_reversed_by
    ) RETURNING id INTO v_id;
END;
$$;

ALTER PROCEDURE sp_ledger_reverse_clearance(VARCHAR, UUID, TEXT, VARCHAR, JSONB)
    OWNER TO gst_ledger_writer;

-- Append-only guards. They protect the table even from its owner and from a
-- future SECURITY DEFINER path that forgets to respect the privileges.
CREATE OR REPLACE FUNCTION trg_customs_allocations_append_only()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
BEGIN
    RAISE EXCEPTION 'GS003_AUTHORIZATION_FAILURE: customs_clearance_allocations is append-only; use sp_ledger_reverse_clearance (attempted %)', TG_OP
        USING ERRCODE = '42501';
END;
$$;

CREATE TRIGGER trg_customs_allocations_no_update
BEFORE UPDATE ON customs_clearance_allocations
FOR EACH ROW EXECUTE FUNCTION trg_customs_allocations_append_only();

CREATE TRIGGER trg_customs_allocations_no_delete
BEFORE DELETE ON customs_clearance_allocations
FOR EACH ROW EXECUTE FUNCTION trg_customs_allocations_append_only();

CREATE TRIGGER trg_customs_allocations_no_truncate
BEFORE TRUNCATE ON customs_clearance_allocations
FOR EACH STATEMENT EXECUTE FUNCTION trg_customs_allocations_append_only();

-- Assessment versions are immutable except for forward status transitions.
CREATE OR REPLACE FUNCTION trg_consignment_version_guard()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'GS003_AUTHORIZATION_FAILURE: consignment assessment versions are immutable; append a new version'
            USING ERRCODE = '42501';
    END IF;
    IF TG_OP = 'TRUNCATE' THEN
        RAISE EXCEPTION 'GS003_AUTHORIZATION_FAILURE: consignment assessment versions cannot be truncated'
            USING ERRCODE = '42501';
    END IF;

    IF (to_jsonb(NEW) - 'assessment_status') IS DISTINCT FROM (to_jsonb(OLD) - 'assessment_status') THEN
        RAISE EXCEPTION 'GS003_AUTHORIZATION_FAILURE: only assessment_status may change on a consignment version; append a new version'
            USING ERRCODE = '42501';
    END IF;
    IF OLD.assessment_status = 'SUPERSEDED' THEN
        RAISE EXCEPTION 'GS003_AUTHORIZATION_FAILURE: a SUPERSEDED version is terminal'
            USING ERRCODE = '42501';
    END IF;
    IF NEW.assessment_status = 'PROVISIONAL' AND OLD.assessment_status <> 'PROVISIONAL' THEN
        RAISE EXCEPTION 'GS003_AUTHORIZATION_FAILURE: assessment_status cannot move back to PROVISIONAL'
            USING ERRCODE = '42501';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_consignment_version_no_delete
BEFORE DELETE ON customs_bonded_consignment_versions
FOR EACH ROW EXECUTE FUNCTION trg_consignment_version_guard();

CREATE TRIGGER trg_consignment_version_no_truncate
BEFORE TRUNCATE ON customs_bonded_consignment_versions
FOR EACH STATEMENT EXECUTE FUNCTION trg_consignment_version_guard();

CREATE TRIGGER trg_consignment_version_guard
BEFORE UPDATE ON customs_bonded_consignment_versions
FOR EACH ROW EXECUTE FUNCTION trg_consignment_version_guard();

-- Forward-reference foreign keys from document_records to the consignment tables.
ALTER TABLE document_records
    ADD CONSTRAINT fk_record_consignment FOREIGN KEY (tenant_id, consignment_id)
        REFERENCES customs_bonded_consignments(tenant_id, id) ON DELETE RESTRICT,
    ADD CONSTRAINT fk_record_consignment_version FOREIGN KEY (tenant_id, consignment_version_id)
        REFERENCES customs_bonded_consignment_versions(tenant_id, id) ON DELETE RESTRICT;

-- ----------------------------------------------------------------------------
-- Approval trigger attachment (AUD-14-001)
-- ----------------------------------------------------------------------------
-- The validator function existed in v3.3 but no CREATE TRIGGER attached it, so
-- no database enforcement occurred. It is attached here, narrowly, to the
-- SIGNED_OFF -> APPROVED transition only. Firing on every UPDATE would block
-- legitimate pre-approval edits and would duplicate the INSERT-time checks.
CREATE TRIGGER trg_document_records_validate_child_lines_on_approval
BEFORE UPDATE OF processing_status ON document_records
FOR EACH ROW
WHEN (NEW.processing_status = 'APPROVED' AND OLD.processing_status = 'SIGNED_OFF')
EXECUTE FUNCTION trg_document_records_validate_child_lines_on_approval();

-- Ledger append attachment (AUD-15-001).
-- The write is deliberately AFTER: append re-reads the persisted APPROVED row
-- and derives every financial value from it, so it cannot run from a BEFORE
-- trigger (which still sees the SIGNED_OFF tuple). An exception here aborts the
-- approval UPDATE and its transaction, so the record and the ledger remain
-- atomic. The trigger is SECURITY INVOKER; the INSERT itself happens inside
-- fn_ledger_append_clearance, owned by gst_ledger_writer.
CREATE OR REPLACE FUNCTION trg_document_records_append_clearance_on_approval()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
DECLARE
    v_sale document_warehousing_sales%ROWTYPE;
BEGIN
    IF NEW.is_warehoused_goods_sale IS NOT TRUE THEN
        RETURN NULL;
    END IF;
    IF NEW.consignment_id IS NULL OR NEW.approved_by IS NULL THEN
        RAISE EXCEPTION 'GS003_AUTHORIZATION_FAILURE: an ex-bond approval requires a consignment and an approver'
            USING ERRCODE = '42501';
    END IF;

    PERFORM fn_assert_ledger_transaction_context();
    PERFORM pg_advisory_xact_lock(fn_ledger_lock_key(NEW.tenant_id, NEW.consignment_id));

    -- The partial unique index uq_tenant_consignment_last_sale makes this
    -- selection deterministic: at most one VERIFIED last sale exists.
    SELECT * INTO v_sale
    FROM document_warehousing_sales
    WHERE tenant_id = NEW.tenant_id
      AND consignment_id = NEW.consignment_id
      AND sale_status = 'VERIFIED'
      AND is_last_transaction = TRUE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'GS005_REVIEW_REQUIRED: AMBIGUOUS_SALE_ATTRIBUTION: no verified last sale on consignment %',
            NEW.consignment_id USING ERRCODE = 'P0001';
    END IF;

    PERFORM fn_ledger_append_clearance(
        NEW.tenant_id, NEW.consignment_id, NEW.consignment_version_id,
        NEW.id, v_sale.id, NEW.cleared_quantity, NEW.quantity_uom,
        NEW.allocation_method, NEW.approved_by, fn_transaction_identity_assertion()
    );
    RETURN NULL;
END;
$$;

CREATE TRIGGER trg_document_records_append_clearance_on_approval
AFTER UPDATE OF processing_status ON document_records
FOR EACH ROW
WHEN (NEW.processing_status = 'APPROVED' AND OLD.processing_status = 'SIGNED_OFF')
EXECUTE FUNCTION trg_document_records_append_clearance_on_approval();

-- Complete transition guard (AUD-14-001). Without this, a caller could move
-- NEEDS_REVIEW -> APPROVED directly and the validator (scoped to SIGNED_OFF)
-- would never run. The allowed edges match Section 6.1 exactly.
CREATE OR REPLACE FUNCTION trg_document_records_enforce_transition()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
BEGIN
    IF NEW.processing_status IS NOT DISTINCT FROM OLD.processing_status THEN
        RETURN NEW;
    END IF;
    IF (OLD.processing_status = 'EXTRACTED'             AND NEW.processing_status = 'VALIDATING')
    OR (OLD.processing_status = 'VALIDATING'            AND NEW.processing_status IN ('VALIDATED', 'NEEDS_REVIEW'))
    OR (OLD.processing_status = 'NEEDS_REVIEW'          AND NEW.processing_status IN ('VALIDATING', 'SIGNED_OFF', 'REJECTED'))
    OR (OLD.processing_status = 'VALIDATED'             AND NEW.processing_status IN ('SIGNED_OFF', 'NEEDS_REVIEW'))
    OR (OLD.processing_status = 'SIGNED_OFF'            AND NEW.processing_status IN ('APPROVED', 'REJECTED', 'VALIDATING'))
    OR (OLD.processing_status = 'APPROVED'              AND NEW.processing_status = 'DUPLICATE_REVIEW')
    -- AUD-15-007: DUPLICATE_REVIEW cannot return to APPROVED. The only exits
    -- are a fresh sign-off (which re-enters the full validator and four-eyes
    -- path at SIGNED_OFF -> APPROVED) or rejection.
    OR (OLD.processing_status = 'DUPLICATE_REVIEW'      AND NEW.processing_status IN ('SIGNED_OFF', 'REJECTED')) THEN
        RETURN NEW;
    END IF;
    RAISE EXCEPTION 'GS001_VALIDATION_FAILURE: illegal processing_status transition % -> % on record %',
        OLD.processing_status, NEW.processing_status, OLD.id USING ERRCODE = 'P0001';
END;
$$;

CREATE TRIGGER trg_document_records_enforce_transition
BEFORE UPDATE OF processing_status ON document_records
FOR EACH ROW EXECUTE FUNCTION trg_document_records_enforce_transition();

-- ----------------------------------------------------------------------------
-- Static catalog assertion (SPECIFIED; run by CI after migration, not at runtime)
-- ----------------------------------------------------------------------------
-- A migration post-condition must fail if either approval trigger is absent or
-- disabled:
--
--   SELECT t.tgname, t.tgenabled
--   FROM pg_trigger t
--   JOIN pg_class c ON c.oid = t.tgrelid
--   JOIN pg_namespace n ON n.oid = c.relnamespace
--   WHERE n.nspname = 'public'
--     AND c.relname = 'document_records'
--     AND t.tgname IN (
--         'trg_document_records_validate_child_lines_on_approval',
--         'trg_document_records_append_clearance_on_approval'
--     )
--     AND t.tgenabled <> 'D';
--
-- Expected result: exactly two rows, one per trigger. Zero rows or a disabled
-- trigger fails the migration. This assertion is SPECIFIED (UNEXECUTED).
""")

    # 9. Document Validation Issues & Document Audit Log
    op.execute(r"""-- 7. Validation Issues & Audit Log (Append-Only Non-Cascading Audit)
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

CREATE TRIGGER trg_valissues_freeze_on_parent_approved
BEFORE INSERT OR UPDATE OR DELETE ON document_validation_issues
FOR EACH ROW EXECUTE FUNCTION trg_child_records_lock_and_verify_parent_approval();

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
""")

    # 10. Row-Level Security (RLS) Enablement, Forcing & Tenant Isolation Policies
    op.execute(r"""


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








ALTER TABLE tenant_gstin_annual_returns ENABLE ROW LEVEL SECURITY;
ALTER TABLE tenant_gstin_annual_returns FORCE ROW LEVEL SECURITY;
ALTER TABLE document_warehousing_sales ENABLE ROW LEVEL SECURITY;
ALTER TABLE document_warehousing_sales FORCE ROW LEVEL SECURITY;
ALTER TABLE customs_bonded_consignments ENABLE ROW LEVEL SECURITY;
ALTER TABLE customs_bonded_consignments FORCE ROW LEVEL SECURITY;
ALTER TABLE customs_clearance_allocations ENABLE ROW LEVEL SECURITY;
ALTER TABLE customs_clearance_allocations FORCE ROW LEVEL SECURITY;

ALTER TABLE customs_bonded_consignment_versions ENABLE ROW LEVEL SECURITY;
ALTER TABLE customs_bonded_consignment_versions FORCE ROW LEVEL SECURITY;

ALTER TABLE customs_consignment_lines ENABLE ROW LEVEL SECURITY;
ALTER TABLE customs_consignment_lines FORCE ROW LEVEL SECURITY;

ALTER TABLE customs_consignment_duty_components ENABLE ROW LEVEL SECURITY;
ALTER TABLE customs_consignment_duty_components FORCE ROW LEVEL SECURITY;

ALTER TABLE document_versions ENABLE ROW LEVEL SECURITY;
ALTER TABLE document_versions FORCE ROW LEVEL SECURITY;

ALTER TABLE duty_head_rule_versions ENABLE ROW LEVEL SECURITY;
ALTER TABLE duty_head_rule_versions FORCE ROW LEVEL SECURITY;

ALTER TABLE customs_duty_applicability ENABLE ROW LEVEL SECURITY;
ALTER TABLE customs_duty_applicability FORCE ROW LEVEL SECURITY;

-- Global reference tables have no tenant column. They are readable by both the
-- runtime and the ledger writer; writes remain migration-only (no policy for writes).
ALTER TABLE duty_head_registry ENABLE ROW LEVEL SECURITY;
ALTER TABLE duty_head_registry FORCE ROW LEVEL SECURITY;

-- Tenant-scoped aggregate legal state (AUD-15-022). Maintained exclusively by
-- trg_duty_head_rule_versions_sync_state; runtime roles hold SELECT only.
ALTER TABLE duty_head_tenant_legal_state ENABLE ROW LEVEL SECURITY;
ALTER TABLE duty_head_tenant_legal_state FORCE ROW LEVEL SECURITY;

-- Identity verification material (AUD-15-015). No runtime role has any grant on
-- either table; only the SECURITY DEFINER verifier reads/writes them.

ALTER TABLE unit_of_measure ENABLE ROW LEVEL SECURITY;
ALTER TABLE unit_of_measure FORCE ROW LEVEL SECURITY;

-- 2. Define Tenant Isolation Policies
-- Global Tenant/User Tables: Read restricted to authenticated session tenant & its roster (SEC-002)
    USING (id = current_setting('app.current_tenant_id', true));

    USING (id IN (
        SELECT tm.user_id FROM tenant_memberships tm
        WHERE tm.tenant_id = current_setting('app.current_tenant_id', true)
    ));

-- Tenant Memberships: SELECT only for gst_app_user; mutations handled via sp_admin_update_membership_role
    USING (tenant_id = current_setting('app.current_tenant_id', true));

-- Schema Owner Administrative Policies (SEC-005 / SEC-010 Hardened: Resolves FORCE RLS Lockout with Tenant Scoping)
-- Since gst_schema_owner is NOLOGIN, no direct logins can occur.
-- Only SECURITY DEFINER procedures owned by gst_schema_owner execute under this context.
-- Tenant-scoped policies prevent cross-tenant leakage during administrative procedures.
    FOR ALL TO gst_schema_owner
    USING (tenant_id = current_setting('app.current_tenant_id', true))
    WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));

    FOR ALL TO gst_schema_owner
    USING (tenant_id = current_setting('app.current_tenant_id', true))
    WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));

-- Global users identity policy for gst_schema_owner (allows sp_admin_invite_member to check/insert global user records)
    FOR ALL TO gst_schema_owner
    USING (true)
    WITH CHECK (true);

-- AUD-15-007: SECURITY DEFINER procedures owned by gst_schema_owner write these
-- tables. FORCE RLS applies to the owner too, so the definer path needs its own
-- tenant-scoped policy; without it the promotion/duplicate-review procedures
-- cannot persist their audit rows.
CREATE POLICY admin_schema_owner_records_policy ON document_records
    FOR ALL TO gst_schema_owner
    USING (tenant_id = current_setting('app.current_tenant_id', true))
    WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));

CREATE POLICY admin_schema_owner_valissues_policy ON document_validation_issues
    FOR ALL TO gst_schema_owner
    USING (tenant_id = current_setting('app.current_tenant_id', true))
    WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));

CREATE POLICY admin_schema_owner_auditlog_policy ON document_audit_log
    FOR ALL TO gst_schema_owner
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

CREATE POLICY tenant_warehousingsales_policy ON document_warehousing_sales FOR ALL TO gst_app_user
    USING (tenant_id = current_setting('app.current_tenant_id', true))
    WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));

CREATE POLICY tenant_consignments_policy ON customs_bonded_consignments FOR ALL TO gst_app_user
    USING (tenant_id = current_setting('app.current_tenant_id', true))
    WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));

-- Ex-Bond ledger: the runtime may read but never write directly (AUD-14-003).
CREATE POLICY tenant_clearance_alloc_select_policy ON customs_clearance_allocations
    FOR SELECT TO gst_app_user
    USING (tenant_id = current_setting('app.current_tenant_id', true));

-- The ledger writer sees and appends only within the transaction's tenant.
CREATE POLICY ledger_writer_allocations_policy ON customs_clearance_allocations
    FOR ALL TO gst_ledger_writer
    USING (tenant_id = current_setting('app.current_tenant_id', true))
    WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));

CREATE POLICY ledger_writer_consignments_select_policy ON customs_bonded_consignments
    FOR SELECT TO gst_ledger_writer
    USING (tenant_id = current_setting('app.current_tenant_id', true));

CREATE POLICY ledger_writer_consignment_versions_select_policy ON customs_bonded_consignment_versions
    FOR SELECT TO gst_ledger_writer
    USING (tenant_id = current_setting('app.current_tenant_id', true));

CREATE POLICY ledger_writer_sales_select_policy ON document_warehousing_sales
    FOR SELECT TO gst_ledger_writer
    USING (tenant_id = current_setting('app.current_tenant_id', true));

-- The append path re-derives the consignment apportionment baseline, so the
-- writer needs read-only visibility of the assessed duty components. Both the
-- table and this policy are FORCE RLS, so omitting either would fail closed.
CREATE POLICY ledger_writer_consignment_duty_select_policy
    ON customs_consignment_duty_components
    FOR SELECT TO gst_ledger_writer
    USING (tenant_id = current_setting('app.current_tenant_id', true));

-- AUD-15-001: the append path re-reads the APPROVED BoE to derive every
-- financial value, so the writer needs SELECT on the columns it verifies. It
-- never needs UPDATE: the record is already frozen when the ledger append runs.
CREATE POLICY ledger_writer_records_select_policy ON document_records
    FOR SELECT TO gst_ledger_writer
    USING (tenant_id = current_setting('app.current_tenant_id', true));

CREATE POLICY ledger_writer_uom_select_policy ON unit_of_measure
    FOR SELECT TO gst_ledger_writer
    USING (TRUE);

CREATE POLICY tenant_consignment_versions_policy ON customs_bonded_consignment_versions
    FOR ALL TO gst_app_user
    USING (tenant_id = current_setting('app.current_tenant_id', true))
    WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));

CREATE POLICY tenant_consignment_lines_policy ON customs_consignment_lines
    FOR ALL TO gst_app_user
    USING (tenant_id = current_setting('app.current_tenant_id', true))
    WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));

CREATE POLICY tenant_consignment_duty_policy ON customs_consignment_duty_components
    FOR ALL TO gst_app_user
    USING (tenant_id = current_setting('app.current_tenant_id', true))
    WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));

CREATE POLICY tenant_document_versions_policy ON document_versions
    FOR ALL TO gst_app_user
    USING (tenant_id = current_setting('app.current_tenant_id', true))
    WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));

CREATE POLICY tenant_duty_rule_versions_select_policy ON duty_head_rule_versions
    FOR SELECT TO gst_app_user
    USING (tenant_id = current_setting('app.current_tenant_id', true));

CREATE POLICY tenant_duty_applicability_select_policy ON customs_duty_applicability
    FOR SELECT TO gst_app_user
    USING (tenant_id = current_setting('app.current_tenant_id', true));

CREATE POLICY reference_duty_registry_select_policy ON duty_head_registry
    FOR SELECT TO gst_app_user
    USING (TRUE);

-- The owner policy exists because the sync trigger runs as the migration role
-- (a member of gst_schema_owner) while seeding/reviewing rule versions. Tenants
-- can never write this table: no INSERT/UPDATE/DELETE grant is issued to them.
CREATE POLICY owner_legal_state_policy ON duty_head_tenant_legal_state
    FOR ALL TO gst_schema_owner, gst_migrator
    USING (TRUE)
    WITH CHECK (TRUE);

CREATE POLICY tenant_legal_state_select_policy ON duty_head_tenant_legal_state
    FOR SELECT TO gst_app_user
    USING (tenant_id = current_setting('app.current_tenant_id', true));

CREATE POLICY ledger_writer_legal_state_select_policy ON duty_head_tenant_legal_state
    FOR SELECT TO gst_ledger_writer
    USING (tenant_id = current_setting('app.current_tenant_id', true));

-- Identity tables: owner/migrator administer keys; the verifier role reads keys
-- and consumes nonces. There is deliberately no policy for gst_app_user or
-- gst_ledger_writer, so FORCE RLS denies them even if a grant is added later.
    FOR ALL TO gst_schema_owner, gst_migrator
    USING (TRUE) WITH CHECK (TRUE);
    FOR SELECT TO gst_identity_verifier
    USING (TRUE);

    FOR ALL TO gst_schema_owner, gst_migrator
    USING (TRUE) WITH CHECK (TRUE);
    FOR ALL TO gst_identity_verifier
    USING (TRUE) WITH CHECK (TRUE);

CREATE POLICY reference_uom_select_policy ON unit_of_measure
    FOR SELECT TO gst_app_user
    USING (TRUE);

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

    USING (tenant_id = current_setting('app.current_tenant_id', true))
    WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));

    USING (tenant_id = current_setting('app.current_tenant_id', true))
    WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));

    USING (tenant_id = current_setting('app.current_tenant_id', true))
    WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));

    USING (tenant_id = current_setting('app.current_tenant_id', true))
    WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));

    USING (tenant_id = current_setting('app.current_tenant_id', true))
    WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));

    USING (tenant_id = current_setting('app.current_tenant_id', true))
    WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));

CREATE POLICY tenant_annual_returns_policy ON tenant_gstin_annual_returns FOR ALL TO gst_app_user
    USING (tenant_id = current_setting('app.current_tenant_id', true))
    WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));

    USING (tenant_id = current_setting('app.current_tenant_id', true));

-- 3. Granular Least-Privilege Grants (SEC-002 / SEC-010 / AUD-14-003 Hardened)""")

    # 11. Reference Seed Data (duty_head_registry, unit_of_measure)
    op.execute(r"""-- Seed standard duty head registry
INSERT INTO duty_head_registry (
    duty_code, legacy_alias, duty_class, statutory_instrument, legal_verification_state
)
VALUES
    ('CGST', NULL, 'GST', 'CGST Act 2017 s.9', 'LEGAL_VERIFICATION_PENDING'),
    ('SGST', NULL, 'GST', 'State SGST Acts s.9', 'LEGAL_VERIFICATION_PENDING'),
    ('UTGST', NULL, 'GST', 'UTGST Act 2017 s.7', 'LEGAL_VERIFICATION_PENDING'),
    ('IGST', NULL, 'GST', 'IGST Act 2017 s.5; CTA 1975 s.3(7)', 'LEGAL_VERIFICATION_PENDING'),
    ('GST_COMPENSATION_CESS', 'COMPENSATION_CESS', 'GST_CESS',
     'GST (Compensation to States) Act 2017', 'LEGAL_VERIFICATION_PENDING'),
    ('BASIC_CUSTOMS_DUTY', 'BCD', 'CUSTOMS_DUTY',
     'Customs Act 1962 s.12; CTA 1975 First Schedule', 'LEGAL_VERIFICATION_PENDING'),
    ('SOCIAL_WELFARE_SURCHARGE', 'SWS', 'CUSTOMS_SURCHARGE',
     'Finance Act 2018 s.110', 'LEGAL_VERIFICATION_PENDING'),
    ('AGRICULTURE_INFRA_CESS', 'AIDC', 'CUSTOMS_CESS',
     'Finance Act 2021 s.124; Notification 11/2021-Customs', 'LEGAL_VERIFICATION_PENDING'),
    ('ANTI_DUMPING_DUTY', 'ADD', 'TRADE_REMEDY',
     'CTA 1975 s.9A', 'LEGAL_VERIFICATION_PENDING'),
    ('SAFEGUARD_DUTY', 'SAFEGUARD', 'TRADE_REMEDY',
     'CTA 1975 s.8B', 'LEGAL_VERIFICATION_PENDING'),
    ('COUNTERVAILING_DUTY', 'CVD', 'TRADE_REMEDY',
     'CTA 1975 s.9', 'LEGAL_VERIFICATION_PENDING'),
    ('NATIONAL_CALAMITY_CONTINGENT_DUTY', 'NCCD', 'CUSTOMS_CESS',
     'Finance Act 2001 s.136', 'LEGAL_VERIFICATION_PENDING'),
    ('OTHER_STATUTORY_CUSTOMS_LEVY', NULL, 'RESIDUAL',
     'Residual Statutory Levy', 'DESIGNED')
ON CONFLICT (duty_code) DO NOTHING;

-- Seed standard Unit of Measure (UoM)
INSERT INTO unit_of_measure (
    uom_code, dimension, factor_to_canonical, canonical_uom, precision_scale, source,
    verification_state
)
VALUES
    ('KGS', 'MASS', 1.000000, 'KGS', 3, 'Customs Tariff Act 1975', 'STATICALLY_REVIEWED'),
    ('MTS', 'MASS', 1000.000000, 'KGS', 3, 'Customs Tariff Act 1975', 'STATICALLY_REVIEWED'),
    ('GMS', 'MASS', 0.001000, 'KGS', 3, 'Customs Tariff Act 1975', 'STATICALLY_REVIEWED'),
    ('LTR', 'VOLUME', 1.000000, 'LTR', 3, 'Customs Tariff Act 1975', 'STATICALLY_REVIEWED'),
    ('KLR', 'VOLUME', 1000.000000, 'LTR', 3, 'Customs Tariff Act 1975', 'STATICALLY_REVIEWED'),
    ('NOS', 'COUNT', 1.000000, 'NOS', 0, 'Customs Tariff Act 1975', 'STATICALLY_REVIEWED'),
    ('PCS', 'COUNT', 1.000000, 'NOS', 0, 'Customs Tariff Act 1975', 'STATICALLY_REVIEWED')
ON CONFLICT (uom_code) DO NOTHING;""")

    # 12. Privilege Grants & Revocations (Least Privilege)
    op.execute(r"""-- Statutory reference registries: seeded by migration, read-only at runtime.
-- ALL TABLES includes views, so the diagnostic view is granted explicitly here.
GRANT SELECT ON
    duty_head_registry,
    duty_head_rule_versions,
    customs_duty_applicability,
    duty_head_tenant_legal_state,
    v_duty_head_legal_state,
    unit_of_measure
TO gst_app_user;

-- Phase 1A Operational Document Processing Tables (SELECT, INSERT, UPDATE)
GRANT SELECT, INSERT, UPDATE ON
    documents,
    document_record_lines,
    document_line_tax_components,
    document_record_tax_components,
    document_validation_issues,
    tenant_gstin_annual_returns,
    document_warehousing_sales,
    customs_bonded_consignments,
    customs_bonded_consignment_versions,
    customs_consignment_lines
TO gst_app_user;

-- AUD-15-007: document_records is the statutorily decisive row, so it does not
-- receive table-wide UPDATE. The runtime may insert it once and update only the
-- explicitly listed candidate/evidence, workflow and decision columns. The
-- record's identity, document binding, category, financial year, clearance
-- binding and cleared-quantity/UoM identity are insert-only: an approval cannot
-- be re-pointed to another document, category or consignment afterwards.
GRANT SELECT, INSERT ON document_records TO gst_app_user;
GRANT UPDATE (
    overall_confidence,
    supplier_gstin, recipient_gstin, invoice_number, invoice_date, place_of_supply,
    foreign_currency_code, foreign_currency_amount, exchange_rate,
    exchange_rate_source, exchange_rate_date,
    port_code, boe_number, boe_date,
    assessable_value, basic_customs_duty, agriculture_infra_cess, anti_dumping_duty,
    safeguard_duty, countervailing_duty, social_welfare_surcharge,
    national_calamity_contingent_duty, other_statutory_customs_levies,
    commercial_port_terminal_charges, customs_other_charges,
    customs_igst_taxable_base, igst, customs_compensation_cess,
    total_customs_duty_payable, total_landed_cost,
    boe_total_semantic_type, boe_total_source_document, boe_total_provenance_verified,
    boe_total_candidate_id, boe_total_source_page, boe_total_bounding_box,
    boe_total_verified_by, boe_total_verified_at, boe_total_verification_decision,
    in_bond_transaction_value, allocation_method,
    last_sale_invoice_number, last_sale_invoice_date, last_sale_seller_name,
    in_bond_sale_chain_depth,
    provisional_assessment_status, provisional_pd_bond_reference,
    final_assessment_order_number, final_assessment_date, differential_duty_amount,
    gstr2b_itc_available, gstr2b_ineligibility_reason, supplier_filing_date,
    gstr1_filing_period, original_invoice_number, original_invoice_date,
    recipient_itc_eligibility,
    recipient_gstr9_return_id, recipient_gstr9_filed_date,
    recipient_gstr9_filing_status, recipient_gstr9_arn,
    recipient_gstr9_verified_at, recipient_gstr9_verified_by,
    cancellation_order_date, effective_cancellation_date, revocation_order_date,
    revocation_order_number, revocation_restoration_effective_date,
    section_39_claim_filing_date,
    statutory_retention_due_date, is_under_dispute_or_proceeding,
    proceeding_reference, disposal_order_date, retention_until_date,
    disposal_order_number, disposal_proceeding_authority,
    disposal_order_pdf_sha256, disposal_verified_by, disposal_verified_at,
    taxability, liability_mechanism, supplier_status, supply_context,
    tax_payment_route,
    taxable_value, cgst, sgst, utgst, cess,
    extracted_round_off, calculated_residual, round_off, invoice_total,
    processing_status, approved_snapshot,
    reviewed_by, reviewed_at, signed_off_by, signed_off_at,
    approved_by, approved_at, approval_reason,
    approval_idempotency_key, approval_request_hash,
    -- duplicate_review_notes is intentionally absent: it is written only by the
    -- control-plane definer procedure (AUD-15-007).
    updated_at
) ON document_records TO gst_app_user;

-- AUD-15-005: candidate evidence columns are append-only. The runtime may insert
-- extracted evidence and advance the review decision, and nothing else.
GRANT SELECT, INSERT ON document_field_candidates TO gst_app_user;
GRANT UPDATE (verification_decision, verification_decided_by, verification_decided_at)
    ON document_field_candidates TO gst_app_user;

-- Capture-only tables: rows are appended; no runtime rewrite of confirmed amounts.
GRANT SELECT, INSERT ON
    customs_consignment_duty_components,
    document_versions
TO gst_app_user;

-- Only the active flag may be lowered when a successor version is inserted.
GRANT UPDATE (is_active) ON document_versions TO gst_app_user;

-- Phase 1A Append-Only Financial Logs & Corrections (SELECT, INSERT only)
GRANT SELECT, INSERT ON
    document_audit_log,
    document_field_corrections
TO gst_app_user;

-- The ex-bond ledger is READ-ONLY to the runtime. There is no INSERT, UPDATE,
-- DELETE or TRUNCATE grant. Writes go through the SECURITY DEFINER functions
-- below, owned by gst_ledger_writer (AUD-14-003 / AUD-14-023).
GRANT SELECT ON customs_clearance_allocations TO gst_app_user;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON customs_clearance_allocations FROM gst_app_user;

-- Identity verifier role (AUD-15-015). It can read keys, consume nonces and
-- execute its own verifier function. It has no access to any business table.

-- Ledger writer role: append-only access to the ledger, read access to the
-- objects the append path must verify. No UPDATE, DELETE or TRUNCATE anywhere.
GRANT USAGE ON SCHEMA public TO gst_ledger_writer;
GRANT SELECT, INSERT ON customs_clearance_allocations TO gst_ledger_writer;
GRANT SELECT ON
    customs_bonded_consignments,
    customs_bonded_consignment_versions,
    customs_consignment_duty_components,
    document_warehousing_sales,
    duty_head_registry,
    duty_head_rule_versions,
    customs_duty_applicability,
    duty_head_tenant_legal_state,
    v_duty_head_legal_state,
    unit_of_measure
TO gst_ledger_writer;

-- AUD-15-001: column-level SELECT only. The derivation reads these fields and
-- nothing else; the writer cannot see free-text, identity or evidence columns.
GRANT SELECT (
    tenant_id, id, record_category, processing_status, is_warehoused_goods_sale,
    consignment_id, consignment_version_id, cleared_quantity, quantity_uom,
    provisional_assessment_status,
    assessable_value, basic_customs_duty, agriculture_infra_cess,
    anti_dumping_duty, safeguard_duty, countervailing_duty,
    social_welfare_surcharge, national_calamity_contingent_duty,
    in_bond_transaction_value, customs_igst_taxable_base
) ON document_records TO gst_ledger_writer;

-- AUD-15-003: the derived-balance views are security_invoker, so each caller
-- needs SELECT on the view itself in addition to the underlying tables.
GRANT SELECT ON
    v_consignment_effective_clearance,
    v_consignment_balance,
    v_sale_effective_consumption
TO gst_app_user, gst_ledger_writer;

-- Function execution. Each entry point is granted explicitly; the ledger write
-- entry points are removed from PUBLIC so no role inherits them implicitly.
REVOKE ALL ON FUNCTION fn_ledger_append_clearance(
    VARCHAR, UUID, UUID, UUID, UUID, NUMERIC, VARCHAR, VARCHAR, VARCHAR, JSONB)
    FROM PUBLIC;
REVOKE ALL ON PROCEDURE sp_ledger_reverse_clearance(VARCHAR, UUID, TEXT, VARCHAR, JSONB) FROM PUBLIC;
-- AUD-15-022 maintenance helpers are migration/trigger infrastructure only.
REVOKE ALL ON FUNCTION fn_legal_state_rank(TEXT) FROM PUBLIC;
REVOKE ALL ON FUNCTION fn_refresh_tenant_legal_state(VARCHAR, VARCHAR) FROM PUBLIC;
-- AUD-15-002 / AUD-15-003 serialization helpers. The approval validator runs as
-- the invoker, so gst_app_user needs EXECUTE; the ledger writer is the definer.
REVOKE ALL ON FUNCTION fn_ledger_lock_key(VARCHAR, UUID) FROM PUBLIC;
REVOKE ALL ON FUNCTION fn_assert_ledger_transaction_context() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION fn_ledger_lock_key(VARCHAR, UUID) TO gst_app_user, gst_ledger_writer;
GRANT EXECUTE ON FUNCTION fn_assert_ledger_transaction_context() TO gst_app_user, gst_ledger_writer;
-- AUD-15-015. fn_assert_actor is SECURITY INVOKER, so its callers also need
-- EXECUTE on the SECURITY DEFINER verifier it calls.
REVOKE ALL ON FUNCTION fn_verify_identity_assertion(VARCHAR, VARCHAR, JSONB) FROM PUBLIC;
REVOKE ALL ON FUNCTION fn_assert_actor(VARCHAR, VARCHAR, JSONB) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION fn_verify_identity_assertion(VARCHAR, VARCHAR, JSONB)
    TO gst_app_user, gst_ledger_writer;
GRANT EXECUTE ON FUNCTION fn_assert_actor(VARCHAR, VARCHAR, JSONB)
    TO gst_app_user, gst_ledger_writer;
REVOKE ALL ON FUNCTION fn_transaction_identity_assertion() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION fn_transaction_identity_assertion()
    TO gst_app_user, gst_ledger_writer;
GRANT EXECUTE ON FUNCTION fn_convert_quantity(NUMERIC, VARCHAR, VARCHAR)
    TO gst_app_user, gst_ledger_writer;
GRANT EXECUTE ON FUNCTION fn_resolve_customs_duty_applicability(VARCHAR, VARCHAR, DATE)
    TO gst_app_user;
GRANT EXECUTE ON FUNCTION fn_validate_customs_boe_approval(document_records, NUMERIC, NUMERIC)
    TO gst_app_user;
GRANT EXECUTE ON FUNCTION fn_ledger_append_clearance(
    VARCHAR, UUID, UUID, UUID, UUID, NUMERIC, VARCHAR, VARCHAR, VARCHAR, JSONB)
    TO gst_app_user;
GRANT EXECUTE ON PROCEDURE sp_ledger_reverse_clearance(VARCHAR, UUID, TEXT, VARCHAR, JSONB)
    TO gst_app_user;

-- Phase 1B Canonical Ledger Target Specifications (DEFERRED GRANTS)""")


def downgrade() -> None:
    # Drop in reverse dependency order
    op.execute("DROP VIEW IF EXISTS v_sale_effective_consumption CASCADE;")
    op.execute("DROP VIEW IF EXISTS v_consignment_balance CASCADE;")
    op.execute("DROP VIEW IF EXISTS v_consignment_effective_clearance CASCADE;")
    op.execute("DROP VIEW IF EXISTS v_duty_head_legal_state CASCADE;")

    op.execute("DROP TABLE IF EXISTS document_audit_log CASCADE;")
    op.execute("DROP TABLE IF EXISTS document_validation_issues CASCADE;")
    op.execute("DROP TABLE IF EXISTS customs_clearance_allocations CASCADE;")
    op.execute("DROP TABLE IF EXISTS document_warehousing_sales CASCADE;")
    op.execute("DROP TABLE IF EXISTS customs_consignment_duty_components CASCADE;")
    op.execute("DROP TABLE IF EXISTS customs_consignment_lines CASCADE;")
    op.execute("DROP TABLE IF EXISTS customs_bonded_consignment_versions CASCADE;")
    op.execute("DROP TABLE IF EXISTS customs_bonded_consignments CASCADE;")

    op.execute("DROP TABLE IF EXISTS document_line_tax_components CASCADE;")
    op.execute("DROP TABLE IF EXISTS document_record_tax_components CASCADE;")
    op.execute("DROP TABLE IF EXISTS document_field_corrections CASCADE;")
    op.execute("DROP TABLE IF EXISTS document_field_candidates CASCADE;")
    op.execute("DROP TABLE IF EXISTS document_record_lines CASCADE;")
    op.execute("DROP TABLE IF EXISTS document_records CASCADE;")
    op.execute("DROP TABLE IF EXISTS document_versions CASCADE;")
    op.execute("DROP TABLE IF EXISTS documents CASCADE;")

    op.execute("DROP TABLE IF EXISTS tenant_gstin_annual_returns CASCADE;")
    op.execute("DROP TABLE IF EXISTS duty_head_tenant_legal_state CASCADE;")
    op.execute("DROP TABLE IF EXISTS unit_of_measure CASCADE;")
    op.execute("DROP TABLE IF EXISTS customs_duty_applicability CASCADE;")
    op.execute("DROP TABLE IF EXISTS duty_head_rule_versions CASCADE;")
    op.execute("DROP TABLE IF EXISTS duty_head_registry CASCADE;")

    # Restore statutory_documents name to documents
    op.execute(
        "ALTER TABLE statutory_documents RENAME CONSTRAINT uq_statutory_documents_doc_id TO "
        "uq_documents_doc_id;"
    )
    op.execute("ALTER TABLE statutory_documents RENAME TO documents;")
