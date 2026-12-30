"""Return filing: GSTR-1 and GSTR-3B per client and month, from draft to ARN (ADR 0039, 0040).

prepared  A member uploaded the registers; the return JSON is built and kept.
approved  A manager other than the preparer checked it (maker-checker).
uploaded  The JSON was saved with GSTN through a GSP and GSTN accepted it.
filed     Filed with EVC through the GSP, or on the portal by hand with the ARN recorded.

The registers are read in memory and not stored, as in /returns/outward.
"""

import re
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from gst_copilot.api.clients import get_client
from gst_copilot.config import get_settings
from gst_copilot.countries import get_pack, uae_vat_item
from gst_copilot.countries.ae import vat201
from gst_copilot.db.models import Activity, Client, ComplianceTask, Filing, FilingNote, User
from gst_copilot.db.session import get_session
from gst_copilot.filing import workpaper
from gst_copilot.filing.gsp import Gsp, GspError, get_gsp, gsp_info
from gst_copilot.recon.csvio import parse_invoices
from gst_copilot.recon.gstr3b import TaxBreakdown, compile_table4
from gst_copilot.recon.matcher import reconcile
from gst_copilot.recon.models import Invoice, Source
from gst_copilot.returns import gstr3b as g3b
from gst_copilot.returns.outward import compile_outward
from gst_copilot.returns.portal_json import ASSUMPTIONS, build_gstr1, gstr1_totals
from gst_copilot.returns.sales import SalesLine, parse_sales
from gst_copilot.tds import statement as tds_statement
from gst_copilot.workspace.access import visible_clients
from gst_copilot.workspace.activity import add_activity
from gst_copilot.workspace.deps import CurrentUser, Manager, Principal
from gst_copilot.workspace.duedates import monthly_items
from gst_copilot.workspace.notify import notify, reviewers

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
    currency: str = "INR"
    open_notes: int = 0
    disclaimer: str = DISCLAIMER


async def _out(session: AsyncSession, f: Filing, client: Client | None = None) -> FilingOut:
    c = client or await session.get(Client, f.client_id)
    assert c is not None
    open_notes = await session.scalar(
        select(func.count())
        .select_from(FilingNote)
        .where(FilingNote.filing_id == f.id, FilingNote.status == "open")
    )
    ids = {i for i in (f.prepared_by, f.approved_by, f.filed_by) if i}
    names: dict[int, str] = {}
    if ids:
        rows = await session.execute(select(User.id, User.full_name).where(User.id.in_(ids)))
        names = {i: n for i, n in rows.all()}
    return FilingOut(
        id=f.id,
        client_id=c.id,
        client_name=c.name,
        gstin=(c.tan or c.gstin) if f.form in tds_statement.SCHEDULES else c.gstin,
        form=f.form,
        period=f.period,
        status=f.status,
        summary=f.summary or {},
        warnings=f.warnings or [],
        assumptions=FORM_ASSUMPTIONS.get(f.form, ASSUMPTIONS),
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
        currency=get_pack(c.country or "IN").currency,
        open_notes=open_notes or 0,
        disclaimer=FORM_DISCLAIMERS.get(f.form, DISCLAIMER),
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


FORM_NAMES = {
    "GSTR1": "GSTR-1",
    "GSTR3B": "GSTR-3B",
    "VAT201": "VAT 201",
    "TDS140": "TDS Form 140",
    "TDS144": "TDS Form 144",
    "TCS143": "TCS Form 143",
}
TASK_KINDS = {"GSTR1": "gstr1", "GSTR3B": "gstr3b", "VAT201": "vat201", "TDS140": "tds",
              "TDS144": "tds144", "TCS143": "tcs"}  # fmt: skip
FORM_ASSUMPTIONS = {
    "GSTR3B": g3b.ASSUMPTIONS,
    "VAT201": vat201.ASSUMPTIONS,
    "TDS140": tds_statement.ASSUMPTIONS,
    "TDS144": list(tds_statement.FORM144.assumptions),
    "TCS143": list(tds_statement.FORM143.assumptions),
}
FORM_DISCLAIMERS = {
    "VAT201": vat201.DISCLAIMER,
    **{f: tds_statement.DISCLAIMER for f in tds_statement.SCHEDULES},
}


def _needs(c: Client, form: str) -> None:
    """A return belongs to one country: no GSTR-1 for a UAE client, no VAT 201 in India."""
    pack = get_pack(c.country or "IN")
    if form not in pack.returns:
        raise HTTPException(
            422,
            f"{c.name} is registered in {pack.name}: {FORM_NAMES[form]} is not one of its "
            f"returns ({', '.join(FORM_NAMES[x] for x in pack.returns)}).",
        )


def _label(f: Filing, c: Client) -> str:
    return f"{FORM_NAMES.get(f.form, f.form)} {f.period} for {c.name}"


def _fp(f: Filing) -> str:
    """The return period as GSTN writes it, MMYYYY: 'fp' in GSTR-1, 'ret_period' in 3B."""
    p = f.payload or {}
    return str(p.get("fp") or p.get("ret_period") or p.get("tax_period"))


async def _read_sales(upload: UploadFile) -> list[SalesLine]:
    name = upload.filename or "sales register"
    data = await upload.read(MAX_BYTES + 1)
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
    return lines


async def _read_invoices(upload: UploadFile, source: Source) -> list[Invoice]:
    name = upload.filename or source
    data = await upload.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, f"{name}: larger than 5 MB.")
    try:
        rows = parse_invoices(data.decode("utf-8-sig"), source, name)
    except UnicodeDecodeError:
        raise HTTPException(422, f"{name}: not a UTF-8 CSV file.") from None
    except (ValueError, KeyError) as exc:
        raise HTTPException(422, str(exc)) from None
    if len(rows) > MAX_ROWS:
        raise HTTPException(413, f"{name}: over {MAX_ROWS} rows.")
    return rows


