"""Unit and service tests for Reconciliation Review State Machine & Period Finalization Service.

Verifies:
- Review action recording with target GSTR-3B row assignment.
- Role-based authorization checks (REVIEWER, ACCOUNTANT, TENANT_ADMIN).
- Period Lock guard preventing review modifications on locked tax periods.
- Period locking with GSTR-3B Table 4 snapshot and Excel SHA-256 hash.
- Administrative unlock with mandatory justification audit trail.
"""

from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from gst_copilot.db.auth_models import TenantMembership
from gst_copilot.db.reconciliation_models import (
    PeriodFinalizationLock,
)
from gst_copilot.service.reconciliation_service import (
    PeriodLockedError,
    ReviewAuthorizationError,
    lock_tax_period,
    record_review_action,
    unlock_tax_period,
)


def _make_session() -> AsyncMock:
    s = AsyncMock(spec=AsyncSession)
    s.add = MagicMock()
    s.flush = AsyncMock()
    s.commit = AsyncMock()
    s.execute = AsyncMock()
    return s


@pytest.mark.asyncio
async def test_record_review_action_success() -> None:
    session = _make_session()
    tenant_id = "tenant_test"
    user_id = "user_reviewer"

    membership = TenantMembership(
        tenant_id=tenant_id,
        user_id=user_id,
        role="REVIEWER",
        status="ACTIVE",
    )
    # 1st call: lock status (unlocked), 2nd call: membership, 3rd call: existing action
    session.scalar.side_effect = [None, membership, None]

    action = await record_review_action(
        session=session,
        tenant_id=tenant_id,
        user_id=user_id,
        recipient_gstin="27ABCDE1234F1Z5",
        return_period="2024-06",
        supplier_gstin="27AAAAA0000A1Z5",
        invoice_number="INV-1001",
        action="APPROVE_CLAIM",
        rationale="Goods physically received and 2B matched",
        taxable_value=Decimal("10000.00"),
        tax_amount=Decimal("1800.00"),
    )

    assert action.action == "APPROVE_CLAIM"
    assert action.gstr3b_target_row == "4(A)(5)"
    assert action.reviewed_by == user_id
    session.add.assert_called_once()
    session.flush.assert_awaited()


@pytest.mark.asyncio
async def test_record_review_action_blocked_by_period_lock() -> None:
    session = _make_session()
    tenant_id = "tenant_test"
    user_id = "user_reviewer"

    # Active lock exists on period
    lock = PeriodFinalizationLock(
        tenant_id=tenant_id,
        recipient_gstin="27ABCDE1234F1Z5",
        return_period="2024-06",
        status="LOCKED",
        locked_by="user_admin",
        locked_at=datetime.now(UTC),
    )
    session.scalar.return_value = lock

    with pytest.raises(PeriodLockedError, match="is LOCKED"):
        await record_review_action(
            session=session,
            tenant_id=tenant_id,
            user_id=user_id,
            recipient_gstin="27ABCDE1234F1Z5",
            return_period="2024-06",
            supplier_gstin="27AAAAA0000A1Z5",
            invoice_number="INV-1001",
            action="APPROVE_CLAIM",
            rationale="Late review attempt",
        )


@pytest.mark.asyncio
async def test_record_review_action_unauthorized_role() -> None:
    session = _make_session()
    tenant_id = "tenant_test"
    user_id = "user_auditor"

    membership = TenantMembership(
        tenant_id=tenant_id,
        user_id=user_id,
        role="AUDITOR",  # Read-only role, cannot sign-off review actions
        status="ACTIVE",
    )
    session.scalar.side_effect = [None, membership]

    with pytest.raises(ReviewAuthorizationError, match="does not hold an active review role"):
        await record_review_action(
            session=session,
            tenant_id=tenant_id,
            user_id=user_id,
            recipient_gstin="27ABCDE1234F1Z5",
            return_period="2024-06",
            supplier_gstin="27AAAAA0000A1Z5",
            invoice_number="INV-1001",
            action="REVERSE_4B2",
            rationale="Auditor attempting reversal",
        )


