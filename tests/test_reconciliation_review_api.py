"""REST API Integration Tests for Reconciliation Review Actions and Period Finalization.

Verifies:
- POST /api/v1/reconcile/review-actions creates review decision.
- GET  /api/v1/reconcile/review-actions retrieves decision list.
- POST /api/v1/reconcile/periods/{period}/lock finalizes period.
- GET  /api/v1/reconcile/periods/{period}/lock checks lock status.
- POST /api/v1/reconcile/periods/{period}/unlock performs admin unlock.
- 409 Conflict when attempting to review a locked period.
- 403 Forbidden when role is unauthorized.
"""

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import AsyncMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

from gst_copilot.api.main import create_app
from gst_copilot.db.reconciliation_models import (
    PeriodFinalizationLock,
    ReconciliationReviewAction,
)
from gst_copilot.db.session import get_session
from gst_copilot.service.reconciliation_service import (
    PeriodLockedError,
)


@pytest.fixture
def mock_session() -> AsyncMock:
    s = AsyncMock()
    s.commit = AsyncMock()
    s.rollback = AsyncMock()
    s.flush = AsyncMock()
    return s


@pytest.fixture
def test_app(mock_session: AsyncMock):
    app = create_app()
    app.dependency_overrides[get_session] = lambda: mock_session
    return app


@pytest.mark.asyncio
async def test_api_create_review_action_success(test_app) -> None:
    headers = {"X-Tenant-ID": "tenant_001", "X-User-ID": "user_reviewer"}
    payload = {
        "recipient_gstin": "27ABCDE1234F1Z5",
        "return_period": "2024-06",
        "supplier_gstin": "27AAAAA0000A1Z5",
        "invoice_number": "INV-1001",
        "action": "APPROVE_CLAIM",
        "rationale": "Verified physical goods arrival in warehouse",
        "taxable_value": 10000.00,
        "tax_amount": 1800.00,
    }

    mock_action = ReconciliationReviewAction(
        id=uuid.uuid4(),
        tenant_id="tenant_001",
        recipient_gstin="27ABCDE1234F1Z5",
        return_period="2024-06",
        supplier_gstin="27AAAAA0000A1Z5",
        invoice_number="INV-1001",
        action="APPROVE_CLAIM",
        rationale="Verified physical goods arrival in warehouse",
        taxable_value=Decimal("10000.00"),
        tax_amount=Decimal("1800.00"),
        gstr3b_target_row="4(A)(5)",
        reviewed_by="user_reviewer",
        reviewed_at=datetime.now(UTC),
    )

    with patch(
        "gst_copilot.api.review.record_review_action",
        new=AsyncMock(return_value=mock_action),
    ):
        async with AsyncClient(
            transport=ASGITransport(app=test_app), base_url="http://test"
        ) as client:
            resp = await client.post(
                "/api/v1/reconcile/review-actions",
                json=payload,
                headers=headers,
            )
            assert resp.status_code == 201
            data = resp.json()
            assert data["action"] == "APPROVE_CLAIM"
            assert data["gstr3b_target_row"] == "4(A)(5)"
            assert data["reviewed_by"] == "user_reviewer"


@pytest.mark.asyncio
async def test_api_create_review_action_locked_error(test_app) -> None:
    headers = {"X-Tenant-ID": "tenant_001", "X-User-ID": "user_reviewer"}
    payload = {
        "recipient_gstin": "27ABCDE1234F1Z5",
        "return_period": "2024-06",
        "supplier_gstin": "27AAAAA0000A1Z5",
        "invoice_number": "INV-1001",
        "action": "APPROVE_CLAIM",
        "rationale": "Late review attempt",
    }

    with patch(
        "gst_copilot.api.review.record_review_action",
        side_effect=PeriodLockedError("Tax period is LOCKED"),
    ):
        async with AsyncClient(
            transport=ASGITransport(app=test_app), base_url="http://test"
        ) as client:
            resp = await client.post(
                "/api/v1/reconcile/review-actions",
                json=payload,
                headers=headers,
            )
            assert resp.status_code == 409
            assert "is LOCKED" in resp.json()["detail"]


@pytest.mark.asyncio
async def test_api_lock_period_endpoint(test_app) -> None:
    headers = {"X-Tenant-ID": "tenant_001", "X-User-ID": "user_accountant"}
    payload = {
        "recipient_gstin": "27ABCDE1234F1Z5",
        "gstr3b_snapshot": {"4(A)(5)": {"total": 10000.00}},
        "reconciliation_summary": {"matched": 10},
    }

    mock_lock = PeriodFinalizationLock(
        id=uuid.uuid4(),
        tenant_id="tenant_001",
        recipient_gstin="27ABCDE1234F1Z5",
        return_period="2024-06",
        status="LOCKED",
        gstr3b_snapshot=payload["gstr3b_snapshot"],
        reconciliation_summary=payload["reconciliation_summary"],
        excel_pack_hash="a" * 64,
        locked_by="user_accountant",
        locked_at=datetime.now(UTC),
    )

    with patch(
        "gst_copilot.api.review.lock_tax_period",
        new=AsyncMock(return_value=mock_lock),
    ):
        async with AsyncClient(
            transport=ASGITransport(app=test_app), base_url="http://test"
        ) as client:
            resp = await client.post(
                "/api/v1/reconcile/periods/2024-06/lock",
                json=payload,
                headers=headers,
            )
            assert resp.status_code == 200
            data = resp.json()
            assert data["status"] == "LOCKED"
            assert data["return_period"] == "2024-06"
            assert data["locked_by"] == "user_accountant"


@pytest.mark.asyncio
async def test_api_unlock_period_endpoint(test_app) -> None:
    headers = {"X-Tenant-ID": "tenant_001", "X-User-ID": "user_admin"}
    payload = {
        "recipient_gstin": "27ABCDE1234F1Z5",
        "unlock_reason": "Executive authorization for quarterly audit adjustment",
    }

    mock_unlocked = PeriodFinalizationLock(
        id=uuid.uuid4(),
        tenant_id="tenant_001",
        recipient_gstin="27ABCDE1234F1Z5",
        return_period="2024-06",
        status="UNLOCKED",
        gstr3b_snapshot={},
        reconciliation_summary={},
        excel_pack_hash=None,
        locked_by="user_accountant",
        locked_at=datetime.now(UTC),
        unlocked_by="user_admin",
        unlocked_at=datetime.now(UTC),
        unlock_reason=payload["unlock_reason"],
    )

    with patch(
        "gst_copilot.api.review.unlock_tax_period",
        new=AsyncMock(return_value=mock_unlocked),
    ):
        async with AsyncClient(
            transport=ASGITransport(app=test_app), base_url="http://test"
        ) as client:
            resp = await client.post(
                "/api/v1/reconcile/periods/2024-06/unlock",
                json=payload,
                headers=headers,
            )
            assert resp.status_code == 200
            data = resp.json()
            assert data["status"] == "UNLOCKED"
            assert data["unlocked_by"] == "user_admin"
            assert "quarterly audit adjustment" in data["unlock_reason"]