async def _existing(session: AsyncSession, c: Client, form: str, period: str) -> Filing | None:
    f = (
        await session.execute(
            select(Filing).where(
                Filing.client_id == c.id, Filing.form == form, Filing.period == period
            )
        )
    ).scalar_one_or_none()
    if f is not None and f.status == "filed" and f.method != "sandbox":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"{FORM_NAMES[form]} for {period} is already filed (ARN {f.arn}). Corrections go in "
            "the next period's return.",
        )
    return f


async def _save_draft(
    session: AsyncSession,
    principal: Principal,
    c: Client,
    existing: Filing | None,
    *,
    form: str,
    period: str,
    payload: dict[str, Any],
    summary: dict[str, Any],
    warnings: list[str],
    note: str,
) -> FilingOut:
    f = existing or Filing(org_id=principal.org.id, client_id=c.id, form=form, period=period)
    f.payload, f.summary, f.warnings = payload, summary, warnings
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
        summary=f"Prepared {_label(f, c)} {note}",
        details={"filing_id": f.id, "total_tax": summary.get("total_tax")},
    )
    await notify(
        session,
        org_id=principal.org.id,
        to=await reviewers(session, principal.org.id),
        actor_id=principal.user.id,
        kind="filing.review",
        title=f"{principal.user.full_name} prepared {_label(f, c)}: ready for review",
        body=c.name,
        link=f"filing:{f.id}",
    )
    await session.commit()
    await session.refresh(f)
    return await _out(session, f, c)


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
    _needs(c, "GSTR1")
    lines = await _read_sales(sales_register)
    draft = compile_outward(lines, c.state_code, b2cl_limit)
    try:
        payload, warnings = build_gstr1(draft, c.gstin, period)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    outside = sorted({ln.doc_date.strftime("%Y-%m") for ln in lines} - {period})
    if outside:
        warnings.append(f"Rows dated in {', '.join(outside)}, outside {period}; check them.")
    summary = {**gstr1_totals(payload), "rows": len(lines), "draft_counts": draft.counts}
    existing = await _existing(session, c, "GSTR1", period)
    return await _save_draft(
        session,
        principal,
        c,
        existing,
        form="GSTR1",
        period=period,
        payload=payload,
        summary=summary,
        warnings=warnings + draft.warnings,
        note=f"from {len(lines)} sales rows",
    )


