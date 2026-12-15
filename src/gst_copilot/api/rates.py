"""The firm's HSN/SAC rate list, used by the invoice rate check (M7.1, ADR 0031)."""

import csv
import io
from datetime import date
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from gst_copilot.db.models import RateEntry
from gst_copilot.db.session import get_session
from gst_copilot.workspace.activity import add_activity
from gst_copilot.workspace.deps import CurrentUser, Manager
from gst_copilot.workspace.rates import CODE, lookup_rate, normalize_code

router = APIRouter(prefix="/rates", tags=["rates"])
Session = Annotated[AsyncSession, Depends(get_session)]
CSV_COLUMNS = ["code", "rate", "description", "effective_from", "effective_to", "source"]


class RateIn(BaseModel):
    code: str = Field(description="HSN or SAC, 2 to 8 digits; shorter codes cover longer ones")
    rate: Decimal = Field(ge=0, le=100, max_digits=5, decimal_places=2, description="Total GST %")
    description: str | None = Field(default=None, max_length=300)
    effective_from: date | None = None
    effective_to: date | None = None
    source: str | None = Field(default=None, max_length=300, description="e.g. notification no.")

    @field_validator("code")
    @classmethod
    def _code(cls, v: str) -> str:
        v = normalize_code(v)
        if not CODE.match(v):
            raise ValueError("HSN/SAC must be 2 to 8 digits")
        return v

    @model_validator(mode="after")
    def _dates(self) -> "RateIn":
        if self.effective_from and self.effective_to and self.effective_to < self.effective_from:
            raise ValueError("effective_to is before effective_from")
        return self


class RateOut(RateIn):
    id: int

    @classmethod
    def of(cls, r: RateEntry) -> "RateOut":
        return cls(
            id=r.id,
            code=r.code,
            rate=r.rate,
            description=r.description,
            effective_from=r.effective_from,
            effective_to=r.effective_to,
            source=r.source,
        )


class LookupOut(BaseModel):
    code: str
    rate: Decimal
    source: str | None


class ImportResult(BaseModel):
    created: int
    errors: list[dict[str, str]]


@router.get("", response_model=list[RateOut])
async def list_rates(
    principal: CurrentUser,
    session: Session,
    q: Annotated[str | None, Query(max_length=100)] = None,
) -> list[RateOut]:
    stmt = select(RateEntry).where(RateEntry.org_id == principal.org.id)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(RateEntry.code.like(like) | RateEntry.description.ilike(like))
    rows = await session.execute(
        stmt.order_by(RateEntry.code, RateEntry.effective_from).limit(5000)
    )
    return [RateOut.of(r) for r in rows.scalars()]


@router.get("/lookup", response_model=LookupOut | None)
async def lookup(
    principal: CurrentUser,
    session: Session,
    code: Annotated[str, Query(max_length=12)],
    on: date | None = None,
) -> LookupOut | None:
    found = await lookup_rate(session, principal.org.id, code, on or date.today())
    return LookupOut(code=found.code, rate=found.rate, source=found.source) if found else None


@router.post("", response_model=RateOut, status_code=201)
async def add_rate(body: RateIn, principal: Manager, session: Session) -> RateOut:
    r = RateEntry(org_id=principal.org.id, **body.model_dump())
    session.add(r)
    await session.flush()
    add_activity(
        session,
        org_id=principal.org.id,
        user_id=principal.user.id,
        kind="rate.added",
        summary=f"{principal.user.full_name} set HSN/SAC {r.code} to {r.rate}%",
    )
    await session.commit()
    return RateOut.of(r)


@router.post("/import", response_model=ImportResult)
async def import_rates(
    principal: Manager,
    session: Session,
    file: Annotated[UploadFile, File(description=f"CSV with columns: {', '.join(CSV_COLUMNS)}")],
) -> ImportResult:
    data = await file.read(2 * 1024 * 1024 + 1)
    if len(data) > 2 * 1024 * 1024:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "Larger than 2 MB.")
    try:
        reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig")))
    except UnicodeDecodeError:
        raise HTTPException(422, "Not a UTF-8 CSV file.") from None
    if not reader.fieldnames or not {"code", "rate"} <= set(reader.fieldnames):
        raise HTTPException(422, "The CSV needs at least the columns code and rate.")
    created, errors = 0, []
    for line, row in enumerate(reader, start=2):
        if line > 20001:
            errors.append({"line": str(line), "error": "Stopped: at most 20,000 rows."})
            break
        values = {k: v.strip() for k, v in row.items() if k in CSV_COLUMNS and v and v.strip()}
        try:
            body = RateIn.model_validate(values)
        except ValidationError as exc:
            msg = "; ".join(f"{(e['loc'] or ['row'])[0]}: {e['msg']}" for e in exc.errors())
            errors.append({"line": str(line), "error": msg})
            continue
        session.add(RateEntry(org_id=principal.org.id, **body.model_dump()))
        created += 1
    if created:
        add_activity(
            session,
            org_id=principal.org.id,
            user_id=principal.user.id,
            kind="rate.imported",
            summary=f"{principal.user.full_name} imported {created} HSN/SAC rates",
        )
    await session.commit()
    return ImportResult(created=created, errors=errors)


@router.delete("/{rate_id}", status_code=204)
async def delete_rate(rate_id: int, principal: Manager, session: Session) -> None:
    r = await session.get(RateEntry, rate_id)
    if r is None or r.org_id != principal.org.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such rate in your firm.")
    add_activity(
        session,
        org_id=principal.org.id,
        user_id=principal.user.id,
        kind="rate.deleted",
        summary=f"{principal.user.full_name} removed HSN/SAC {r.code} ({r.rate}%)",
    )
    await session.delete(r)
    await session.commit()
