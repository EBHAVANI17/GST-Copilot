"""Return filing: GSTR-1 per client and month, from draft to ARN (ADR 0039).

prepared  A member uploaded the sales register; the GSTR-1 JSON is built and kept.
approved  A manager other than the preparer checked it (maker-checker).
uploaded  The JSON was saved with GSTN through a GSP and GSTN accepted it.
filed     Filed with EVC through the GSP, or on the portal by hand with the ARN recorded.

The sales register is read in memory and not stored, as in /returns/outward.
"""

import re
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from gst_copilot.api.clients import get_client
from gst_copilot.db.models import Client, ComplianceTask, Filing, User
from gst_copilot.db.session import get_session
from gst_copilot.filing.gsp import Gsp, GspError, get_gsp, gsp_info
from gst_copilot.returns.outward import compile_outward
from gst_copilot.returns.portal_json import ASSUMPTIONS, build_gstr1, gstr1_totals
from gst_copilot.returns.sales import parse_sales
from gst_copilot.workspace.access import visible_clients
from gst_copilot.workspace.activity import add_activity
from gst_copilot.workspace.deps import CurrentUser, Manager, Principal

router = APIRouter(prefix="/filings", tags=["filings"])
Session = Annotated[AsyncSession, Depends(get_session)]
MAX_BYTES = 5 * 1024 * 1024
MAX_ROWS = 20_000
PAN_RE = re.compile(r"^[A-Z]{5}\d{4}[A-Z]$")
ARN_RE = re.compile(r"^[A-Z0-9-]{10,40}$")
DISCLAIMER = (
    "GST Copilot prepares the return from your sales register. Check the figures against "
    "your books before approving: filing a return is the taxpayer's declaration."
)

# GSP sessions by filing: (token, GSTIN). In memory, so a restart asks for a new OTP.
_sessions: dict[int, tuple[str, str]] = {}


class FilingOut(BaseModel):
    id: int
    client_id: int
    client_name: str
    gstin: str
    form: str
    period: str
    status: str
    summary: dict[str, Any]
    warnings: list[str]
    assumptions: list[str]
    prepared_by: str | None
    approved_by: str | None
    approved_at: datetime | None
    method: str | None
    practice: bool  # filed in the sandbox: nothing reached GSTN
    gsp_reference: str | None
    gsp_errors: list[str]
    arn: str | None
    filed_on: date | None
    filed_by: str | None
    updated_at: datetime | None
    disclaimer: str = DISCLAIMER


async def _out(session: AsyncSession, f: Filing, client: Client | None = None) -> FilingOut:
    c = client or await session.get(Client, f.client_id)
    assert c is not None
    ids = {i for i in (f.prepared_by, f.approved_by, f.filed_by) if i}
    names: dict[int, str] = {}
    if ids:
        rows = await session.execute(select(User.id, User.full_name).where(User.id.in_(ids)))
        names = {i: n for i, n in rows.all()}
    return FilingOut(
        id=f.id,
        client_id=c.id,
        client_name=c.name,
        gstin=c.gstin,
        form=f.form,
        period=f.period,
        status=f.status,
        summary=f.summary or {},
        warnings=f.warnings or [],
        assumptions=ASSUMPTIONS,
        prepared_by=names.get(f.prepared_by or 0),
        approved_by=names.get(f.approved_by or 0),
        approved_at=f.approved_at,
        method=f.method,
        practice=f.method == "sandbox" and f.status == "filed",
        gsp_reference=f.gsp_reference,
        gsp_errors=f.gsp_errors or [],
        arn=f.arn,
        filed_on=f.filed_on,
        filed_by=names.get(f.filed_by or 0),
        updated_at=f.updated_at,
    )


async def _filing(session: AsyncSession, principal: Principal, filing_id: int) -> Filing:
    f = await session.get(Filing, filing_id)
    if f is None or f.org_id != principal.org.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such filing.")
    await get_client(session, principal, f.client_id)  # 404 if hidden from the caller
    return f


def _require(f: Filing, *states: str) -> None:
    if f.status not in states:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"This filing is {f.status}; this step needs it to be {' or '.join(states)}.",
        )


def _label(f: Filing, c: Client) -> str:
    return f"GSTR-1 {f.period} for {c.name}"


@router.get("/gsp")
async def gsp_status(principal: CurrentUser) -> dict[str, Any]:
    """How returns get to GSTN in this deployment: by hand, sandbox, or a live GSP."""
    return gsp_info()