Money = Annotated[Decimal, Form(ge=0, le=Decimal("1e13"))]
TURNOVER_BANDS = ("upto_1_5cr", "1_5cr_to_5cr", "above_5cr")


def _tb(t: TaxBreakdown) -> g3b.Tax:
    return g3b.Tax(t.igst, t.cgst, t.sgst, t.cess)


@router.post("/gstr3b", response_model=FilingOut, status_code=status.HTTP_201_CREATED)
async def prepare_gstr3b(  # noqa: PLR0913
    principal: CurrentUser,
    session: Session,
    sales_register: Annotated[UploadFile, File(description="The month's sales register CSV")],
    client_id: Annotated[int, Form()],
    period: Annotated[str, Form(pattern=r"^\d{4}-(0[1-9]|1[0-2])$", description="YYYY-MM")],
    purchase_register: Annotated[UploadFile | None, File()] = None,
    gstr2b: Annotated[UploadFile | None, File()] = None,
    itc_igst: Money = Decimal(0),
    itc_cgst: Money = Decimal(0),
    itc_sgst: Money = Decimal(0),
    itc_cess: Money = Decimal(0),
    rcm_igst: Money = Decimal(0),
    rcm_cgst: Money = Decimal(0),
    rcm_sgst: Money = Decimal(0),
    rcm_cess: Money = Decimal(0),
    opening_igst: Money = Decimal(0),
    opening_cgst: Money = Decimal(0),
    opening_sgst: Money = Decimal(0),
    opening_cess: Money = Decimal(0),
    turnover_band: Annotated[str, Form()] = "upto_1_5cr",
    file_on: Annotated[date | None, Form(description="Planned filing and payment date")] = None,
) -> FilingOut:
    """Build the GSTR-3B: liability from the sales register, ITC from the purchase register
    reconciled with GSTR-2B (or typed in), set-off, cash to pay, interest and late fee."""
    c = await get_client(session, principal, client_id)
    _needs(c, "GSTR3B")
    if turnover_band not in TURNOVER_BANDS:
        raise HTTPException(422, f"turnover_band must be one of {', '.join(TURNOVER_BANDS)}.")
    year, month = int(period[:4]), int(period[5:])
    due_item = next(
        (
            i
            for i in monthly_items(year, month, c.filing_frequency, c.state_code)
            if i.kind == "gstr3b"
        ),
        None,
    )
    if due_item is None:
        raise HTTPException(
            422,
            f"{c.name} files quarterly (QRMP): prepare the GSTR-3B for the last month of the "
            "quarter (Jun, Sep, Dec or Mar), covering the whole quarter.",
        )
    filed_on = file_on or date.today()

    lines = await _read_sales(sales_register)
    draft = compile_outward(lines, c.state_code, None)
    warnings: list[str] = list(draft.warnings)
    outside = sorted({ln.doc_date.strftime("%Y-%m") for ln in lines} - {period})
    if outside and c.filing_frequency != "quarterly":
        warnings.append(f"Sales rows dated in {', '.join(outside)}, outside {period}; check them.")

    manual_itc = g3b.Tax(itc_igst, itc_cgst, itc_sgst, itc_cess)
    table4: dict[str, g3b.Tax] = {}
    itc_source = "none"
    if (purchase_register is None) != (gstr2b is None):
        raise HTTPException(422, "Upload both the purchase register and GSTR-2B, or neither.")
    if purchase_register is not None and gstr2b is not None:
        if manual_itc.total:
            raise HTTPException(422, "Give ITC either from the registers or typed in, not both.")
        books = await _read_invoices(purchase_register, "books")
        twob = await _read_invoices(gstr2b, "gstr2b")
        tol = Decimal(str(get_settings().recon_tolerance_rupees))
        t4 = compile_table4(books, twob, reconcile(books, twob, tol))
        table4 = {
            "4(A)(5)": _tb(t4.a5_all_other_itc.tax),
            "4(B)(1)": _tb(t4.b1_permanent_reversals.tax),
            "4(B)(2)": _tb(t4.b2_temporary_reversals.tax),
            "4(D)(1)": _tb(t4.d1_reclaimed.tax),
            "4(D)(2)": _tb(t4.d2_ineligible.tax),
        }
        itc_source = "reconciled"
        if t4.b2_temporary_reversals.invoice_count:
            warnings.append(
                f"{t4.b2_temporary_reversals.invoice_count} invoice(s) in your books are not in "
                "GSTR-2B: their ITC is held back in 4(B)(2) until the supplier files."
            )
    elif manual_itc.total:
        table4 = {"4(A)(5)": manual_itc}
        itc_source = "manual"
        warnings.append(
            "ITC was typed in, not checked against GSTR-2B. If it is more than GSTR-2B allows, "
            "GSTN flags the gap (DRC-01C): reconcile before you file."
        )

    try:
        r = g3b.compute(
            period=period,
            due=due_item.due_date,
            filed_on=filed_on,
            table_3_1=draft.table_3_1,
            table4=table4,
            rcm=g3b.Tax(rcm_igst, rcm_cgst, rcm_sgst, rcm_cess),
            opening_credit=g3b.Tax(opening_igst, opening_cgst, opening_sgst, opening_cess),
            turnover_band=turnover_band,
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    warnings += r.warnings

    # Cross-check with this period's GSTR-1 (DRC-01B compares the two).
    g1 = (
        await session.execute(
            select(Filing).where(
                Filing.client_id == c.id, Filing.form == "GSTR1", Filing.period == period
            )
        )
    ).scalar_one_or_none()
    gstr1_check: dict[str, Any] = {"status": g1.status if g1 else None}
    if g1 is None:
        warnings.append(
            f"No GSTR-1 for {period} here yet. File GSTR-1 first: the portal fills 3B Table 3 "
            "from it, and gaps between the two are flagged (DRC-01B)."
        )
    else:
        g1_tax = Decimal((g1.summary or {}).get("total_tax", "0"))
        b3_tax = r.outward.total
        gstr1_check.update(gstr1_tax=f"{g1_tax:.2f}", gstr3b_tax=f"{b3_tax:.2f}")
        if abs(g1_tax - b3_tax) > 1:
            warnings.append(
                f"Outward tax differs from GSTR-1: GSTR-1 Rs {g1_tax:,.2f}, this 3B "
                f"Rs {b3_tax:,.2f}. If 3B is lower, GSTN may ask for the reason (DRC-01B)."
            )
        if g1.status != "filed":
            warnings.append(f"GSTR-1 for {period} is {g1.status}, not filed yet: file it first.")

    payload = g3b.build_json(r, c.gstin, draft.table_3_1, draft.table_3_2)
    summary = {
        **r.summary(),
        "itc_source": itc_source,
        "turnover_band": turnover_band,
        "task_period": due_item.period,
        "gstr1_check": gstr1_check,
        "rows": len(lines),
    }
    existing = await _existing(session, c, "GSTR3B", period)
    return await _save_draft(
        session,
        principal,
        c,
        existing,
        form="GSTR3B",
        period=period,
        payload=payload,
        summary=summary,
        warnings=warnings,
        note=f"from {len(lines)} sales rows, cash payable Rs {summary['total_payable']}",
    )


async def _read_text(upload: UploadFile) -> tuple[str, str]:
    name = upload.filename or "register"
    data = await upload.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, f"{name}: larger than 5 MB.")
    try:
        return data.decode("utf-8-sig"), name
    except UnicodeDecodeError:
        raise HTTPException(422, f"{name}: not a UTF-8 CSV file.") from None


