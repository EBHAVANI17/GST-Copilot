"""Reconciliation Human Review State Machine and Period Finalization Service (Phase 3).

Enforces:
- Auditable review decisions (APPROVE_CLAIM, REVERSE_4B2, HOLD_DELIVERY, DISPUTE_VENDOR,
  CONFIRM_SECTION_17_5).
- Statutory GSTR-3B Table 4 row mapping for review decisions.
- Role-based authorization for review actions (REVIEWER, ACCOUNTANT, TENANT_ADMIN).
- Period Finalization Lock preventing retroactive edits to locked tax periods.
- Administrative unlock with mandatory justification audit trail.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from gst_copilot.db.auth_models import TenantMembership
from gst_copilot.db.reconciliation_models import (
    PeriodFinalizationLock,
    ReconciliationReviewAction,
)


class PeriodLockedError(ValueError):
    """Raised when an operation attempts to modify a finalized/locked tax period."""

    pass


class ReviewAuthorizationError(ValueError):
    """Raised when a user lacks the required role to execute a review or lock action."""

    pass


VALID_ACTIONS = {
    "APPROVE_CLAIM": "4(A)(5)",
    "REVERSE_4B2": "4(B)(2)",
    "HOLD_DELIVERY": "4(B)(2)",
    "DISPUTE_VENDOR": "REVIEW",
    "CONFIRM_SECTION_17_5": "4(B)(1)",
}


async def record_review_action(
    session: AsyncSession,
    tenant_id: str,
    user_id: str,
    recipient_gstin: str,
    return_period: str,
    supplier_gstin: str,
    invoice_number: str,
    action: str,
    rationale: str,
    taxable_value: Decimal = Decimal("0.00"),
    tax_amount: Decimal = Decimal("0.00"),
) -> ReconciliationReviewAction:
    """Record a human review decision on an invoice item."""
    if action not in VALID_ACTIONS:
        raise ValueError(
            f"Invalid review action: {action}. Must be one of {set(VALID_ACTIONS.keys())}"
        )

    if not rationale or len(rationale.strip()) < 5:
        raise ValueError(
            "A clear, substantive rationale (min 5 chars) is mandatory for review decisions."
        )

    # 1. Period Lock Guard: cannot modify decisions if period is locked
    lock = await get_period_lock_status(session, tenant_id, recipient_gstin, return_period)
    if lock and lock.status == "LOCKED":
        raise PeriodLockedError(
            f"Tax period '{return_period}' for GSTIN '{recipient_gstin}' is LOCKED. "
            "Retroactive edits are barred by compliance policy."
        )

    # 2. Role Check: REVIEWER, ACCOUNTANT, or TENANT_ADMIN
    mem_stmt = select(TenantMembership).where(
        TenantMembership.tenant_id == tenant_id,
        TenantMembership.user_id == user_id,
        TenantMembership.status == "ACTIVE",
    )
    membership = await session.scalar(mem_stmt)
    if not membership or membership.role not in ("REVIEWER", "ACCOUNTANT", "TENANT_ADMIN"):
        raise ReviewAuthorizationError(
            f"User {user_id} does not hold an active review role in tenant {tenant_id}"
        )

    now = datetime.now(UTC)
    target_row = VALID_ACTIONS[action]

    # Set PostgreSQL context GUCs for database triggers
    await session.execute(text(f"SET LOCAL app.current_tenant_id = '{tenant_id}'"))
    await session.execute(text(f"SET LOCAL app.authenticated_user_id = '{user_id}'"))

    # 3. Check for existing review action (upsert)
    stmt = select(ReconciliationReviewAction).where(
        ReconciliationReviewAction.tenant_id == tenant_id,
        ReconciliationReviewAction.recipient_gstin == recipient_gstin,
        ReconciliationReviewAction.return_period == return_period,
        ReconciliationReviewAction.supplier_gstin == supplier_gstin,
        ReconciliationReviewAction.invoice_number == invoice_number,
    )
    existing = await session.scalar(stmt)

    if existing:
        existing.action = action
        existing.rationale = rationale
        existing.taxable_value = taxable_value
        existing.tax_amount = tax_amount
        existing.gstr3b_target_row = target_row
        existing.reviewed_by = user_id
        existing.reviewed_at = now
        await session.flush()
        return existing

    review = ReconciliationReviewAction(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        recipient_gstin=recipient_gstin,
        return_period=return_period,
        supplier_gstin=supplier_gstin,
        invoice_number=invoice_number,
        action=action,
        rationale=rationale,
        taxable_value=taxable_value,
        tax_amount=tax_amount,
        gstr3b_target_row=target_row,
        reviewed_by=user_id,
        reviewed_at=now,
    )
    session.add(review)
    await session.flush()
    return review


async def list_review_actions(
    session: AsyncSession,
    tenant_id: str,
    recipient_gstin: str,
    return_period: str,
) -> list[ReconciliationReviewAction]:
    """Retrieve all review decisions for a specific recipient and period."""
    stmt = (
        select(ReconciliationReviewAction)
        .where(
            ReconciliationReviewAction.tenant_id == tenant_id,
            ReconciliationReviewAction.recipient_gstin == recipient_gstin,
            ReconciliationReviewAction.return_period == return_period,
        )
        .order_by(ReconciliationReviewAction.reviewed_at.desc())
    )
    return list((await session.scalars(stmt)).all())


async def lock_tax_period(
    session: AsyncSession,
    tenant_id: str,
    user_id: str,
    recipient_gstin: str,
    return_period: str,
    gstr3b_snapshot: dict[str, Any],
    reconciliation_summary: dict[str, Any],
    excel_bytes: bytes | None = None,
) -> PeriodFinalizationLock:
    """Lock a tax period, freezing its reconciliation and GSTR-3B Table 4 numbers."""
    mem_stmt = select(TenantMembership).where(
        TenantMembership.tenant_id == tenant_id,
        TenantMembership.user_id == user_id,
        TenantMembership.status == "ACTIVE",
    )
    membership = await session.scalar(mem_stmt)
    if not membership or membership.role not in ("ACCOUNTANT", "TENANT_ADMIN"):
        raise ReviewAuthorizationError(
            f"User {user_id} does not hold an authorized lock role (ACCOUNTANT / TENANT_ADMIN)"
        )

    now = datetime.now(UTC)
    excel_hash = hashlib.sha256(excel_bytes).hexdigest() if excel_bytes else None

    # Set PostgreSQL context GUCs for database triggers
    await session.execute(text(f"SET LOCAL app.current_tenant_id = '{tenant_id}'"))
    await session.execute(text(f"SET LOCAL app.authenticated_user_id = '{user_id}'"))

    stmt = select(PeriodFinalizationLock).where(
        PeriodFinalizationLock.tenant_id == tenant_id,
        PeriodFinalizationLock.recipient_gstin == recipient_gstin,
        PeriodFinalizationLock.return_period == return_period,
    )
    existing = await session.scalar(stmt)

    if existing:
        existing.status = "LOCKED"
        existing.gstr3b_snapshot = gstr3b_snapshot
        existing.reconciliation_summary = reconciliation_summary
        existing.excel_pack_hash = excel_hash
        existing.locked_by = user_id
        existing.locked_at = now
        existing.unlocked_by = None
        existing.unlocked_at = None
        existing.unlock_reason = None
        await session.flush()
        return existing

    lock = PeriodFinalizationLock(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        recipient_gstin=recipient_gstin,
        return_period=return_period,
        status="LOCKED",
        gstr3b_snapshot=gstr3b_snapshot,
        reconciliation_summary=reconciliation_summary,
        excel_pack_hash=excel_hash,
        locked_by=user_id,
        locked_at=now,
    )
    session.add(lock)
    await session.flush()
    return lock


async def unlock_tax_period(
    session: AsyncSession,
    tenant_id: str,
    user_id: str,
    recipient_gstin: str,
    return_period: str,
    unlock_reason: str,
) -> PeriodFinalizationLock:
    """Admin unlock for a previously finalized tax period with mandatory justification."""
    if not unlock_reason or len(unlock_reason.strip()) < 10:
        raise ValueError(
            "An explicit, detailed unlock reason (min 10 chars) is required to unlock a period."
        )

    mem_stmt = select(TenantMembership).where(
        TenantMembership.tenant_id == tenant_id,
        TenantMembership.user_id == user_id,
        TenantMembership.status == "ACTIVE",
    )
    membership = await session.scalar(mem_stmt)
    if not membership or membership.role != "TENANT_ADMIN":
        raise ReviewAuthorizationError(
            f"User {user_id} is not TENANT_ADMIN. Only TENANT_ADMIN may unlock a finalized period."
        )

    lock = await get_period_lock_status(session, tenant_id, recipient_gstin, return_period)
    if not lock or lock.status != "LOCKED":
        raise ValueError(f"Period '{return_period}' is not in LOCKED status.")

    now = datetime.now(UTC)

    # Set PostgreSQL context GUCs for database triggers
    await session.execute(text(f"SET LOCAL app.current_tenant_id = '{tenant_id}'"))
    await session.execute(text(f"SET LOCAL app.authenticated_user_id = '{user_id}'"))

    lock.status = "UNLOCKED"
    lock.unlocked_by = user_id
    lock.unlocked_at = now
    lock.unlock_reason = unlock_reason

    await session.flush()
    return lock


async def get_period_lock_status(
    session: AsyncSession,
    tenant_id: str,
    recipient_gstin: str,
    return_period: str,
) -> PeriodFinalizationLock | None:
    """Retrieve current lock status of a return period."""
    stmt = select(PeriodFinalizationLock).where(
        PeriodFinalizationLock.tenant_id == tenant_id,
        PeriodFinalizationLock.recipient_gstin == recipient_gstin,
        PeriodFinalizationLock.return_period == return_period,
    )
    return await session.scalar(stmt)
