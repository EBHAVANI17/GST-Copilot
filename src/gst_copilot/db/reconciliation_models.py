"""SQLAlchemy models for Phase 3 Reconciliation Review Actions and Period Finalization Locks.

Provides:
- ReconciliationReviewAction: auditable human review decisions for reconciliation items.
- PeriodFinalizationLock: statutory finalization lock freezing GSTR-3B Table 4 for a return period.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    CHAR,
    VARCHAR,
    CheckConstraint,
    ForeignKeyConstraint,
    Numeric,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from gst_copilot.db.base import Base


class ReconciliationReviewAction(Base):
    """Auditable review action taken on an invoice item during reconciliation."""

    __tablename__ = "reconciliation_review_actions"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(VARCHAR(64), nullable=False, index=True)
    recipient_gstin: Mapped[str] = mapped_column(CHAR(15), nullable=False)
    return_period: Mapped[str] = mapped_column(CHAR(7), nullable=False)  # e.g. "2024-06"
    supplier_gstin: Mapped[str] = mapped_column(CHAR(15), nullable=False)
    invoice_number: Mapped[str] = mapped_column(VARCHAR(50), nullable=False)

    action: Mapped[str] = mapped_column(VARCHAR(30), nullable=False)
    rationale: Mapped[str] = mapped_column(Text, nullable=False)
    taxable_value: Mapped[Decimal] = mapped_column(
        Numeric(15, 2), nullable=False, default=Decimal("0.00")
    )
    tax_amount: Mapped[Decimal] = mapped_column(
        Numeric(15, 2), nullable=False, default=Decimal("0.00")
    )
    gstr3b_target_row: Mapped[str] = mapped_column(VARCHAR(20), nullable=False, default="4(A)(5)")

    reviewed_by: Mapped[str] = mapped_column(VARCHAR(64), nullable=False)
    reviewed_at: Mapped[datetime] = mapped_column(nullable=False)

    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "recipient_gstin",
            "return_period",
            "supplier_gstin",
            "invoice_number",
            name="uq_reconciliation_review_target",
        ),
        CheckConstraint(
            "action IN ('APPROVE_CLAIM', 'REVERSE_4B2', 'HOLD_DELIVERY', "
            "'DISPUTE_VENDOR', 'CONFIRM_SECTION_17_5')",
            name="chk_review_action_valid",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "reviewed_by"],
            ["tenant_memberships.tenant_id", "tenant_memberships.user_id"],
            name="fk_review_action_membership",
            ondelete="RESTRICT",
        ),
    )


class PeriodFinalizationLock(Base):
    """Statutory lock freezing reconciliation return figures for a specific tax period."""

    __tablename__ = "period_finalization_locks"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(VARCHAR(64), nullable=False, index=True)
    recipient_gstin: Mapped[str] = mapped_column(CHAR(15), nullable=False)
    return_period: Mapped[str] = mapped_column(CHAR(7), nullable=False)

    status: Mapped[str] = mapped_column(VARCHAR(20), nullable=False, default="LOCKED")
    gstr3b_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    reconciliation_summary: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    excel_pack_hash: Mapped[str | None] = mapped_column(CHAR(64), nullable=True)

    locked_by: Mapped[str] = mapped_column(VARCHAR(64), nullable=False)
    locked_at: Mapped[datetime] = mapped_column(nullable=False)

    unlocked_by: Mapped[str | None] = mapped_column(VARCHAR(64), nullable=True)
    unlocked_at: Mapped[datetime | None] = mapped_column(nullable=True)
    unlock_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "recipient_gstin",
            "return_period",
            name="uq_tenant_period_lock",
        ),
        CheckConstraint(
            "status IN ('LOCKED', 'UNLOCKED')",
            name="chk_period_lock_status",
        ),
        CheckConstraint(
            "(status != 'UNLOCKED' OR unlock_reason IS NOT NULL)",
            name="chk_period_unlock_reason",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "locked_by"],
            ["tenant_memberships.tenant_id", "tenant_memberships.user_id"],
            name="fk_period_lock_membership",
            ondelete="RESTRICT",
        ),
    )