@router.post("/vat201", response_model=FilingOut, status_code=status.HTTP_201_CREATED)
async def prepare_vat201(
    principal: CurrentUser,
    session: Session,
    sales_register: Annotated[UploadFile, File(description="Sales for the tax period, CSV")],
    client_id: Annotated[int, Form()],
    period: Annotated[
        str, Form(pattern=r"^\d{4}-(0[1-9]|1[0-2])$", description="Last month, YYYY-MM")
    ],
    purchase_register: Annotated[UploadFile | None, File()] = None,
    file_on: Annotated[date | None, Form(description="Planned filing and payment date")] = None,
    repeat_late: Annotated[bool, Form(description="Filed late before, in 24 months")] = False,
) -> FilingOut:
    """UAE VAT return (VAT 201): output tax by emirate, input tax, net VAT and penalties."""
    c = await get_client(session, principal, client_id)
    _needs(c, "VAT201")
    item = uae_vat_item(int(period[:4]), int(period[5:]), c.filing_frequency)
    if item is None:
        raise HTTPException(
            422,
            f"{c.name} files quarterly: give the last month of the tax period "
            "(Mar, Jun, Sep or Dec).",
        )
    try:
        text, name = await _read_text(sales_register)
        sales = vat201.parse_sales(text, name)
        purchases: list[vat201.Line] = []
        if purchase_register is not None:
            text, name = await _read_text(purchase_register)
            purchases = vat201.parse_purchases(text, name)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    if not sales and not purchases:
        raise HTTPException(422, "The registers have no rows.")
    if len(sales) + len(purchases) > MAX_ROWS:
        raise HTTPException(413, f"Over {MAX_ROWS} rows.")
    r = vat201.compute(
        period=period,
        due=item.due_date,
        filed_on=file_on or date.today(),
        sales=sales,
        purchases=purchases,
        repeat_late=repeat_late,
    )
    warnings = list(r.warnings)
    if purchase_register is None:
        warnings.append("No purchase register: no input tax is recovered (boxes 9 to 11 are 0).")
    summary = {
        **r.summary(),
        "task_period": item.period,
        "rows": len(sales) + len(purchases),
        "sales_rows": len(sales),
        "purchase_rows": len(purchases),
    }
    existing = await _existing(session, c, "VAT201", period)
    return await _save_draft(
        session,
        principal,
        c,
        existing,
        form="VAT201",
        period=period,
        payload=vat201.build_json(r, c.gstin),
        summary=summary,
        warnings=warnings,
        note=f"from {len(sales)} sales and {len(purchases)} purchase rows, "
        f"VAT payable AED {summary['box14_payable']}",
    )