@pytest.mark.asyncio
async def test_record_review_action_validation_checks() -> None:
    session = _make_session()

    # Invalid action
    with pytest.raises(ValueError, match="Invalid review action"):
        await record_review_action(
            session=session,
            tenant_id="t1",
            user_id="u1",
            recipient_gstin="27ABCDE1234F1Z5",
            return_period="2024-06",
            supplier_gstin="27AAAAA0000A1Z5",
            invoice_number="INV-1001",
            action="UNKNOWN_ACTION",
            rationale="Valid rationale here",
        )

    # Empty/short rationale
    with pytest.raises(ValueError, match="substantive rationale"):
        await record_review_action(
            session=session,
            tenant_id="t1",
            user_id="u1",
            recipient_gstin="27ABCDE1234F1Z5",
            return_period="2024-06",
            supplier_gstin="27AAAAA0000A1Z5",
            invoice_number="INV-1001",
            action="HOLD_DELIVERY",
            rationale="ok",
        )


@pytest.mark.asyncio
async def test_lock_tax_period_success() -> None:
    session = _make_session()
    tenant_id = "tenant_test"
    user_id = "user_accountant"

    membership = TenantMembership(
        tenant_id=tenant_id,
        user_id=user_id,
        role="ACCOUNTANT",
        status="ACTIVE",
    )
    # 1st call: membership check, 2nd call: existing lock check (None)
    session.scalar.side_effect = [membership, None]

    sample_snapshot = {
        "4(A)(5)": {"total": 50000.00},
        "4(B)(2)": {"total": 5000.00},
        "4(C)": {"total": 45000.00},
    }
    sample_summary = {"matched": 40, "exceptions": 2}
    fake_excel = b"fake-excel-content-for-hashing"

    lock = await lock_tax_period(
        session=session,
        tenant_id=tenant_id,
        user_id=user_id,
        recipient_gstin="27ABCDE1234F1Z5",
        return_period="2024-06",
        gstr3b_snapshot=sample_snapshot,
        reconciliation_summary=sample_summary,
        excel_bytes=fake_excel,
    )

    assert lock.status == "LOCKED"
    assert lock.locked_by == user_id
    assert lock.excel_pack_hash is not None
    assert len(lock.excel_pack_hash) == 64  # SHA-256
    session.add.assert_called_once()
    session.flush.assert_awaited()


@pytest.mark.asyncio
async def test_unlock_tax_period_by_admin() -> None:
    session = _make_session()
    tenant_id = "tenant_test"
    admin_id = "user_admin"

    membership = TenantMembership(
        tenant_id=tenant_id,
        user_id=admin_id,
        role="TENANT_ADMIN",
        status="ACTIVE",
    )
    existing_lock = PeriodFinalizationLock(
        tenant_id=tenant_id,
        recipient_gstin="27ABCDE1234F1Z5",
        return_period="2024-06",
        status="LOCKED",
        locked_by="user_accountant",
        locked_at=datetime.now(UTC),
    )
    # 1st call: membership check, 2nd call: get_period_lock_status
    session.scalar.side_effect = [membership, existing_lock]

    unlocked = await unlock_tax_period(
        session=session,
        tenant_id=tenant_id,
        user_id=admin_id,
        recipient_gstin="27ABCDE1234F1Z5",
        return_period="2024-06",
        unlock_reason="Authorized revision for supplier credit note late entry",
    )

    assert unlocked.status == "UNLOCKED"
    assert unlocked.unlocked_by == admin_id
    assert unlocked.unlock_reason == "Authorized revision for supplier credit note late entry"
    session.flush.assert_awaited()


@pytest.mark.asyncio
async def test_unlock_tax_period_non_admin_rejected() -> None:
    session = _make_session()
    tenant_id = "tenant_test"
    user_id = "user_accountant"

    membership = TenantMembership(
        tenant_id=tenant_id,
        user_id=user_id,
        role="ACCOUNTANT",  # Non-admin cannot unlock
        status="ACTIVE",
    )
    session.scalar.return_value = membership

    with pytest.raises(ReviewAuthorizationError, match="Only TENANT_ADMIN may unlock"):
        await unlock_tax_period(
            session=session,
            tenant_id=tenant_id,
            user_id=user_id,
            recipient_gstin="27ABCDE1234F1Z5",
            return_period="2024-06",
            unlock_reason="Accountant trying to unlock",
        )