@router.post("", response_model=FilingOut, status_code=status.HTTP_201_CREATED)
async def prepare(
    principal: CurrentUser,
    session: Session,
    sales_register: Annotated[UploadFile, File(description="The month's sales register CSV")],
    client_id: Annotated[int, Form()],
    period: Annotated[str, Form(pattern=r"^\d{4}-(0[1-9]|1[0-2])$", description="YYYY-MM")],
    b2cl_limit: Annotated[Decimal | None, Form(ge=0)] = None,
) -> FilingOut:
    """Build the GSTR-1 for a client and month. Replaces an earlier draft not yet filed."""
    c = await get_client(session, principal, client_id)
    name = sales_register.filename or "sales register"
    data = await sales_register.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, f"{name}: larger than 5 MB.")
    try:
        lines = parse_sales(data.decode("utf-8-sig"), name)
    except UnicodeDecodeError:
        raise HTTPException(422, f"{name}: not a UTF-8 CSV file.") from None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    if not lines:
        raise HTTPException(422, f"{name}: no rows.")
    if len(lines) > MAX_ROWS:
        raise HTTPException(413, f"{name}: over {MAX_ROWS} rows.")

    draft = compile_outward(lines, c.state_code, b2cl_limit)
    try:
        payload, warnings = build_gstr1(draft, c.gstin, period)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    outside = sorted({ln.doc_date.strftime("%Y-%m") for ln in lines} - {period})
    if outside:
        warnings.append(f"Rows dated in {', '.join(outside)}, outside {period}; check them.")
    summary = {**gstr1_totals(payload), "rows": len(lines), "draft_counts": draft.counts}

    existing = (
        await session.execute(
            select(Filing).where(
                Filing.client_id == c.id, Filing.form == "GSTR1", Filing.period == period
            )
        )
    ).scalar_one_or_none()
    if existing is not None and existing.status == "filed" and existing.method != "sandbox":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"GSTR-1 for {period} is already filed (ARN {existing.arn}). Corrections go in "
            "the next period's amendment tables.",
        )
    f = existing or Filing(org_id=principal.org.id, client_id=c.id, form="GSTR1", period=period)
    f.payload, f.summary, f.warnings = payload, summary, warnings + draft.warnings
    f.status, f.prepared_by = "prepared", principal.user.id
    f.approved_by = f.approved_at = f.method = f.gsp_reference = f.arn = None
    f.filed_on = f.filed_by = None
    f.gsp_errors = []
    if existing is None:
        session.add(f)
    if f.id:
        _sessions.pop(f.id, None)
    await session.flush()
    add_activity(
        session,
        org_id=principal.org.id,
        user_id=principal.user.id,
        client_id=c.id,
        kind="filing.prepared",
        summary=f"Prepared {_label(f, c)} from {len(lines)} sales rows",
        details={"filing_id": f.id, "total_tax": summary["total_tax"]},
    )
    await session.commit()
    await session.refresh(f)
    return await _out(session, f, c)


@router.get("", response_model=list[FilingOut])
async def list_filings(
    principal: CurrentUser,
    session: Session,
    client_id: int | None = None,
    status_: Annotated[str | None, Query(alias="status")] = None,
) -> list[FilingOut]:
    stmt = (
        select(Filing, Client)
        .join(Client, Client.id == Filing.client_id)
        .where(Filing.org_id == principal.org.id)
        .order_by(Filing.period.desc(), Client.name)
    )
    vis = visible_clients(principal)
    if vis is not None:
        stmt = stmt.where(vis)
    if client_id is not None:
        stmt = stmt.where(Filing.client_id == client_id)
    if status_:
        stmt = stmt.where(Filing.status == status_)
    rows = (await session.execute(stmt.limit(500))).all()
    return [await _out(session, f, c) for f, c in rows]


@router.get("/{filing_id}", response_model=FilingOut)
async def get_filing(filing_id: int, principal: CurrentUser, session: Session) -> FilingOut:
    return await _out(session, await _filing(session, principal, filing_id))


@router.get("/{filing_id}/json", response_model=None)
async def download_json(filing_id: int, principal: CurrentUser, session: Session) -> Response:
    """The GSTR-1 JSON, for the portal's 'Prepare offline' upload."""
    import json

    f = await _filing(session, principal, filing_id)
    p = f.payload
    return Response(
        json.dumps(p, separators=(",", ":")),
        media_type="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="GSTR1_{p["gstin"]}_{p["fp"]}.json"'
        },
    )