async def _prepare_tds(
    principal: CurrentUser,
    session: AsyncSession,
    form: str,
    upload: UploadFile,
    client_id: int,
    period: str,
    file_on: date | None,
) -> FilingOut:
    sched = tds_statement.SCHEDULES[form]
    c = await get_client(session, principal, client_id)
    _needs(c, form)
    if not c.tan:
        raise HTTPException(422, f"Add {c.name}'s TAN first (Clients, edit the client).")
    if period < sched.first_period:
        raise HTTPException(
            422,
            f"Form {form[3:]} starts with the April-June 2026 quarter; earlier quarters use "
            f"Form {sched.replaces}.",
        )
    text, name = await _read_text(upload)
    try:
        rows = tds_statement.parse_register(text, name, sched)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    if not rows:
        raise HTTPException(422, f"{name}: no rows.")
    if len(rows) > MAX_ROWS:
        raise HTTPException(413, f"{name}: over {MAX_ROWS} rows.")
    overrides = (principal.org.tds_rates or {}).get(form)
    st = tds_statement.compute(period, rows, file_on or date.today(), sched, overrides)
    summary = {**st.summary(), "task_period": period, "currency": "INR"}
    existing = await _existing(session, c, form, period)
    return await _save_draft(
        session,
        principal,
        c,
        existing,
        form=form,
        period=period,
        payload=tds_statement.build_json(st, c.tan, c.name, rows),
        summary=summary,
        warnings=st.warnings,
        note=f"from {len(rows)} rows, {sched.tax} Rs {summary['total_tds']}, "
        f"{len(st.exceptions)} exception(s)",
    )


