"""Phase 3 Reconciliation Review Actions and Period Finalization Locks.

Revision ID: 0009
Revises: 0008
Create Date: 2026-11-24
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. Reconciliation Review Actions Table
    op.execute(r"""
CREATE TABLE reconciliation_review_actions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id VARCHAR(64) NOT NULL,
    recipient_gstin CHAR(15) NOT NULL,
    return_period CHAR(7) NOT NULL,
    supplier_gstin CHAR(15) NOT NULL,
    invoice_number VARCHAR(50) NOT NULL,

    action VARCHAR(30) NOT NULL,
    rationale TEXT NOT NULL,
    taxable_value NUMERIC(15, 2) NOT NULL DEFAULT 0.00,
    tax_amount NUMERIC(15, 2) NOT NULL DEFAULT 0.00,
    gstr3b_target_row VARCHAR(20) NOT NULL DEFAULT '4(A)(5)',

    reviewed_by VARCHAR(64) NOT NULL,
    reviewed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT uq_reconciliation_review_target UNIQUE (
        tenant_id, recipient_gstin, return_period, supplier_gstin, invoice_number
    ),
    CONSTRAINT chk_review_action_valid CHECK (
        action IN ('APPROVE_CLAIM', 'REVERSE_4B2', 'HOLD_DELIVERY', 'DISPUTE_VENDOR', 'CONFIRM_SECTION_17_5')
    ),
    CONSTRAINT fk_review_action_membership FOREIGN KEY (tenant_id, reviewed_by)
        REFERENCES tenant_memberships(tenant_id, user_id) ON DELETE RESTRICT
);

CREATE INDEX idx_reconciliation_review_period ON reconciliation_review_actions (
    tenant_id, recipient_gstin, return_period
);
""")

    # 2. Period Finalization Locks Table
    op.execute(r"""
CREATE TABLE period_finalization_locks (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id VARCHAR(64) NOT NULL,
    recipient_gstin CHAR(15) NOT NULL,
    return_period CHAR(7) NOT NULL,

    status VARCHAR(20) NOT NULL DEFAULT 'LOCKED',
    gstr3b_snapshot JSONB NOT NULL DEFAULT '{}'::jsonb,
    reconciliation_summary JSONB NOT NULL DEFAULT '{}'::jsonb,
    excel_pack_hash CHAR(64),

    locked_by VARCHAR(64) NOT NULL,
    locked_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    unlocked_by VARCHAR(64),
    unlocked_at TIMESTAMPTZ,
    unlock_reason TEXT,

    CONSTRAINT uq_tenant_period_lock UNIQUE (
        tenant_id, recipient_gstin, return_period
    ),
    CONSTRAINT chk_period_lock_status CHECK (
        status IN ('LOCKED', 'UNLOCKED')
    ),
    CONSTRAINT chk_period_unlock_reason CHECK (
        status != 'UNLOCKED' OR unlock_reason IS NOT NULL
    ),
    CONSTRAINT fk_period_lock_membership FOREIGN KEY (tenant_id, locked_by)
        REFERENCES tenant_memberships(tenant_id, user_id) ON DELETE RESTRICT
);

CREATE INDEX idx_period_lock_lookup ON period_finalization_locks (
    tenant_id, recipient_gstin, return_period
);

-- RLS Enablement, Forcing & Tenant Isolation Policies
ALTER TABLE reconciliation_review_actions ENABLE ROW LEVEL SECURITY;
ALTER TABLE reconciliation_review_actions FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_reconciliation_review_actions_policy ON reconciliation_review_actions
    FOR ALL TO gst_app_user
    USING (tenant_id = current_setting('app.current_tenant_id', true))
    WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));

ALTER TABLE period_finalization_locks ENABLE ROW LEVEL SECURITY;
ALTER TABLE period_finalization_locks FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_period_finalization_locks_policy ON period_finalization_locks
    FOR ALL TO gst_app_user
    USING (tenant_id = current_setting('app.current_tenant_id', true))
    WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true));

GRANT SELECT, INSERT, UPDATE ON reconciliation_review_actions, period_finalization_locks TO gst_app_user;
""")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS period_finalization_locks CASCADE;")
    op.execute("DROP TABLE IF EXISTS reconciliation_review_actions CASCADE;")
