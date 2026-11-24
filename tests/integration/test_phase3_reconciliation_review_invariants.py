"""Phase 3 Schema Invariants & Table Constraints Integration Tests.

Verifies:
- All Phase 3 tables are registered in Base.metadata.
- Check constraints, unique constraints, and foreign key definitions.
"""

from typing import cast

from sqlalchemy import Table

from gst_copilot.db.base import Base
from gst_copilot.db.reconciliation_models import (
    PeriodFinalizationLock,
    ReconciliationReviewAction,
)


def test_phase3_tables_registered_in_metadata() -> None:
    """Verify that all Phase 3 tables are registered in Base.metadata."""
    table_names = set(Base.metadata.tables.keys())
    required_tables = {
        "reconciliation_review_actions",
        "period_finalization_locks",
    }
    missing = required_tables - table_names
    assert not missing, f"Missing Phase 3 tables in metadata: {missing}"


def test_reconciliation_review_actions_constraints() -> None:
    """Verify constraints on reconciliation_review_actions."""
    table = cast(Table, ReconciliationReviewAction.__table__)
    constraint_names = {c.name for c in table.constraints}
    assert "uq_reconciliation_review_target" in constraint_names
    assert "chk_review_action_valid" in constraint_names
    assert "fk_review_action_membership" in constraint_names


def test_period_finalization_locks_constraints() -> None:
    """Verify constraints on period_finalization_locks."""
    table = cast(Table, PeriodFinalizationLock.__table__)
    constraint_names = {c.name for c in table.constraints}
    assert "uq_tenant_period_lock" in constraint_names
    assert "chk_period_lock_status" in constraint_names
    assert "chk_period_unlock_reason" in constraint_names
    assert "fk_period_lock_membership" in constraint_names