QuarterField = Annotated[
    str, Form(pattern=r"^\d{4}-(03|06|09|12)$", description="Quarter's last month, YYYY-MM")
]
FileOn = Annotated[date | None, Form(description="Planned filing date")]


@router.post("/tds140", response_model=FilingOut, status_code=status.HTTP_201_CREATED)
async def prepare_tds140(
    principal: CurrentUser,
    session: Session,
    deductee_register: Annotated[UploadFile, File(description="Payments and TDS, CSV")],
    client_id: Annotated[int, Form()],
    period: QuarterField,
    file_on: FileOn = None,
) -> FilingOut:
    """Quarterly TDS statement on non-salary payments to residents (Form 140, formerly
    26Q): checks every payment's threshold, rate and PAN, interest on short deduction and
    late deposit, and the late statement fee."""
    return await _prepare_tds(
        principal, session, "TDS140", deductee_register, client_id, period, file_on
    )


@router.post("/tds144", response_model=FilingOut, status_code=status.HTTP_201_CREATED)
async def prepare_tds144(
    principal: CurrentUser,
    session: Session,
    deductee_register: Annotated[UploadFile, File(description="Payments to non-residents, CSV")],
    client_id: Annotated[int, Form()],
    period: QuarterField,
    file_on: FileOn = None,
) -> FilingOut:
    """Quarterly TDS statement on payments to non-residents (Form 144, formerly 27Q):
    rates in force plus cess, or the treaty rate where the payee has a tax residency
    certificate."""
    return await _prepare_tds(
        principal, session, "TDS144", deductee_register, client_id, period, file_on
    )


@router.post("/tcs143", response_model=FilingOut, status_code=status.HTTP_201_CREATED)
async def prepare_tcs143(
    principal: CurrentUser,
    session: Session,
    collectee_register: Annotated[UploadFile, File(description="Receipts and TCS, CSV")],
    client_id: Annotated[int, Form()],
    period: QuarterField,
    file_on: FileOn = None,
) -> FilingOut:
    """Quarterly TCS statement (Form 143, formerly 27EQ): rates by nature of goods, the
    higher rate without a PAN, interest on short collection and late payment."""
    return await _prepare_tds(
        principal, session, "TCS143", collectee_register, client_id, period, file_on
    )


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
    """The return JSON, for the portal's offline upload."""
    import json

    f = await _filing(session, principal, filing_id)
    p = f.payload
    tax_id = p.get("gstin") or p.get("trn") or p.get("tan")
    return Response(
        json.dumps(p, separators=(",", ":")),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{f.form}_{tax_id}_{_fp(f)}.json"'},
    )