@router.post("/{filing_id}/approve", response_model=FilingOut)
async def approve(filing_id: int, principal: Manager, session: Session) -> FilingOut:
    """A manager signs off. It must be someone other than the preparer, unless the firm
    has only one active member."""
    f = await _filing(session, principal, filing_id)
    _require(f, "prepared")
    if f.prepared_by == principal.user.id:
        members = await session.scalar(
            select(func.count())
            .select_from(User)
            .where(User.org_id == principal.org.id, User.is_active.is_(True))
        )
        if (members or 0) > 1:
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                "You prepared this return: another manager must approve it.",
            )
    f.status, f.approved_by, f.approved_at = "approved", principal.user.id, datetime.now(UTC)
    c = await get_client(session, principal, f.client_id)
    add_activity(
        session,
        org_id=principal.org.id,
        user_id=principal.user.id,
        client_id=c.id,
        kind="filing.approved",
        summary=f"Approved {_label(f, c)}",
        details={"filing_id": f.id},
    )
    await session.commit()
    await session.refresh(f)
    return await _out(session, f, c)


@router.post("/{filing_id}/reopen", response_model=FilingOut)
async def reopen(filing_id: int, principal: Manager, session: Session) -> FilingOut:
    """Back to prepared, to correct and approve again. Not once filed with GSTN."""
    f = await _filing(session, principal, filing_id)
    _require(f, "approved", "uploaded", *(("filed",) if f.method == "sandbox" else ()))
    f.status = "prepared"
    f.approved_by = f.approved_at = f.gsp_reference = f.method = f.arn = None
    f.filed_on = f.filed_by = None
    f.gsp_errors = []
    _sessions.pop(f.id, None)
    c = await get_client(session, principal, f.client_id)
    add_activity(
        session,
        org_id=principal.org.id,
        user_id=principal.user.id,
        client_id=c.id,
        kind="filing.reopened",
        summary=f"Reopened {_label(f, c)}",
        details={"filing_id": f.id},
    )
    await session.commit()
    await session.refresh(f)
    return await _out(session, f, c)


@router.delete("/{filing_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_filing(filing_id: int, principal: Manager, session: Session) -> None:
    f = await _filing(session, principal, filing_id)
    if f.status == "filed" and f.method != "sandbox":
        raise HTTPException(status.HTTP_409_CONFLICT, "A filed return stays on record.")
    c = await get_client(session, principal, f.client_id)
    add_activity(
        session,
        org_id=principal.org.id,
        user_id=principal.user.id,
        client_id=c.id,
        kind="filing.deleted",
        summary=f"Deleted the draft {_label(f, c)}",
    )
    _sessions.pop(f.id, None)
    await session.delete(f)
    await session.commit()


async def _close_task(session: AsyncSession, f: Filing) -> None:
    """Mark the client's GSTR-1 task for the period done, if there is one."""
    task = (
        await session.execute(
            select(ComplianceTask).where(
                ComplianceTask.client_id == f.client_id,
                ComplianceTask.kind == "gstr1",
                ComplianceTask.period == f.period,
            )
        )
    ).scalar_one_or_none()
    if task is not None and task.status != "done":
        task.status, task.completed_at = "done", datetime.now(UTC)


class RecordIn(BaseModel):
    arn: str = Field(min_length=10, max_length=40)
    filed_on: date


@router.post("/{filing_id}/record", response_model=FilingOut)
async def record_filed(
    filing_id: int, body: RecordIn, principal: Manager, session: Session
) -> FilingOut:
    """Record a return filed on the GST portal by hand, with its ARN."""
    f = await _filing(session, principal, filing_id)
    _require(f, "approved", "uploaded")
    arn = body.arn.strip().upper()
    if not ARN_RE.match(arn):
        raise HTTPException(422, "ARN: letters, digits and dashes only.")
    if body.filed_on > date.today():
        raise HTTPException(422, "Filing date is in the future.")
    f.status, f.method, f.arn, f.filed_on, f.filed_by = (
        "filed",
        "portal",
        arn,
        body.filed_on,
        principal.user.id,
    )
    await _close_task(session, f)
    c = await get_client(session, principal, f.client_id)
    add_activity(
        session,
        org_id=principal.org.id,
        user_id=principal.user.id,
        client_id=c.id,
        kind="filing.filed",
        summary=f"Filed {_label(f, c)} on the portal, ARN {arn}",
        details={"filing_id": f.id, "arn": arn},
    )
    await session.commit()
    await session.refresh(f)
    return await _out(session, f, c)


# ---------- Filing through a GSP ----------


def _gsp() -> Gsp:
    try:
        gsp = get_gsp()
    except GspError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from None
    if gsp is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Filing through a GSP is off. Download the JSON, upload it on the GST portal, "
            "then record the ARN here.",
        )
    return gsp


class OtpIn(BaseModel):
    username: str = Field(min_length=1, max_length=60, description="Client's GST portal user")


class UploadIn(BaseModel):
    username: str = Field(min_length=1, max_length=60)
    otp: str = Field(min_length=4, max_length=10)


class PanIn(BaseModel):
    pan: str = Field(min_length=10, max_length=10, description="Authorised signatory's PAN")


