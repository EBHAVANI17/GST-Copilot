"""FastAPI router for Phase 1A Document Intelligence and Review Lifecycle.

Endpoints:
- POST /api/v1/documents/upload
- GET  /api/v1/documents/{document_id}
- GET  /api/v1/documents/records/{record_id}
- POST /api/v1/documents/records/{record_id}/verify-candidate
- POST /api/v1/documents/records/{record_id}/sign-off
- POST /api/v1/documents/records/{record_id}/approve
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Header, HTTPException, UploadFile, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from gst_copilot.db.document_models import DocumentRecord, PhysicalDocument
from gst_copilot.db.session import get_session
from gst_copilot.service.document_service import (
    get_document_records,
    get_record_candidates,
    ingest_document,
)
from gst_copilot.service.review_service import (
    FourEyesViolationError,
    approve_record,
    sign_off_record,
    verify_candidate,
)

router = APIRouter(prefix="/api/v1/documents", tags=["documents"])


# Pydantic Schemas
class CandidateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    field_name: str
    raw_value: str | None
    normalized_value: str | None
    confidence: Decimal
    page_number: int
    bounding_box: dict[str, Any] | None
    source_coordinate: str | None
    ocr_source: str
    verification_decision: str
    verification_decided_by: str | None


class DocumentRecordOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    record_category: str
    processing_status: str
    financial_year: str
    supplier_gstin: str | None
    recipient_gstin: str | None
    invoice_number: str | None
    invoice_date: str | None
    place_of_supply: str | None
    taxable_value: Decimal | None
    cgst: Decimal | None
    sgst: Decimal | None
    utgst: Decimal | None
    igst: Decimal | None
    cess: Decimal | None
    invoice_total: Decimal | None
    boe_number: str | None
    boe_date: str | None
    port_code: str | None
    assessable_value: Decimal | None
    basic_customs_duty: Decimal | None
    social_welfare_surcharge: Decimal | None
    total_customs_duty_payable: Decimal | None
    overall_confidence: Decimal | None
    signed_off_by: str | None
    signed_off_at: Any | None
    approved_by: str | None
    approved_at: Any | None
    boe_total_provenance_verified: bool | None


class UploadResponse(BaseModel):
    document_id: uuid.UUID
    file_name: str
    file_hash_sha256: str
    mime_type: str
    byte_size: int
    doc_category: str
    record_count: int
    records: list[DocumentRecordOut]


class CandidateVerifyIn(BaseModel):
    candidate_id: uuid.UUID
    decision: str  # ACCEPTED, REJECTED
    override_value: str | None = None
    correction_reason: str | None = None


class ApproveIn(BaseModel):
    idempotency_key: str | None = None
    approval_reason: str = "Standard Approval"


@router.post("/upload", response_model=UploadResponse, status_code=status.HTTP_201_CREATED)
async def upload_document(
    file: Annotated[UploadFile, File(...)],
    x_tenant_id: Annotated[str, Header(alias="X-Tenant-ID")],
    x_user_id: Annotated[str, Header(alias="X-User-ID")],
    session: Annotated[AsyncSession, Depends(get_session)],
    doc_category: str | None = None,
) -> UploadResponse:
    """Upload and ingest a multi-record document into Phase 1A Document Intelligence."""
    file_bytes = await file.read()
    if not file_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is empty.",
        )

    try:
        doc, records = await ingest_document(
            session=session,
            tenant_id=x_tenant_id,
            user_id=x_user_id,
            file_name=file.filename or "upload.bin",
            file_bytes=file_bytes,
            doc_category_override=doc_category,
        )
        await session.commit()
    except ValueError as e:
        await session.rollback()
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e)) from e
    except Exception as e:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Ingestion processing error: {e}",
        ) from e

    rec_outs = [DocumentRecordOut.model_validate(r) for r in records]
    return UploadResponse(
        document_id=doc.id,
        file_name=doc.file_name,
        file_hash_sha256=doc.file_hash_sha256,
        mime_type=doc.mime_type,
        byte_size=doc.byte_size,
        doc_category=doc.doc_category,
        record_count=doc.record_count,
        records=rec_outs,
    )


@router.get("/{document_id}")
async def get_document(
    document_id: uuid.UUID,
    x_tenant_id: Annotated[str, Header(alias="X-Tenant-ID")],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> dict[str, Any]:
    """Retrieve document metadata and associated records for a tenant."""
    doc_stmt = select(PhysicalDocument).where(
        PhysicalDocument.tenant_id == x_tenant_id,
        PhysicalDocument.id == document_id,
    )
    doc = await session.scalar(doc_stmt)
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")

    records = await get_document_records(session, x_tenant_id, document_id)
    return {
        "document_id": doc.id,
        "file_name": doc.file_name,
        "file_hash_sha256": doc.file_hash_sha256,
        "mime_type": doc.mime_type,
        "byte_size": doc.byte_size,
        "record_count": doc.record_count,
        "records": [DocumentRecordOut.model_validate(r) for r in records],
    }


@router.get("/records/{record_id}")
async def get_record_detail(
    record_id: uuid.UUID,
    x_tenant_id: Annotated[str, Header(alias="X-Tenant-ID")],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> dict[str, Any]:
    """Retrieve detailed document record and all extracted candidate fields with bounding boxes."""
    rec_stmt = select(DocumentRecord).where(
        DocumentRecord.tenant_id == x_tenant_id,
        DocumentRecord.id == record_id,
    )
    rec = await session.scalar(rec_stmt)
    if not rec:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Record not found.")

    candidates = await get_record_candidates(session, x_tenant_id, record_id)
    return {
        "record": DocumentRecordOut.model_validate(rec),
        "candidates": [CandidateOut.model_validate(c) for c in candidates],
    }


@router.post("/records/{record_id}/verify-candidate", response_model=CandidateOut)
async def verify_record_candidate(
    record_id: uuid.UUID,
    payload: CandidateVerifyIn,
    x_tenant_id: Annotated[str, Header(alias="X-Tenant-ID")],
    x_user_id: Annotated[str, Header(alias="X-User-ID")],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> CandidateOut:
    """Verify or override a candidate field with human correction audit."""
    try:
        updated = await verify_candidate(
            session=session,
            tenant_id=x_tenant_id,
            user_id=x_user_id,
            candidate_id=payload.candidate_id,
            decision=payload.decision,
            override_value=payload.override_value,
            correction_reason=payload.correction_reason,
        )
        await session.commit()
        return CandidateOut.model_validate(updated)
    except ValueError as e:
        await session.rollback()
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e)) from e


@router.post("/records/{record_id}/sign-off", response_model=DocumentRecordOut)
async def sign_off_document(
    record_id: uuid.UUID,
    x_tenant_id: Annotated[str, Header(alias="X-Tenant-ID")],
    x_user_id: Annotated[str, Header(alias="X-User-ID")],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> DocumentRecordOut:
    """Sign off a verified document record (First eye of Four-Eyes workflow)."""
    try:
        rec = await sign_off_record(
            session=session,
            tenant_id=x_tenant_id,
            user_id=x_user_id,
            record_id=record_id,
        )
        await session.commit()
        return DocumentRecordOut.model_validate(rec)
    except FourEyesViolationError as e:
        await session.rollback()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e)) from e
    except ValueError as e:
        await session.rollback()
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e)) from e


@router.post("/records/{record_id}/approve", response_model=DocumentRecordOut)
async def approve_document(
    record_id: uuid.UUID,
    payload: ApproveIn,
    x_tenant_id: Annotated[str, Header(alias="X-Tenant-ID")],
    x_user_id: Annotated[str, Header(alias="X-User-ID")],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> DocumentRecordOut:
    """Approve a signed-off document record (Second eye of Four-Eyes workflow)."""
    try:
        rec = await approve_record(
            session=session,
            tenant_id=x_tenant_id,
            user_id=x_user_id,
            record_id=record_id,
            idempotency_key=payload.idempotency_key,
            approval_reason=payload.approval_reason,
        )
        await session.commit()
        return DocumentRecordOut.model_validate(rec)
    except FourEyesViolationError as e:
        await session.rollback()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e)) from e
    except ValueError as e:
        await session.rollback()
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e)) from e
