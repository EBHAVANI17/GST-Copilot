"""Phase 1B Canonical Financial Ledger & CDN Linking (Proposed Baseline v3.5).

Revision ID: 0008
Revises: 0007
Create Date: 2026-11-23
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. Canonical Invoice Master & Lines
    op.execute(r"""
CREATE TABLE canonical_invoices (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id VARCHAR(64) NOT NULL,
    source_record_id UUID NOT NULL,
    doc_type VARCHAR(30) NOT NULL,
    supplier_gstin CHAR(15),
    recipient_gstin CHAR(15),
    invoice_number VARCHAR(50),
    invoice_date DATE,
    financial_year CHAR(7) NOT NULL,

    foreign_currency_code VARCHAR(3),
    foreign_currency_amount NUMERIC(15, 2),
    exchange_rate NUMERIC(12, 6),

    port_code CHAR(6),
    boe_number VARCHAR(30),
    boe_date DATE,
    assessable_value NUMERIC(15, 2),
    basic_customs_duty NUMERIC(15, 2) NOT NULL DEFAULT 0.00,
    agriculture_infra_cess NUMERIC(15, 2) NOT NULL DEFAULT 0.00,
    anti_dumping_duty NUMERIC(15, 2) NOT NULL DEFAULT 0.00,
    safeguard_duty NUMERIC(15, 2) NOT NULL DEFAULT 0.00,
    countervailing_duty NUMERIC(15, 2) NOT NULL DEFAULT 0.00,
    social_welfare_surcharge NUMERIC(15, 2) NOT NULL DEFAULT 0.00,
    customs_other_charges NUMERIC(15, 2) NOT NULL DEFAULT 0.00,
    customs_igst_taxable_base NUMERIC(15, 2),
    customs_igst NUMERIC(15, 2) NOT NULL DEFAULT 0.00,
    customs_compensation_cess NUMERIC(15, 2) NOT NULL DEFAULT 0.00,
    total_customs_duty_payable NUMERIC(15, 2),
    total_landed_cost NUMERIC(15, 2),
    is_warehoused_goods_sale BOOLEAN NOT NULL DEFAULT FALSE,
    in_bond_transaction_value NUMERIC(15, 2),
    provisional_assessment_status VARCHAR(20) NOT NULL DEFAULT 'FINAL',

    place_of_supply CHAR(2) NOT NULL,
    taxability VARCHAR(30) NOT NULL,
    liability_mechanism VARCHAR(30) NOT NULL,
    taxable_value NUMERIC(15, 2) NOT NULL,
    cgst NUMERIC(15, 2) NOT NULL,
    sgst NUMERIC(15, 2) NOT NULL,
    utgst NUMERIC(15, 2) NOT NULL,
    igst NUMERIC(15, 2) NOT NULL,
    cess NUMERIC(15, 2) NOT NULL,
    round_off NUMERIC(5, 2) NOT NULL DEFAULT 0.00,
    total_tax NUMERIC(15, 2) GENERATED ALWAYS AS (cgst + sgst + utgst + igst + cess) STORED,
    invoice_total NUMERIC(15, 2) NOT NULL,
    version_number INTEGER NOT NULL DEFAULT 1,
    status VARCHAR(30) NOT NULL DEFAULT 'ACTIVE',
    superseded_by UUID,
    promoted_by VARCHAR(64) NOT NULL,
    promoted_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_tenant_canonical_id UNIQUE (tenant_id, id),
    CONSTRAINT uq_canonical_source_record UNIQUE (tenant_id, source_record_id),
    CONSTRAINT uq_canonical_record_version UNIQUE NULLS NOT DISTINCT (
        tenant_id, doc_type, supplier_gstin, invoice_number, financial_year, port_code, boe_number, version_number
    ),
    CONSTRAINT chk_canonical_doc_identity CHECK (
        (doc_type = 'BILL_OF_ENTRY' AND port_code IS NOT NULL AND boe_number IS NOT NULL AND boe_date IS NOT NULL) OR
        (doc_type = 'RCM_SELF_INVOICE' AND recipient_gstin IS NOT NULL AND invoice_number IS NOT NULL AND invoice_date IS NOT NULL) OR
        (doc_type IN ('TAX_INVOICE', 'CREDIT_NOTE', 'DEBIT_NOTE', 'ISD_DISTRIBUTION') AND supplier_gstin IS NOT NULL AND invoice_number IS NOT NULL AND invoice_date IS NOT NULL)
    ),
    CONSTRAINT chk_canonical_active_identity CHECK (
        status != 'ACTIVE' OR (
            (doc_type = 'BILL_OF_ENTRY' AND port_code IS NOT NULL AND boe_number IS NOT NULL AND boe_date IS NOT NULL) OR
            (doc_type = 'RCM_SELF_INVOICE' AND recipient_gstin IS NOT NULL AND invoice_number IS NOT NULL AND financial_year IS NOT NULL) OR
            (doc_type IN ('TAX_INVOICE', 'CREDIT_NOTE', 'DEBIT_NOTE', 'ISD_DISTRIBUTION') AND supplier_gstin IS NOT NULL AND invoice_number IS NOT NULL AND financial_year IS NOT NULL)
        )
    ),
    CONSTRAINT fk_canonical_record_composite FOREIGN KEY (tenant_id, source_record_id)
        REFERENCES document_records(tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT fk_canonical_promoter_tenant FOREIGN KEY (tenant_id, promoted_by)
        REFERENCES tenant_memberships(tenant_id, user_id) ON DELETE RESTRICT,
    CONSTRAINT fk_canonical_superseded FOREIGN KEY (tenant_id, superseded_by)
        REFERENCES canonical_invoices(tenant_id, id) ON DELETE RESTRICT
);

CREATE UNIQUE INDEX uq_canonical_active_commercial ON canonical_invoices (
    tenant_id, supplier_gstin, invoice_number, financial_year, doc_type
) NULLS NOT DISTINCT WHERE (status = 'ACTIVE' AND doc_type IN ('TAX_INVOICE', 'CREDIT_NOTE', 'DEBIT_NOTE', 'ISD_DISTRIBUTION'));

CREATE UNIQUE INDEX uq_canonical_active_boe ON canonical_invoices (
    tenant_id, port_code, boe_number, boe_date
) NULLS NOT DISTINCT WHERE (status = 'ACTIVE' AND doc_type = 'BILL_OF_ENTRY');

CREATE UNIQUE INDEX uq_canonical_active_rcm ON canonical_invoices (
    tenant_id, recipient_gstin, financial_year, invoice_number
) NULLS NOT DISTINCT WHERE (status = 'ACTIVE' AND doc_type = 'RCM_SELF_INVOICE');

CREATE TABLE canonical_invoice_lines (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id VARCHAR(64) NOT NULL,
    canonical_id UUID NOT NULL,
    line_number INTEGER NOT NULL,
    hsn_sac VARCHAR(10),
    description TEXT,
    quantity NUMERIC(12, 4),
    unit_price NUMERIC(15, 4),
    taxable_value NUMERIC(15, 2) NOT NULL,
    tax_rate NUMERIC(5, 2) NOT NULL,
    cgst NUMERIC(15, 2) NOT NULL DEFAULT 0.00,
    sgst NUMERIC(15, 2) NOT NULL DEFAULT 0.00,
    utgst NUMERIC(15, 2) NOT NULL DEFAULT 0.00,
    igst NUMERIC(15, 2) NOT NULL DEFAULT 0.00,
    cess NUMERIC(15, 2) NOT NULL DEFAULT 0.00,
    total_tax NUMERIC(15, 2) GENERATED ALWAYS AS (cgst + sgst + utgst + igst + cess) STORED,
    line_total NUMERIC(15, 2) GENERATED ALWAYS AS (taxable_value + cgst + sgst + utgst + igst + cess) STORED,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_tenant_canonical_line UNIQUE (tenant_id, canonical_id, line_number),
    CONSTRAINT fk_canonical_line_composite FOREIGN KEY (tenant_id, canonical_id)
        REFERENCES canonical_invoices(tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT chk_can_line_tax_mutual_exclusion CHECK (
        (igst = 0.00) OR (cgst = 0.00 AND sgst = 0.00 AND utgst = 0.00)
    ),
    CONSTRAINT chk_can_line_sgst_utgst_mutual_exclusion CHECK (
        (sgst = 0.00) OR (utgst = 0.00)
    ),
    CONSTRAINT chk_can_line_cgst_parity CHECK (
        (cgst = sgst AND utgst = 0.00) OR
        (cgst = utgst AND sgst = 0.00) OR
        (cgst = 0.00 AND sgst = 0.00 AND utgst = 0.00)
    )
);

CREATE TABLE canonical_tax_summaries (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id VARCHAR(64) NOT NULL,
    canonical_id UUID NOT NULL,
    tax_rate NUMERIC(5, 2) NOT NULL,
    taxable_value NUMERIC(15, 2) NOT NULL,
    cgst NUMERIC(15, 2) NOT NULL DEFAULT 0.00,
    sgst NUMERIC(15, 2) NOT NULL DEFAULT 0.00,
    utgst NUMERIC(15, 2) NOT NULL DEFAULT 0.00,
    igst NUMERIC(15, 2) NOT NULL DEFAULT 0.00,
    cess NUMERIC(15, 2) NOT NULL DEFAULT 0.00,
    CONSTRAINT uq_tenant_rate_summary UNIQUE (tenant_id, canonical_id, tax_rate),
    CONSTRAINT fk_taxsummary_canonical_composite FOREIGN KEY (tenant_id, canonical_id)
        REFERENCES canonical_invoices(tenant_id, id) ON DELETE RESTRICT
);

CREATE TABLE canonical_invoice_events (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id VARCHAR(64) NOT NULL,
    canonical_id UUID NOT NULL,
    event_type VARCHAR(50) NOT NULL,
    performed_by VARCHAR(64) NOT NULL,
    event_payload JSONB NOT NULL,
    timestamp TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT fk_event_canonical_composite FOREIGN KEY (tenant_id, canonical_id)
        REFERENCES canonical_invoices(tenant_id, id) ON DELETE RESTRICT,
    CONSTRAINT fk_event_actor_tenant FOREIGN KEY (tenant_id, performed_by)
        REFERENCES tenant_memberships(tenant_id, user_id) ON DELETE RESTRICT
);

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

CREATE TABLE credit_debit_note_links (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id VARCHAR(64) NOT NULL,
    note_canonical_id UUID NOT NULL,
    original_canonical_id UUID,
    original_invoice_number VARCHAR(50) NOT NULL,
    original_invoice_date DATE,
    original_supplier_gstin CHAR(15) NOT NULL,
    reason_code VARCHAR(30) NOT NULL,
    match_status VARCHAR(30) NOT NULL DEFAULT 'UNLINKED',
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
""")

    # 2. Immutability Functions and Triggers
    op.execute(r"""
CREATE OR REPLACE FUNCTION trg_canonical_invoices_strict_immutability()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
DECLARE
    v_succ RECORD;
BEGIN
    IF (OLD.status = 'ACTIVE' AND NEW.status = 'SUPERSEDED') THEN
        IF NEW.superseded_by IS NULL OR NEW.superseded_by = OLD.id THEN
            RAISE EXCEPTION 'Supersession requires a valid distinct successor record ID.';
        END IF;

        SELECT tenant_id, doc_type, supplier_gstin, invoice_number, port_code, boe_number, version_number, status
        INTO v_succ
        FROM public.canonical_invoices
        WHERE id = NEW.superseded_by
        FOR UPDATE;

        IF NOT FOUND THEN
            RAISE EXCEPTION 'Successor canonical invoice % does not exist.', NEW.superseded_by;
        END IF;

        IF v_succ.tenant_id != OLD.tenant_id THEN
            RAISE EXCEPTION 'Cross-tenant supersession link is strictly forbidden.';
        END IF;

        IF v_succ.doc_type != OLD.doc_type OR
           v_succ.supplier_gstin IS DISTINCT FROM OLD.supplier_gstin OR
           v_succ.invoice_number IS DISTINCT FROM OLD.invoice_number OR
           v_succ.port_code IS DISTINCT FROM OLD.port_code OR
           v_succ.boe_number IS DISTINCT FROM OLD.boe_number THEN
            RAISE EXCEPTION 'Successor invoice identity mismatch: must match doc_type, supplier_gstin/port_code, and invoice/boe number.';
        END IF;

        IF v_succ.version_number != OLD.version_number + 1 THEN
            RAISE EXCEPTION 'Non-monotonic version succession: Successor version must be exactly % (got %)',
                            OLD.version_number + 1, v_succ.version_number;
        END IF;

        IF v_succ.status != 'ACTIVE' THEN
            RAISE EXCEPTION 'Successor canonical invoice must be in ACTIVE status.';
        END IF;

        IF OLD.superseded_by IS NOT NULL THEN
            RAISE EXCEPTION 'Record is already superseded; multiple supersessions are forbidden.';
        END IF;

        IF ROW(OLD.tenant_id, OLD.source_record_id, OLD.supplier_gstin, OLD.invoice_number, OLD.invoice_date,
               OLD.financial_year, OLD.port_code, OLD.boe_number, OLD.boe_date,
               OLD.assessable_value, OLD.basic_customs_duty, OLD.social_welfare_surcharge,
               OLD.customs_igst_taxable_base, OLD.total_customs_duty_payable,
               OLD.place_of_supply, OLD.taxable_value, OLD.cgst, OLD.sgst, OLD.utgst,
               OLD.igst, OLD.cess, OLD.round_off, OLD.invoice_total, OLD.recipient_gstin, OLD.doc_type,
               OLD.taxability, OLD.liability_mechanism, OLD.promoted_by, OLD.promoted_at,
               OLD.version_number)
           IS NOT DISTINCT FROM
           ROW(NEW.tenant_id, NEW.source_record_id, NEW.supplier_gstin, NEW.invoice_number, NEW.invoice_date,
               NEW.financial_year, NEW.port_code, NEW.boe_number, NEW.boe_date,
               NEW.assessable_value, NEW.basic_customs_duty, NEW.social_welfare_surcharge,
               NEW.customs_igst_taxable_base, NEW.total_customs_duty_payable,
               NEW.place_of_supply, NEW.taxable_value, NEW.cgst, NEW.sgst, NEW.utgst,
               NEW.igst, NEW.cess, NEW.round_off, NEW.invoice_total, NEW.recipient_gstin, NEW.doc_type,
               NEW.taxability, NEW.liability_mechanism, NEW.promoted_by, NEW.promoted_at,
               NEW.version_number) THEN
            RETURN NEW;
        ELSE
            RAISE EXCEPTION 'Financial fields in canonical records are immutable. Mutating data during status transition is strictly forbidden.';
        END IF;
    ELSIF (OLD.status = 'ACTIVE' AND NEW.status = 'CANCELLED') THEN
        IF ROW(OLD.tenant_id, OLD.source_record_id, OLD.supplier_gstin, OLD.invoice_number, OLD.invoice_date,
               OLD.financial_year, OLD.port_code, OLD.boe_number, OLD.boe_date,
               OLD.assessable_value, OLD.basic_customs_duty, OLD.social_welfare_surcharge,
               OLD.customs_igst_taxable_base, OLD.total_customs_duty_payable,
               OLD.place_of_supply, OLD.taxable_value, OLD.cgst, OLD.sgst, OLD.utgst,
               OLD.igst, OLD.cess, OLD.round_off, OLD.invoice_total, OLD.recipient_gstin, OLD.doc_type,
               OLD.taxability, OLD.liability_mechanism, OLD.promoted_by, OLD.promoted_at,
               OLD.version_number)
           IS NOT DISTINCT FROM
           ROW(NEW.tenant_id, NEW.source_record_id, NEW.supplier_gstin, NEW.invoice_number, NEW.invoice_date,
               NEW.financial_year, NEW.port_code, NEW.boe_number, NEW.boe_date,
               NEW.assessable_value, NEW.basic_customs_duty, NEW.social_welfare_surcharge,
               NEW.customs_igst_taxable_base, NEW.total_customs_duty_payable,
               NEW.place_of_supply, NEW.taxable_value, NEW.cgst, NEW.sgst, NEW.utgst,
               NEW.igst, NEW.cess, NEW.round_off, NEW.invoice_total, NEW.recipient_gstin, NEW.doc_type,
               NEW.taxability, NEW.liability_mechanism, NEW.promoted_by, NEW.promoted_at,
               NEW.version_number) THEN
            RETURN NEW;
        ELSE
            RAISE EXCEPTION 'Financial fields in canonical records are immutable. Mutating data during cancellation is strictly forbidden.';
        END IF;
    END IF;

    RAISE EXCEPTION 'Canonical invoices are immutable append-only records. Direct updates are prohibited.';
END;
$$;

CREATE TRIGGER trg_canonical_invoices_immutable
BEFORE UPDATE ON canonical_invoices
FOR EACH ROW EXECUTE FUNCTION trg_canonical_invoices_strict_immutability();

CREATE TRIGGER trg_canonical_invoices_nodelete
BEFORE DELETE ON canonical_invoices
FOR EACH ROW EXECUTE FUNCTION trg_prevent_delete_immutable();

CREATE TRIGGER trg_canonical_invoices_notruncate
BEFORE TRUNCATE ON canonical_invoices
FOR EACH STATEMENT EXECUTE FUNCTION trg_prevent_truncate_immutable();

CREATE TRIGGER trg_canonical_lines_nodelete
BEFORE DELETE ON canonical_invoice_lines
FOR EACH ROW EXECUTE FUNCTION trg_prevent_delete_immutable();

CREATE TRIGGER trg_canonical_lines_noupdate
BEFORE UPDATE ON canonical_invoice_lines
FOR EACH ROW EXECUTE FUNCTION trg_prevent_update_immutable();

CREATE TRIGGER trg_canonical_lines_notruncate
BEFORE TRUNCATE ON canonical_invoice_lines
FOR EACH STATEMENT EXECUTE FUNCTION trg_prevent_truncate_immutable();

CREATE TRIGGER trg_canonical_events_nodelete
BEFORE DELETE ON canonical_invoice_events
FOR EACH ROW EXECUTE FUNCTION trg_prevent_delete_immutable();

CREATE TRIGGER trg_canonical_events_noupdate
BEFORE UPDATE ON canonical_invoice_events
FOR EACH ROW EXECUTE FUNCTION trg_prevent_update_immutable();

CREATE TRIGGER trg_canonical_events_notruncate
BEFORE TRUNCATE ON canonical_invoice_events
FOR EACH STATEMENT EXECUTE FUNCTION trg_prevent_truncate_immutable();

CREATE TRIGGER trg_canonical_versions_nodelete
BEFORE DELETE ON canonical_invoice_versions
FOR EACH ROW EXECUTE FUNCTION trg_prevent_delete_immutable();

CREATE TRIGGER trg_canonical_versions_noupdate
BEFORE UPDATE ON canonical_invoice_versions
FOR EACH ROW EXECUTE FUNCTION trg_prevent_update_immutable();

CREATE TRIGGER trg_canonical_versions_notruncate
BEFORE TRUNCATE ON canonical_invoice_versions
FOR EACH STATEMENT EXECUTE FUNCTION trg_prevent_truncate_immutable();

CREATE TRIGGER trg_canonical_taxsum_nodelete
BEFORE DELETE ON canonical_tax_summaries
FOR EACH ROW EXECUTE FUNCTION trg_prevent_delete_immutable();

CREATE TRIGGER trg_canonical_taxsum_noupdate
BEFORE UPDATE ON canonical_tax_summaries
FOR EACH ROW EXECUTE FUNCTION trg_prevent_update_immutable();

CREATE TRIGGER trg_canonical_taxsum_notruncate
BEFORE TRUNCATE ON canonical_tax_summaries
FOR EACH STATEMENT EXECUTE FUNCTION trg_prevent_truncate_immutable();

CREATE TRIGGER trg_credit_debit_note_links_notruncate
BEFORE TRUNCATE ON credit_debit_note_links
FOR EACH STATEMENT EXECUTE FUNCTION trg_prevent_truncate_immutable();
""")

    # 3. Control-Plane & Stored Procedures
    op.execute(r"""
CREATE OR REPLACE PROCEDURE sp_route_document_record_to_duplicate_review(
    p_tenant_id VARCHAR(64),
    p_record_id UUID,
    p_notes TEXT,
    p_actor_user_id VARCHAR(64),
    p_conflict_canonical_id UUID DEFAULT NULL
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_status VARCHAR(30);
BEGIN
    IF p_tenant_id IS DISTINCT FROM current_setting('app.current_tenant_id', true) THEN
        RAISE EXCEPTION 'GS003_AUTHORIZATION_FAILURE: duplicate-review tenant context mismatch'
            USING ERRCODE = '42501';
    END IF;
    IF p_actor_user_id IS DISTINCT FROM current_setting('app.authenticated_user_id', true) THEN
        RAISE EXCEPTION 'GS003_AUTHORIZATION_FAILURE: duplicate-review actor is not the authenticated session identity'
            USING ERRCODE = '42501';
    END IF;
    IF p_notes IS NULL OR btrim(p_notes) = '' THEN
        RAISE EXCEPTION 'GS001_VALIDATION_FAILURE: duplicate-review routing requires a reason'
            USING ERRCODE = 'P0001';
    END IF;

    SELECT processing_status INTO v_status
    FROM document_records
    WHERE tenant_id = p_tenant_id AND id = p_record_id
    FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'GS001_VALIDATION_FAILURE: record % not found', p_record_id
            USING ERRCODE = 'P0001';
    END IF;
    IF v_status <> 'APPROVED' THEN
        RAISE EXCEPTION 'GS001_VALIDATION_FAILURE: only an APPROVED record may be routed to DUPLICATE_REVIEW; record % is %',
            p_record_id, v_status USING ERRCODE = 'P0001';
    END IF;

    UPDATE document_records
    SET processing_status = 'DUPLICATE_REVIEW',
        duplicate_review_notes = p_notes
            || CASE WHEN p_conflict_canonical_id IS NULL
                    THEN '' ELSE ' [conflict ' || p_conflict_canonical_id::TEXT || ']' END,
        updated_at = NOW()
    WHERE tenant_id = p_tenant_id AND id = p_record_id;
END;
$$;

CREATE OR REPLACE PROCEDURE sp_promote_document_record_to_canonical(
    p_tenant_id VARCHAR(64),
    p_record_id UUID,
    p_promoted_by VARCHAR(64),
    INOUT p_canonical_id UUID DEFAULT NULL,
    OUT p_promotion_status VARCHAR(30),
    OUT p_conflict_canonical_id UUID,
    OUT p_message TEXT
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_rec RECORD;
    v_promoter_role VARCHAR(30);
    v_promoter_status VARCHAR(20);
    v_new_canonical_id UUID;
    v_existing_can_id UUID;
    v_existing_source_record_id UUID;
    v_fin_year CHAR(7);
    v_effective_date DATE;
BEGIN
    p_promotion_status := 'FAILED';
    p_conflict_canonical_id := NULL;
    p_message := NULL;

    IF current_setting('app.current_tenant_id', true) IS NULL OR
       p_tenant_id IS DISTINCT FROM current_setting('app.current_tenant_id', true) THEN
        RAISE EXCEPTION 'Tenant context mismatch: Procedure parameter tenant % does not match session tenant %',
                        p_tenant_id, current_setting('app.current_tenant_id', true);
    END IF;

    IF current_setting('app.authenticated_user_id', true) IS NULL OR
       p_promoted_by IS DISTINCT FROM current_setting('app.authenticated_user_id', true) THEN
        RAISE EXCEPTION 'Authentication mismatch: Promoter % does not match authenticated session identity %',
                        p_promoted_by, current_setting('app.authenticated_user_id', true);
    END IF;

    SELECT role, status INTO v_promoter_role, v_promoter_status
    FROM public.tenant_memberships
    WHERE tenant_id = p_tenant_id AND user_id = p_promoted_by;

    IF v_promoter_role IS NULL OR v_promoter_status != 'ACTIVE' OR
       v_promoter_role NOT IN ('ACCOUNTANT', 'TENANT_ADMIN') THEN
        RAISE EXCEPTION 'Authorization violation: User % is not authorized to promote records to canonical (role: %, status: %).',
                        p_promoted_by, v_promoter_role, v_promoter_status;
    END IF;

    SELECT * INTO v_rec
    FROM public.document_records
    WHERE tenant_id = p_tenant_id AND id = p_record_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Document record % not found in tenant %', p_record_id, p_tenant_id;
    END IF;

    v_effective_date := COALESCE(v_rec.invoice_date, v_rec.boe_date);
    IF v_effective_date IS NULL THEN
        RAISE EXCEPTION 'Promotion rejected: Document record % has no invoice_date or boe_date to determine statutory financial year.', p_record_id;
    END IF;

    IF EXTRACT(MONTH FROM v_effective_date) >= 4 THEN
        v_fin_year := EXTRACT(YEAR FROM v_effective_date)::text || '-' ||
                      LPAD(((EXTRACT(YEAR FROM v_effective_date) + 1) % 100)::text, 2, '0');
    ELSE
        v_fin_year := (EXTRACT(YEAR FROM v_effective_date) - 1)::text || '-' ||
                      LPAD((EXTRACT(YEAR FROM v_effective_date) % 100)::text, 2, '0');
    END IF;

    PERFORM pg_advisory_xact_lock(
        hashtext(p_tenant_id),
        hashtext(jsonb_build_array(
            v_rec.record_category,
            COALESCE(v_rec.supplier_gstin, ''),
            COALESCE(v_rec.recipient_gstin, ''),
            COALESCE(v_rec.port_code, ''),
            COALESCE(v_rec.invoice_number, ''),
            COALESCE(v_rec.boe_number, ''),
            v_fin_year,
            COALESCE(v_rec.boe_date::text, '')
        )::text)
    );

    IF v_rec.processing_status != 'APPROVED' THEN
        RAISE EXCEPTION 'Promotion rejected: Document record % must be in APPROVED status (current status: %)',
                        p_record_id, v_rec.processing_status;
    END IF;

    IF v_rec.record_category = 'BILL_OF_ENTRY' THEN
        IF v_rec.port_code IS NULL OR v_rec.boe_number IS NULL OR v_rec.boe_date IS NULL OR
           v_rec.assessable_value IS NULL OR v_rec.customs_igst_taxable_base IS NULL OR
           v_rec.taxable_value IS NULL OR v_rec.invoice_total IS NULL THEN
            RAISE EXCEPTION 'Promotion rejected: Bill of Entry record % has incomplete customs identity or valuation.', p_record_id;
        END IF;
    ELSIF v_rec.record_category = 'ISD_DISTRIBUTION' THEN
        IF v_rec.supplier_gstin IS NULL OR v_rec.invoice_number IS NULL OR v_rec.invoice_date IS NULL OR
           v_rec.invoice_total IS NULL THEN
            RAISE EXCEPTION 'Promotion rejected: ISD distribution record % has incomplete distribution identity.', p_record_id;
        END IF;
    ELSE
        IF v_rec.supplier_gstin IS NULL OR v_rec.invoice_number IS NULL OR v_rec.invoice_date IS NULL OR
           v_rec.taxable_value IS NULL OR v_rec.invoice_total IS NULL THEN
            RAISE EXCEPTION 'Promotion rejected: Document record % has incomplete statutory identity or financial totals.', p_record_id;
        END IF;
    END IF;

    SELECT id INTO v_new_canonical_id
    FROM public.canonical_invoices
    WHERE tenant_id = p_tenant_id AND source_record_id = p_record_id;

    IF v_new_canonical_id IS NOT NULL THEN
        p_canonical_id := v_new_canonical_id;
        p_promotion_status := 'ALREADY_PROMOTED';
        p_conflict_canonical_id := NULL;
        p_message := 'Record was already promoted to canonical ledger';
        RETURN;
    END IF;

    IF v_rec.record_category = 'BILL_OF_ENTRY' THEN
        SELECT id, source_record_id INTO v_existing_can_id, v_existing_source_record_id
        FROM public.canonical_invoices
        WHERE tenant_id = p_tenant_id
          AND doc_type = 'BILL_OF_ENTRY'
          AND port_code = v_rec.port_code
          AND boe_number = v_rec.boe_number
          AND boe_date = v_rec.boe_date
          AND status = 'ACTIVE';
    ELSIF v_rec.record_category = 'RCM_SELF_INVOICE' THEN
        SELECT id, source_record_id INTO v_existing_can_id, v_existing_source_record_id
        FROM public.canonical_invoices
        WHERE tenant_id = p_tenant_id
          AND doc_type = 'RCM_SELF_INVOICE'
          AND recipient_gstin = v_rec.recipient_gstin
          AND financial_year = v_fin_year
          AND invoice_number = v_rec.invoice_number
          AND status = 'ACTIVE';
    ELSE
        SELECT id, source_record_id INTO v_existing_can_id, v_existing_source_record_id
        FROM public.canonical_invoices
        WHERE tenant_id = p_tenant_id
          AND doc_type = v_rec.record_category
          AND supplier_gstin = v_rec.supplier_gstin
          AND invoice_number = v_rec.invoice_number
          AND financial_year = v_fin_year
          AND status = 'ACTIVE';
    END IF;

    IF v_existing_can_id IS NOT NULL AND v_existing_source_record_id != p_record_id THEN
        CALL public.sp_route_document_record_to_duplicate_review(
            p_tenant_id, p_record_id,
            format('Duplicate canonical conflict: active canonical invoice %s from source record %s in FY %s',
                   v_existing_can_id, v_existing_source_record_id, v_fin_year),
            p_promoted_by, v_existing_can_id
        );

        INSERT INTO public.document_validation_issues (
            tenant_id, record_id, issue_code, severity, field_name, message, created_at
        ) VALUES (
            p_tenant_id, p_record_id, 'DUPLICATE_CANONICAL_CONFLICT', 'ERROR', 'invoice_number',
            format('Promotion conflict: An active canonical invoice (%s) already exists with the same business identity in FY %s (from source record %s). Record routed to DUPLICATE_REVIEW.',
                   v_existing_can_id, v_fin_year, v_existing_source_record_id),
            NOW()
        );

        INSERT INTO public.document_audit_log (
            tenant_id, document_id, record_id, user_id, action,
            details, timestamp
        ) VALUES (
            p_tenant_id, v_rec.document_id, p_record_id, p_promoted_by,
            'STATUS_CHANGE',
            jsonb_build_object(
                'previous_status', 'APPROVED',
                'new_status', 'DUPLICATE_REVIEW',
                'conflict_canonical_id', v_existing_can_id
            ),
            NOW()
        );

        p_canonical_id := NULL;
        p_conflict_canonical_id := v_existing_can_id;
        p_promotion_status := 'DUPLICATE_REVIEW_ROUTED';
        p_message := format('Duplicate commercial upload detected: Conflicting canonical record %s exists. Source record %s routed to DUPLICATE_REVIEW.',
                            v_existing_can_id, p_record_id);
        RETURN;
    END IF;

    v_new_canonical_id := gen_random_uuid();
    INSERT INTO public.canonical_invoices (
        id, tenant_id, source_record_id, doc_type, supplier_gstin, recipient_gstin,
        invoice_number, invoice_date, financial_year,
        foreign_currency_code, foreign_currency_amount, exchange_rate,
        port_code, boe_number, boe_date,
        assessable_value, basic_customs_duty, agriculture_infra_cess, anti_dumping_duty,
        safeguard_duty, countervailing_duty, social_welfare_surcharge, customs_other_charges,
        customs_igst_taxable_base, customs_igst, customs_compensation_cess,
        total_customs_duty_payable, total_landed_cost, is_warehoused_goods_sale,
        in_bond_transaction_value, provisional_assessment_status,
        place_of_supply, taxability, liability_mechanism,
        taxable_value, cgst, sgst, utgst, igst, cess, round_off, invoice_total,
        version_number, status, promoted_by, promoted_at
    ) VALUES (
        v_new_canonical_id, p_tenant_id, p_record_id, v_rec.record_category, v_rec.supplier_gstin,
        v_rec.recipient_gstin, v_rec.invoice_number, v_rec.invoice_date, v_fin_year,
        v_rec.foreign_currency_code, v_rec.foreign_currency_amount, v_rec.exchange_rate,
        v_rec.port_code, v_rec.boe_number, v_rec.boe_date,
        v_rec.assessable_value, COALESCE(v_rec.basic_customs_duty, 0.00),
        COALESCE(v_rec.agriculture_infra_cess, 0.00), COALESCE(v_rec.anti_dumping_duty, 0.00),
        COALESCE(v_rec.safeguard_duty, 0.00), COALESCE(v_rec.countervailing_duty, 0.00),
        COALESCE(v_rec.social_welfare_surcharge, 0.00), COALESCE(v_rec.customs_other_charges, 0.00),
        v_rec.customs_igst_taxable_base, COALESCE(v_rec.igst, 0.00),
        COALESCE(v_rec.customs_compensation_cess, 0.00),
        v_rec.total_customs_duty_payable, v_rec.total_landed_cost,
        COALESCE(v_rec.is_warehoused_goods_sale, FALSE), v_rec.in_bond_transaction_value,
        COALESCE(v_rec.provisional_assessment_status, 'FINAL'),
        v_rec.place_of_supply, v_rec.taxability, v_rec.liability_mechanism, v_rec.taxable_value,
        COALESCE(v_rec.cgst, 0.00), COALESCE(v_rec.sgst, 0.00), COALESCE(v_rec.utgst, 0.00),
        COALESCE(v_rec.igst, 0.00), COALESCE(v_rec.cess, 0.00), COALESCE(v_rec.round_off, 0.00), v_rec.invoice_total,
        1, 'ACTIVE', p_promoted_by, NOW()
    );

    INSERT INTO public.canonical_invoice_lines (
        tenant_id, canonical_id, line_number, hsn_sac, description,
        quantity, unit_price, taxable_value, tax_rate,
        cgst, sgst, utgst, igst, cess
    )
    SELECT
        l.tenant_id, v_new_canonical_id, l.line_number, l.hsn_sac, l.description,
        l.quantity, l.unit_price, l.taxable_value, l.tax_rate,
        COALESCE(l.cgst, 0.00), COALESCE(l.sgst, 0.00), COALESCE(l.utgst, 0.00),
        COALESCE(l.igst, 0.00), COALESCE(l.cess, 0.00)
    FROM public.document_record_lines l
    WHERE l.tenant_id = p_tenant_id AND l.record_id = p_record_id
    ORDER BY l.line_number;

    INSERT INTO public.canonical_tax_summaries (
        tenant_id, canonical_id, tax_rate, taxable_value,
        cgst, sgst, utgst, igst, cess
    )
    SELECT
        l.tenant_id, v_new_canonical_id, l.tax_rate,
        SUM(l.taxable_value),
        SUM(COALESCE(l.cgst, 0.00)),
        SUM(COALESCE(l.sgst, 0.00)),
        SUM(COALESCE(l.utgst, 0.00)),
        SUM(COALESCE(l.igst, 0.00)),
        SUM(COALESCE(l.cess, 0.00))
    FROM public.document_record_lines l
    WHERE l.tenant_id = p_tenant_id AND l.record_id = p_record_id
    GROUP BY l.tenant_id, l.tax_rate;

    INSERT INTO public.canonical_invoice_events (
        tenant_id, canonical_id, event_type, performed_by, event_payload, timestamp
    ) VALUES (
        p_tenant_id, v_new_canonical_id, 'PROMOTED', p_promoted_by,
        jsonb_build_object(
            'source_record_id', p_record_id,
            'promoted_by', p_promoted_by,
            'doc_type', v_rec.record_category,
            'financial_year', v_fin_year,
            'invoice_number', v_rec.invoice_number,
            'boe_number', v_rec.boe_number,
            'taxable_value', v_rec.taxable_value,
            'round_off', COALESCE(v_rec.round_off, 0.00),
            'invoice_total', v_rec.invoice_total
        ),
        NOW()
    );

    p_canonical_id := v_new_canonical_id;
    p_conflict_canonical_id := NULL;
    p_promotion_status := 'SUCCESS';
    p_message := 'Record successfully promoted to canonical invoice';
END;
$$;
""")

    # 4. Row Level Security Policies
    op.execute(r"""
ALTER TABLE canonical_invoices ENABLE ROW LEVEL SECURITY;
ALTER TABLE canonical_invoices FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation_canonical_invoices ON canonical_invoices
    USING (tenant_id = current_setting('app.current_tenant_id', true));

ALTER TABLE canonical_invoice_lines ENABLE ROW LEVEL SECURITY;
ALTER TABLE canonical_invoice_lines FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation_canonical_invoice_lines ON canonical_invoice_lines
    USING (tenant_id = current_setting('app.current_tenant_id', true));

ALTER TABLE canonical_tax_summaries ENABLE ROW LEVEL SECURITY;
ALTER TABLE canonical_tax_summaries FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation_canonical_tax_summaries ON canonical_tax_summaries
    USING (tenant_id = current_setting('app.current_tenant_id', true));

ALTER TABLE canonical_invoice_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE canonical_invoice_events FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation_canonical_invoice_events ON canonical_invoice_events
    USING (tenant_id = current_setting('app.current_tenant_id', true));

ALTER TABLE canonical_invoice_versions ENABLE ROW LEVEL SECURITY;
ALTER TABLE canonical_invoice_versions FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation_canonical_invoice_versions ON canonical_invoice_versions
    USING (tenant_id = current_setting('app.current_tenant_id', true));

ALTER TABLE credit_debit_note_links ENABLE ROW LEVEL SECURITY;
ALTER TABLE credit_debit_note_links FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation_credit_debit_note_links ON credit_debit_note_links
    USING (tenant_id = current_setting('app.current_tenant_id', true));
""")

    # 5. Role Grants
    op.execute(r"""
GRANT SELECT, INSERT, UPDATE ON canonical_invoices TO gst_app_user;
GRANT SELECT, INSERT ON canonical_invoice_lines, canonical_tax_summaries, canonical_invoice_events, canonical_invoice_versions TO gst_app_user;
GRANT SELECT, INSERT, UPDATE ON credit_debit_note_links TO gst_app_user;
GRANT EXECUTE ON PROCEDURE sp_promote_document_record_to_canonical TO gst_app_user;
GRANT EXECUTE ON PROCEDURE sp_route_document_record_to_duplicate_review TO gst_app_user;
""")


def downgrade() -> None:
    op.execute("DROP PROCEDURE IF EXISTS sp_promote_document_record_to_canonical;")
    op.execute("DROP PROCEDURE IF EXISTS sp_route_document_record_to_duplicate_review;")
    op.execute("DROP TABLE IF EXISTS credit_debit_note_links CASCADE;")
    op.execute("DROP TABLE IF EXISTS canonical_tax_summaries CASCADE;")
    op.execute("DROP TABLE IF EXISTS canonical_invoice_versions CASCADE;")
    op.execute("DROP TABLE IF EXISTS canonical_invoice_events CASCADE;")
    op.execute("DROP TABLE IF EXISTS canonical_invoice_lines CASCADE;")
    op.execute("DROP TABLE IF EXISTS canonical_invoices CASCADE;")
    op.execute("DROP FUNCTION IF EXISTS trg_canonical_invoices_strict_immutability CASCADE;")