@router.post("/{filing_id}/approve", response_model=FilingOut)
async def approve(filing_id: int, principal: Manager, session: Session) -> FilingOut:
    """A manager signs off. It must be someone other than the preparer, unless the firm
    has only one active member."""
    f = await _filing(session, principal, filing_id)
    _require(f, "prepared")
    open_notes = await session.scalar(
        select(func.count())
        .select_from(FilingNote)
        .where(FilingNote.filing_id == f.id, FilingNote.status == "open")
    )
    if open_notes:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"{open_notes} review point(s) are still open: clear them before approving.",
        )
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
    await notify(
        session,
        org_id=principal.org.id,
        to=[f.prepared_by],
        actor_id=principal.user.id,
        kind="filing.approved",
        title=f"{principal.user.full_name} approved {_label(f, c)}",
        body=c.name,
        link=f"filing:{f.id}",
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
    await notify(
        session,
        org_id=principal.org.id,
        to=[f.prepared_by],
        actor_id=principal.user.id,
        kind="filing.reopened",
        title=f"{principal.user.full_name} reopened {_label(f, c)}",
        body=c.name,
        link=f"filing:{f.id}",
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
    """Mark the client's task for this return and period done, if there is one."""
    task = (
        await session.execute(
            select(ComplianceTask).where(
                ComplianceTask.client_id == f.client_id,
                ComplianceTask.kind == TASK_KINDS.get(f.form, f.form.lower()),
                ComplianceTask.period == (f.summary or {}).get("task_period", f.period),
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


def _gsp(f: Filing) -> Gsp:
    if f.form not in ("GSTR1", "GSTR3B"):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"{FORM_NAMES.get(f.form, f.form)} is submitted on the tax authority's portal "
            "(EmaraTax for UAE VAT; the TIN facilitation centre or e-filing portal for TDS). "
            "Submit it there and record the reference here.",
        )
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
        await _gsp(f).request_otp(c.gstin, body.username)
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
    gsp = _gsp(f)
    fp = _fp(f)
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
        await _gsp(f).request_evc_otp(_token(f, c.gstin), c.gstin, _pan(body.pan))
    except GspError as exc:
        raise HTTPException(422, str(exc)) from None


@router.post("/{filing_id}/gsp/file", response_model=FilingOut)
async def gsp_file(filing_id: int, body: FileIn, principal: Manager, session: Session) -> FilingOut:
    """File the uploaded return with EVC. GSTN answers with the ARN."""
    f = await _filing(session, principal, filing_id)
    _require(f, "uploaded")
    c = await get_client(session, principal, f.client_id)
    gsp = _gsp(f)
    try:
        arn = await gsp.file_return(
            _token(f, c.gstin), c.gstin, f.form, _fp(f), _pan(body.pan), body.otp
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


# ---------- Review notes and the working paper (ADR 0042) ----------


class NoteIn(BaseModel):
    text: str = Field(min_length=3, max_length=2000)


class ClearIn(BaseModel):
    response: str = Field(default="", max_length=2000)


class NoteOut(BaseModel):
    id: int
    text: str
    status: str
    author: str | None
    response: str | None
    cleared_by: str | None
    created_at: datetime | None
    cleared_at: datetime | None


async def _notes(session: AsyncSession, filing_id: int) -> list[NoteOut]:
    rows = (
        await session.execute(
            select(FilingNote).where(FilingNote.filing_id == filing_id).order_by(FilingNote.id)
        )
    ).scalars()
    notes = list(rows)
    ids = {i for n in notes for i in (n.author_id, n.cleared_by) if i}
    names: dict[int, str] = {}
    if ids:
        res = await session.execute(select(User.id, User.full_name).where(User.id.in_(ids)))
        names = {i: nm for i, nm in res.all()}
    return [
        NoteOut(
            id=n.id,
            text=n.text,
            status=n.status,
            author=names.get(n.author_id or 0),
            response=n.response,
            cleared_by=names.get(n.cleared_by or 0),
            created_at=n.created_at,
            cleared_at=n.cleared_at,
        )
        for n in notes
    ]


@router.get("/{filing_id}/notes", response_model=list[NoteOut])
async def list_notes(filing_id: int, principal: CurrentUser, session: Session) -> list[NoteOut]:
    f = await _filing(session, principal, filing_id)
    return await _notes(session, f.id)


@router.post("/{filing_id}/notes", response_model=NoteOut, status_code=status.HTTP_201_CREATED)
async def add_note(
    filing_id: int, body: NoteIn, principal: CurrentUser, session: Session
) -> NoteOut:
    """Raise a review point. While any is open the return cannot be approved."""
    f = await _filing(session, principal, filing_id)
    _require(f, "prepared")
    n = FilingNote(
        org_id=principal.org.id, filing_id=f.id, author_id=principal.user.id, text=body.text
    )
    session.add(n)
    await session.flush()
    c = await get_client(session, principal, f.client_id)
    add_activity(
        session,
        org_id=principal.org.id,
        user_id=principal.user.id,
        client_id=c.id,
        kind="filing.note",
        summary=f"Raised a review point on {_label(f, c)}",
        details={"filing_id": f.id, "note_id": n.id},
    )
    await notify(
        session,
        org_id=principal.org.id,
        to=[f.prepared_by],
        actor_id=principal.user.id,
        kind="filing.note",
        title=f"{principal.user.full_name} raised a review point on {_label(f, c)}",
        body=body.text[:300],
        link=f"filing:{f.id}",
    )
    await session.commit()
    return next(x for x in await _notes(session, f.id) if x.id == n.id)


@router.post("/{filing_id}/notes/{note_id}/clear", response_model=NoteOut)
async def clear_note(
    filing_id: int, note_id: int, body: ClearIn, principal: CurrentUser, session: Session
) -> NoteOut:
    """Answer and clear a review point: the preparer, the note's author or a manager."""
    f = await _filing(session, principal, filing_id)
    n = await session.get(FilingNote, note_id)
    if n is None or n.filing_id != f.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such review point.")
    if n.status == "cleared":
        raise HTTPException(status.HTTP_409_CONFLICT, "Already cleared.")
    allowed = principal.user.id in (f.prepared_by, n.author_id) or principal.at_least("manager")
    if not allowed:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Only the preparer, the reviewer who raised it or a manager can clear it.",
        )
    n.status, n.response = "cleared", body.response.strip() or None
    n.cleared_by, n.cleared_at = principal.user.id, datetime.now(UTC)
    c = await get_client(session, principal, f.client_id)
    add_activity(
        session,
        org_id=principal.org.id,
        user_id=principal.user.id,
        client_id=c.id,
        kind="filing.note_cleared",
        summary=f"Cleared a review point on {_label(f, c)}",
        details={"filing_id": f.id, "note_id": n.id},
    )
    await session.commit()
    return next(x for x in await _notes(session, f.id) if x.id == n.id)


def _ts(v: datetime | date | None) -> str | None:
    if v is None:
        return None
    return v.strftime("%d %b %Y %H:%M") if isinstance(v, datetime) else v.strftime("%d %b %Y")


@router.get("/{filing_id}/workpaper", response_class=HTMLResponse)
async def working_paper(filing_id: int, principal: CurrentUser, session: Session) -> HTMLResponse:
    """A printable working paper: figures, checks, review points, sign-off, audit trail
    and the SHA-256 of the return JSON. Print it, or save it as PDF from the browser."""
    f = await _filing(session, principal, filing_id)
    c = await get_client(session, principal, f.client_id)
    out = await _out(session, f, c)
    acts = (
        await session.execute(
            select(Activity, User.full_name)
            .outerjoin(User, User.id == Activity.user_id)
            .where(Activity.client_id == c.id, Activity.kind.like("filing.%"))
            .order_by(Activity.id)
        )
    ).all()
    trail = [
        {"created_at": _ts(a.created_at), "user": name or "-", "summary": a.summary}
        for a, name in acts
        if (a.details or {}).get("filing_id") == f.id
    ]
    prepared_at = next(
        (t["created_at"] for t in reversed(trail) if "Prepared" in (t["summary"] or "")), None
    )
    pack = get_pack(c.country or "IN")
    data = out.model_dump()
    data.update(
        approved_at=_ts(out.approved_at),
        filed_on=_ts(out.filed_on),
        prepared_at=prepared_at,
        tax_id_label="TAN" if f.form in tds_statement.SCHEDULES else pack.tax_id,
        reference_label="Token no."
        if f.form in tds_statement.SCHEDULES
        else {"VAT201": "Reference"}.get(f.form, "ARN"),
        payload_sha256=workpaper.payload_hash(f.payload or {}),
    )
    notes = [
        {**n.model_dump(), "created_at": _ts(n.created_at), "cleared_at": _ts(n.cleared_at)}
        for n in await _notes(session, f.id)
    ]
    html = workpaper.render(
        firm=principal.org.name,
        filing=data,
        notes=notes,
        trail=trail,
        generated_by=principal.user.full_name,
        generated_at=datetime.now(UTC),
    )
    add_activity(
        session,
        org_id=principal.org.id,
        user_id=principal.user.id,
        client_id=c.id,
        kind="filing.workpaper",
        summary=f"Opened the working paper for {_label(f, c)}",
        details={"filing_id": f.id},
    )
    await session.commit()
    return HTMLResponse(html, headers={"Cache-Control": "no-store"})