class FileIn(PanIn):
    otp: str = Field(min_length=4, max_length=10, description="EVC OTP")


def _pan(pan: str) -> str:
    pan = pan.strip().upper()
    if not PAN_RE.match(pan):
        raise HTTPException(422, "PAN must look like ABCDE1234F.")
    return pan


@router.post("/{filing_id}/gsp/otp", status_code=status.HTTP_204_NO_CONTENT)
async def gsp_otp(filing_id: int, body: OtpIn, principal: Manager, session: Session) -> None:
    """Ask GSTN to send an OTP to the client's registered mobile and email."""
    f = await _filing(session, principal, filing_id)
    _require(f, "approved", "uploaded")
    c = await get_client(session, principal, f.client_id)
    try:
        await _gsp().request_otp(c.gstin, body.username)
    except GspError as exc:
        raise HTTPException(422, str(exc)) from None


@router.post("/{filing_id}/gsp/upload", response_model=FilingOut)
async def gsp_upload(
    filing_id: int, body: UploadIn, principal: Manager, session: Session
) -> FilingOut:
    """Open the GST session with the OTP and save the return; GSTN checks every row."""
    f = await _filing(session, principal, filing_id)
    _require(f, "approved", "uploaded")
    c = await get_client(session, principal, f.client_id)
    gsp = _gsp()
    fp = f.payload["fp"]
    try:
        token = await gsp.open_session(c.gstin, body.username, body.otp)
        _sessions[f.id] = (token, c.gstin)
        ref = await gsp.save_return(token, c.gstin, f.form, fp, f.payload)
        result = await gsp.save_status(token, c.gstin, ref)
    except GspError as exc:
        raise HTTPException(422, str(exc)) from None
    f.gsp_reference, f.gsp_errors, f.method = ref, result.errors, gsp.name
    if result.state == "processed":
        f.status = "uploaded"
    add_activity(
        session,
        org_id=principal.org.id,
        user_id=principal.user.id,
        client_id=c.id,
        kind="filing.uploaded",
        summary=(
            f"Uploaded {_label(f, c)} through {gsp.name}"
            if result.state == "processed"
            else f"Upload of {_label(f, c)} returned {len(result.errors)} error(s)"
        ),
        details={"filing_id": f.id, "reference": ref, "errors": len(result.errors)},
    )
    await session.commit()
    await session.refresh(f)
    return await _out(session, f, c)


def _token(f: Filing, gstin: str) -> str:
    held = _sessions.get(f.id)
    if held is None or held[1] != gstin:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "The GST session has ended. Upload again with a new OTP."
        )
    return held[0]


@router.post("/{filing_id}/gsp/evc", status_code=status.HTTP_204_NO_CONTENT)
async def gsp_evc(filing_id: int, body: PanIn, principal: Manager, session: Session) -> None:
    """Send the EVC OTP to the authorised signatory."""
    f = await _filing(session, principal, filing_id)
    _require(f, "uploaded")
    c = await get_client(session, principal, f.client_id)
    try:
        await _gsp().request_evc_otp(_token(f, c.gstin), c.gstin, _pan(body.pan))
    except GspError as exc:
        raise HTTPException(422, str(exc)) from None


@router.post("/{filing_id}/gsp/file", response_model=FilingOut)
async def gsp_file(filing_id: int, body: FileIn, principal: Manager, session: Session) -> FilingOut:
    """File the uploaded return with EVC. GSTN answers with the ARN."""
    f = await _filing(session, principal, filing_id)
    _require(f, "uploaded")
    c = await get_client(session, principal, f.client_id)
    gsp = _gsp()
    try:
        arn = await gsp.file_return(
            _token(f, c.gstin), c.gstin, f.form, f.payload["fp"], _pan(body.pan), body.otp
        )
    except GspError as exc:
        raise HTTPException(422, str(exc)) from None
    f.status, f.method, f.arn, f.filed_on, f.filed_by = (
        "filed",
        gsp.name,
        arn,
        date.today(),
        principal.user.id,
    )
    if gsp.live:
        await _close_task(session, f)
    _sessions.pop(f.id, None)
    add_activity(
        session,
        org_id=principal.org.id,
        user_id=principal.user.id,
        client_id=c.id,
        kind="filing.filed",
        summary=(
            f"Filed {_label(f, c)} through {gsp.name}, ARN {arn}"
            if gsp.live
            else f"Practice filing of {_label(f, c)} in the sandbox (not sent to GSTN)"
        ),
        details={"filing_id": f.id, "arn": arn, "live": gsp.live},
    )
    await session.commit()
    await session.refresh(f)
    return await _out(session, f, c)
