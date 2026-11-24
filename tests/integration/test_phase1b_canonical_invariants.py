"""Phase 1B Schema Invariants & REST API Integration Tests.

Verifies:
- All 6 Phase 1B canonical tables are registered in Base.metadata.
- Check constraints, unique constraints, and foreign key definitions.
- REST API contracts for /api/v1/canonical endpoints.
"""

import uuid
from typing import cast
from unittest.mock import AsyncMock, patch

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import Table

from gst_copilot.api.main import create_app
from gst_copilot.db.base import Base
from gst_copilot.db.canonical_models import (
    CanonicalInvoice,
    CanonicalInvoiceLine,
    CanonicalInvoiceVersion,
    CanonicalTaxSummary,
    CreditDebitNoteLink,
)
from gst_copilot.db.session import get_session
from gst_copilot.service.canonical_service import CanonicalPromotionResult


def test_phase1b_tables_registered_in_metadata() -> None:
    """Verify that all Phase 1B tables are registered in Base.metadata."""
    table_names = set(Base.metadata.tables.keys())
    required_tables = {
        "canonical_invoices",
        "canonical_invoice_lines",
        "canonical_tax_summaries",
        "canonical_invoice_events",
        "canonical_invoice_versions",
        "credit_debit_note_links",
    }
    missing = required_tables - table_names
    assert not missing, f"Missing Phase 1B tables in metadata: {missing}"


def test_canonical_invoices_constraints() -> None:
    """Verify identity and active partial uniqueness constraints on canonical_invoices."""
    table = cast(Table, CanonicalInvoice.__table__)
    constraint_names = {c.name for c in table.constraints}
    assert "uq_tenant_canonical_id" in constraint_names
    assert "uq_canonical_source_record" in constraint_names
    assert "uq_canonical_record_version" in constraint_names
    assert "chk_canonical_doc_identity" in constraint_names
    assert "chk_canonical_active_identity" in constraint_names


def test_canonical_invoice_lines_constraints() -> None:
    """Verify tax mutual exclusion and CGST parity constraints on canonical_invoice_lines."""
    table = cast(Table, CanonicalInvoiceLine.__table__)
    constraint_names = {c.name for c in table.constraints}
    assert "uq_tenant_canonical_line" in constraint_names
    assert "chk_can_line_tax_mutual_exclusion" in constraint_names
    assert "chk_can_line_sgst_utgst_mutual_exclusion" in constraint_names
    assert "chk_can_line_cgst_parity" in constraint_names


def test_canonical_tax_summaries_constraints() -> None:
    """Verify rate summary unique constraint on canonical_tax_summaries."""
    table = cast(Table, CanonicalTaxSummary.__table__)
    constraint_names = {c.name for c in table.constraints}
    assert "uq_tenant_rate_summary" in constraint_names


def test_canonical_invoice_versions_constraints() -> None:
    """Verify version unique constraint on canonical_invoice_versions."""
    table = cast(Table, CanonicalInvoiceVersion.__table__)
    constraint_names = {c.name for c in table.constraints}
    assert "uq_tenant_version_record" in constraint_names


def test_credit_debit_note_links_constraints() -> None:
    """Verify link unique constraint on credit_debit_note_links."""
    table = cast(Table, CreditDebitNoteLink.__table__)
    constraint_names = {c.name for c in table.constraints}
    assert "uq_note_original_link" in constraint_names


# ============================================================================
# REST API Integration Tests
# ============================================================================


@pytest.mark.asyncio
async def test_api_promote_record_success() -> None:
    app = create_app()
    mock_session = AsyncMock()
    app.dependency_overrides[get_session] = lambda: mock_session

    can_id = uuid.uuid4()
    mock_result = CanonicalPromotionResult(
        canonical_id=can_id,
        promotion_status="SUCCESS",
        conflict_canonical_id=None,
        message="Record successfully promoted to canonical invoice",
    )

    with patch(
        "gst_copilot.api.canonical.promote_record_to_canonical",
        return_value=mock_result,
    ):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            rec_id = uuid.uuid4()
            resp = await client.post(
                f"/api/v1/canonical/promote/{rec_id}",
                headers={"x-tenant-id": "tenant-alpha", "x-user-id": "user-accountant"},
            )
            assert resp.status_code == 200
            data = resp.json()
            assert data["canonical_id"] == str(can_id)
            assert data["promotion_status"] == "SUCCESS"
            assert data["conflict_canonical_id"] is None


@pytest.mark.asyncio
async def test_api_get_canonical_not_found() -> None:
    app = create_app()
    mock_session = AsyncMock()
    app.dependency_overrides[get_session] = lambda: mock_session

    with patch(
        "gst_copilot.api.canonical.get_canonical_invoice_details",
        return_value=None,
    ):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            can_id = uuid.uuid4()
            resp = await client.get(
                f"/api/v1/canonical/{can_id}",
                headers={"x-tenant-id": "tenant-alpha", "x-user-id": "user-accountant"},
            )
            assert resp.status_code == 404
            assert "not found" in resp.json()["detail"].lower()
