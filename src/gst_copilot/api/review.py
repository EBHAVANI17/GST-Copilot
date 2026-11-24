"""FastAPI router for Phase 3 Reconciliation Review Actions and Period Finalization Locks.

Endpoints:
- POST /api/v1/reconcile/review-actions
- GET  /api/v1/reconcile/review-actions
- POST /api/v1/reconcile/periods/{return_period}/lock
- GET  /api/v1/reconcile/periods/{return_period}/lock
- POST /api/v1/reconcile/periods/{return_period}/unlock
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession

from gst_copilot.db.session import get_session
from gst_copilot.service.reconciliation_service import (
    PeriodLockedError,
    ReviewAuthorizationError,
    get_period_lock_status,
    list_review_actions,
    lock_tax_period,
    record_review_action,
    unlock_tax_period,
)

router = APIRouter(prefix="/api/v1/reconcile", tags=["reconciliation-review"])


# Pydantic Schemas
class ReviewActionCreate(BaseModel):
    recipient_gstin: str
    return_period: str
    supplier_gstin: str
    invoice_number: str
    action: str
    rationale: str
    taxable_value: Decimal = Decimal("0.00")
    tax_amount: Decimal = Decimal("0.00")


class ReviewActionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: str
    recipient_gstin: str
    return_period: str
    supplier_gstin: str
    invoice_number: str
    action: str
    rationale: str
    taxable_value: Decimal
    tax_amount: Decimal
    gstr3b_target_row: str
    reviewed_by: str
    reviewed_at: datetime


class PeriodLockCreate(BaseModel):
    recipient_gstin: str
    gstr3b_snapshot: dict[str, Any]
    reconciliation_summary: dict[str, Any]


class PeriodUnlockRequest(BaseModel):
    recipient_gstin: str
    unlock_reason: str


class PeriodLockOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: str
    recipient_gstin: str
    return_period: str
    status: str
    gstr3b_snapshot: dict[str, Any]
    reconciliation_summary: dict[str, Any]
    excel_pack_hash: str | None
    locked_by: str
    locked_at: datetime
    unlocked_by: str | None
    unlocked_at: datetime | None
    unlock_reason: str | None


@router.post(
    "/review-actions",
    response_model=ReviewActionOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_review_action_endpoint(
    req: ReviewActionCreate,
    x_tenant_id: Annotated[str, Header(alias="X-Tenant-ID")],
    x_user_id: Annotated[str, Header(alias="X-User-ID")],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> ReviewActionOut:
    """Record an auditable review decision for an invoice item."""
    try:
        action = await record_review_action(
            session=session,
            tenant_id=x_tenant_id,
            user_id=x_user_id,
            recipient_gstin=req.recipient_gstin,
            return_period=req.return_period,
            supplier_gstin=req.supplier_gstin,
            invoice_number=req.invoice_number,
            action=req.action,
            rationale=req.rationale,
            taxable_value=req.taxable_value,
            tax_amount=req.tax_amount,
        )
        await session.commit()
        return ReviewActionOut.model_validate(action)
    except PeriodLockedError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except ReviewAuthorizationError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc


@router.get(
    "/review-actions",
    response_model=list[ReviewActionOut],
)
async def get_review_actions_endpoint(
    recipient_gstin: Annotated[str, Query()],
    return_period: Annotated[str, Query()],
    x_tenant_id: Annotated[str, Header(alias="X-Tenant-ID")],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> list[ReviewActionOut]:
    """Retrieve all recorded review decisions for a tax period."""
    actions = await list_review_actions(
        session=session,
        tenant_id=x_tenant_id,
        recipient_gstin=recipient_gstin,
        return_period=return_period,
    )
    return [ReviewActionOut.model_validate(a) for a in actions]


@router.post(
    "/periods/{return_period}/lock",
    response_model=PeriodLockOut,
)
async def lock_period_endpoint(
    return_period: str,
    req: PeriodLockCreate,
    x_tenant_id: Annotated[str, Header(alias="X-Tenant-ID")],
    x_user_id: Annotated[str, Header(alias="X-User-ID")],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> PeriodLockOut:
    """Finalize and freeze Form GSTR-3B Table 4 returns for a tax period."""
    try:
        lock = await lock_tax_period(
            session=session,
            tenant_id=x_tenant_id,
            user_id=x_user_id,
            recipient_gstin=req.recipient_gstin,
            return_period=return_period,
            gstr3b_snapshot=req.gstr3b_snapshot,
            reconciliation_summary=req.reconciliation_summary,
        )
        await session.commit()
        return PeriodLockOut.model_validate(lock)
    except ReviewAuthorizationError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc


@router.get(
    "/periods/{return_period}/lock",
    response_model=PeriodLockOut | None,
)
async def get_period_lock_endpoint(
    return_period: str,
    recipient_gstin: Annotated[str, Query()],
    x_tenant_id: Annotated[str, Header(alias="X-Tenant-ID")],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> PeriodLockOut | None:
    """Check finalization lock status for a return period."""
    lock = await get_period_lock_status(
        session=session,
        tenant_id=x_tenant_id,
        recipient_gstin=recipient_gstin,
        return_period=return_period,
    )
    if not lock:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No finalization lock found for period {return_period}",
        )
    return PeriodLockOut.model_validate(lock)


@router.post(
    "/periods/{return_period}/unlock",
    response_model=PeriodLockOut,
)
async def unlock_period_endpoint(
    return_period: str,
    req: PeriodUnlockRequest,
    x_tenant_id: Annotated[str, Header(alias="X-Tenant-ID")],
    x_user_id: Annotated[str, Header(alias="X-User-ID")],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> PeriodLockOut:
    """Admin unlock of a finalized return period with mandatory justification."""
    try:
        lock = await unlock_tax_period(
            session=session,
            tenant_id=x_tenant_id,
            user_id=x_user_id,
            recipient_gstin=req.recipient_gstin,
            return_period=return_period,
            unlock_reason=req.unlock_reason,
        )
        await session.commit()
        return PeriodLockOut.model_validate(lock)
    except ReviewAuthorizationError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
