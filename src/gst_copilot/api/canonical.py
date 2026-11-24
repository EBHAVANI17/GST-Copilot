"""FastAPI router for Phase 1B Canonical Financial Ledger & CDN Linking.

Endpoints:
- POST /api/v1/canonical/promote/{record_id}
- GET  /api/v1/canonical/{canonical_id}
- POST /api/v1/canonical/supersede
- POST /api/v1/canonical/cdn/link
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession

from gst_copilot.db.session import get_session
from gst_copilot.service.canonical_service import (
    CanonicalPromotionError,
    CanonicalSupersessionError,
    FourEyesViolationError,
    get_canonical_invoice_details,
    link_credit_debit_note,
    promote_record_to_canonical,
    supersede_canonical_invoice,
)

router = APIRouter(prefix="/api/v1/canonical", tags=["canonical"])


# Pydantic Schemas
class CanonicalLineOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    line_number: int
    hsn_sac: str | None
    description: str | None
    quantity: Decimal | None
    unit_price: Decimal | None
    taxable_value: Decimal
    tax_rate: Decimal
    cgst: Decimal
    sgst: Decimal
    utgst: Decimal
    igst: Decimal
    cess: Decimal


class CanonicalTaxSummaryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tax_rate: Decimal
    taxable_value: Decimal
    cgst: Decimal
    sgst: Decimal
    utgst: Decimal
    igst: Decimal
    cess: Decimal


class CanonicalEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    event_type: str
    performed_by: str
    event_payload: dict[str, Any]
    timestamp: datetime


class CreditDebitNoteLinkOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    note_canonical_id: uuid.UUID
    original_canonical_id: uuid.UUID | None
    original_invoice_number: str
    original_invoice_date: date | None
    original_supplier_gstin: str
    reason_code: str
    match_status: str
    matched_by: str | None
    matched_at: datetime | None


class CanonicalInvoiceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: str
    source_record_id: uuid.UUID
    doc_type: str
    supplier_gstin: str | None
    recipient_gstin: str | None
    invoice_number: str | None
    invoice_date: date | None
    financial_year: str
    foreign_currency_code: str | None
    foreign_currency_amount: Decimal | None
    exchange_rate: Decimal | None
    port_code: str | None
    boe_number: str | None
    boe_date: date | None
    assessable_value: Decimal | None
    basic_customs_duty: Decimal
    social_welfare_surcharge: Decimal
    customs_igst: Decimal
    customs_compensation_cess: Decimal
    total_customs_duty_payable: Decimal | None
    place_of_supply: str
    taxability: str
    liability_mechanism: str
    taxable_value: Decimal
    cgst: Decimal
    sgst: Decimal
    utgst: Decimal
    igst: Decimal
    cess: Decimal
    round_off: Decimal
    invoice_total: Decimal
    version_number: int
    status: str
    superseded_by: uuid.UUID | None
    promoted_by: str
    promoted_at: datetime


class CanonicalPromotionResponse(BaseModel):
    canonical_id: uuid.UUID | None
    promotion_status: str
    conflict_canonical_id: uuid.UUID | None
    message: str


class CanonicalDetailsOut(BaseModel):
    invoice: CanonicalInvoiceOut
    lines: list[CanonicalLineOut]
    tax_summaries: list[CanonicalTaxSummaryOut]
    events: list[CanonicalEventOut]
    cdn_links: list[CreditDebitNoteLinkOut]


class CanonicalSupersedeRequest(BaseModel):
    old_canonical_id: uuid.UUID
    new_canonical_id: uuid.UUID
    change_reason: str


class CreditDebitNoteLinkRequest(BaseModel):
    note_canonical_id: uuid.UUID
    original_invoice_number: str
    original_supplier_gstin: str
    reason_code: str
    original_canonical_id: uuid.UUID | None = None
    original_invoice_date: date | None = None


@router.post("/promote/{record_id}", response_model=CanonicalPromotionResponse)
async def promote_record(
    record_id: uuid.UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    x_tenant_id: Annotated[str | None, Header(alias="x-tenant-id")] = None,
    x_user_id: Annotated[str | None, Header(alias="x-user-id")] = None,
) -> CanonicalPromotionResponse:
    """Promote an APPROVED DocumentRecord to an immutable CanonicalInvoice."""
    tenant_id = x_tenant_id or "default"
    user_id = x_user_id or "system"

    try:
        result = await promote_record_to_canonical(
            session=session,
            tenant_id=tenant_id,
            record_id=record_id,
            promoted_by=user_id,
        )
        await session.commit()
        return CanonicalPromotionResponse(
            canonical_id=result.canonical_id,
            promotion_status=result.promotion_status,
            conflict_canonical_id=result.conflict_canonical_id,
            message=result.message,
        )
    except FourEyesViolationError as e:
        await session.rollback()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e)) from e
    except CanonicalPromotionError as e:
        await session.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e
    except ValueError as e:
        await session.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e)) from e


@router.get("/{canonical_id}", response_model=CanonicalDetailsOut)
async def get_canonical(
    canonical_id: uuid.UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    x_tenant_id: Annotated[str | None, Header(alias="x-tenant-id")] = None,
) -> CanonicalDetailsOut:
    """Retrieve full details of a CanonicalInvoice."""
    tenant_id = x_tenant_id or "default"
    details = await get_canonical_invoice_details(session, tenant_id, canonical_id)
    if not details:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Canonical invoice {canonical_id} not found",
        )
    return CanonicalDetailsOut(
        invoice=details["invoice"],
        lines=details["lines"],
        tax_summaries=details["tax_summaries"],
        events=details["events"],
        cdn_links=details["cdn_links"],
    )


@router.post("/supersede", response_model=CanonicalInvoiceOut)
async def supersede_invoice(
    payload: CanonicalSupersedeRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
    x_tenant_id: Annotated[str | None, Header(alias="x-tenant-id")] = None,
    x_user_id: Annotated[str | None, Header(alias="x-user-id")] = None,
) -> CanonicalInvoiceOut:
    """Supersede an ACTIVE canonical invoice with a successor version."""
    tenant_id = x_tenant_id or "default"
    user_id = x_user_id or "system"

    try:
        old_inv = await supersede_canonical_invoice(
            session=session,
            tenant_id=tenant_id,
            old_canonical_id=payload.old_canonical_id,
            new_canonical_id=payload.new_canonical_id,
            change_reason=payload.change_reason,
            user_id=user_id,
        )
        await session.commit()
        return CanonicalInvoiceOut.model_validate(old_inv)
    except FourEyesViolationError as e:
        await session.rollback()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e)) from e
    except CanonicalSupersessionError as e:
        await session.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e
    except ValueError as e:
        await session.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e)) from e


@router.post("/cdn/link", response_model=CreditDebitNoteLinkOut)
async def link_cdn(
    payload: CreditDebitNoteLinkRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
    x_tenant_id: Annotated[str | None, Header(alias="x-tenant-id")] = None,
    x_user_id: Annotated[str | None, Header(alias="x-user-id")] = None,
) -> CreditDebitNoteLinkOut:
    """Link a Credit or Debit Note to its parent original commercial invoice."""
    tenant_id = x_tenant_id or "default"
    user_id = x_user_id or "system"

    try:
        link = await link_credit_debit_note(
            session=session,
            tenant_id=tenant_id,
            note_canonical_id=payload.note_canonical_id,
            original_invoice_number=payload.original_invoice_number,
            original_supplier_gstin=payload.original_supplier_gstin,
            reason_code=payload.reason_code,
            user_id=user_id,
            original_canonical_id=payload.original_canonical_id,
            original_invoice_date=payload.original_invoice_date,
        )
        await session.commit()
        return CreditDebitNoteLinkOut.model_validate(link)
    except ValueError as e:
        await session.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e
