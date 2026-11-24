"""POST /reconcile: upload the purchase register and GSTR-2B, get every invoice labelled.

No invoice data is written to the database and only counts are logged. Uploads of
1 MB or less stay in RAM; larger uploads (up to MAX_BYTES) are spooled to the OS
temporary directory by Starlette's UploadFile, so "never stored" is not accurate
for those. See _read for the tmpfs requirement.
"""

import asyncio
import logging
from collections import Counter
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from gst_copilot.config import get_settings
from gst_copilot.recon.explain import EXPLANATIONS
from gst_copilot.recon.export_excel import generate_reconciliation_excel_pack
from gst_copilot.recon.gstr3b import Table4Row, TaxBreakdown, compile_table4
from gst_copilot.recon.jobs import (
    create_job,
    execute_reconciliation_job,
    get_job,
)
from gst_copilot.recon.matcher import Result, reconcile, results_csv
from gst_copilot.recon.models import LABELS, Invoice, Source
from gst_copilot.recon.parsers import parse_financial_upload

log = logging.getLogger("gst_copilot.recon")
router = APIRouter(tags=["reconcile"])

MAX_BYTES = 5 * 1024 * 1024  # 5 MB per file: about 30,000 invoice rows
MAX_ROWS = 20_000


class InvoiceResult(BaseModel):
    books_id: str | None
    gstr2b_id: str | None
    label: str
    supplier_gstin: str
    invoice_no: str
    total_tax: str  # rupees as text, so no float rounding: "18000.50"
    details: dict[str, str]
    confidence: str = "1.0000"


class ExplanationResponse(BaseModel):
    title: str
    explanation: str
    action: str
    gstr3b_row: str
    citation: str


class TaxBreakdownResponse(BaseModel):
    igst: str
    cgst: str
    sgst: str
    cess: str
    total: str


class Table4RowResponse(BaseModel):
    row_key: str
    description: str
    tax: TaxBreakdownResponse
    invoice_count: int
    invoice_refs: list[str]
    tax_rupees: TaxBreakdownResponse  # section 170 nearest-rupee return presentation


class RestrictionResponse(BaseModel):
    row_id: str
    basis: str
    status: str
    detail: str
    tax: TaxBreakdownResponse
    verification: str


class DraftGSTR3BResponse(BaseModel):
    """Draft Form GSTR-3B Table 4 (Eligible ITC) response model.

    Compiles Table 4 rows from reconciliation results following the CBIC Circular
    170 row mapping. `tax` is exact to paise; `tax_rupees` is the section 170
    nearest-rupee presentation of the same row.
    Note: Outward supplies (Table 3.1, 3.2), reverse charge inward (Table 4(A)(3)),
    and interest/late fees (Table 5.1) are outside current implemented scope.
    """

    a5_all_other_itc: Table4RowResponse
    b1_permanent_reversals: Table4RowResponse
    b2_temporary_reversals: Table4RowResponse
    c_net_itc: Table4RowResponse
    d1_reclaimed: Table4RowResponse
    d2_ineligible: Table4RowResponse
    a1_import_goods: Table4RowResponse | None = None
    a2_import_sez: Table4RowResponse | None = None
    a4_isd_credit: Table4RowResponse | None = None
    pending_review: Table4RowResponse | None = None
    restrictions: list[RestrictionResponse] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    disclaimer: str


class ReconcileResponse(BaseModel):
    tolerance_rupees: str
    books_rows: int
    gstr2b_rows: int
    summary: dict[str, int]  # invoices per label
    tax_by_label: dict[str, str]  # total tax per label (books side; GSTR-2B if only there)
    explanations: dict[str, ExplanationResponse] = Field(default_factory=dict)
    draft_3b: DraftGSTR3BResponse | None = None
    ignored_columns: dict[str, list[str]] = Field(default_factory=dict)
    results: list[InvoiceResult]
    disclaimer: str = "Reconciliation aid, not tax advice. Check results before filing."


class JobStatusResponse(BaseModel):
    job_id: str
    status: str
    progress_pct: int
    stage: str
    books_count: int = 0
    gstr2b_count: int = 0
    summary: dict[str, int] = Field(default_factory=dict)
    error_message: str | None = None


def _build_reconcile_response(
    books: list[Invoice],
    twob: list[Invoice],
    results: list[Result],
    tol: Decimal,
    books_unused: list[str],
    twob_unused: list[str],
    claim_date: date | None = None,
) -> ReconcileResponse:
    summary: Counter[str] = Counter(r.label for r in results)
    by_books = {r.row_id: r for r in books}
    by_twob = {r.row_id: r for r in twob}
    tax: dict[str, Decimal] = {}
    items = []
    for r in results:
        inv = by_books[r.books_id] if r.books_id else by_twob[r.gstr2b_id or ""]
        tax[r.label] = tax.get(r.label, Decimal("0")) + inv.total_tax
        items.append(
            InvoiceResult(
                books_id=r.books_id,
                gstr2b_id=r.gstr2b_id,
                label=r.label,
                supplier_gstin=inv.supplier_gstin,
                invoice_no=inv.invoice_no,
                total_tax=f"{inv.total_tax:.2f}",
                details=r.diffs,
                confidence=f"{r.confidence:.4f}",
            )
        )
    active_summary = {label: summary[label] for label in LABELS if summary[label]}
    explanations = {
        label: ExplanationResponse(
            title=EXPLANATIONS[label].title,
            explanation=EXPLANATIONS[label].explanation,
            action=EXPLANATIONS[label].action,
            gstr3b_row=EXPLANATIONS[label].gstr3b_row,
            citation=EXPLANATIONS[label].citation,
        )
        for label in active_summary
        if label in EXPLANATIONS
    }

    def _tax_response(t: TaxBreakdown) -> TaxBreakdownResponse:
        return TaxBreakdownResponse(
            igst=f"{t.igst:.2f}",
            cgst=f"{t.cgst:.2f}",
            sgst=f"{t.sgst:.2f}",
            cess=f"{t.cess:.2f}",
            total=f"{t.total:.2f}",
        )

    def _row_response(row: Table4Row) -> Table4RowResponse:
        return Table4RowResponse(
            row_key=row.row_key,
            description=row.description,
            tax=_tax_response(row.tax),
            invoice_count=row.invoice_count,
            invoice_refs=row.invoice_refs,
            tax_rupees=_tax_response(row.rounded_tax),
        )

    t4 = compile_table4(books, twob, results, claim_date=claim_date)
    draft_3b_resp = DraftGSTR3BResponse(
        a5_all_other_itc=_row_response(t4.a5_all_other_itc),
        b1_permanent_reversals=_row_response(t4.b1_permanent_reversals),
        b2_temporary_reversals=_row_response(t4.b2_temporary_reversals),
        c_net_itc=_row_response(t4.c_net_itc),
        d1_reclaimed=_row_response(t4.d1_reclaimed),
        d2_ineligible=_row_response(t4.d2_ineligible),
        a1_import_goods=_row_response(t4.a1_import_goods) if t4.a1_import_goods else None,
        a2_import_sez=_row_response(t4.a2_import_sez) if t4.a2_import_sez else None,
        a4_isd_credit=_row_response(t4.a4_isd_credit) if t4.a4_isd_credit else None,
        pending_review=_row_response(t4.pending_review) if t4.pending_review else None,
        restrictions=[
            RestrictionResponse(
                row_id=x.row_id,
                basis=x.basis,
                status=x.status,
                detail=x.detail,
                tax=_tax_response(TaxBreakdown(x.igst, x.cgst, x.sgst, x.cess)),
                verification=x.verification,
            )
            for x in t4.restrictions
        ],
        notes=t4.notes,
        disclaimer=t4.disclaimer,
    )

    return ReconcileResponse(
        tolerance_rupees=f"{tol:.2f}",
        books_rows=len(books),
        gstr2b_rows=len(twob),
        summary=active_summary,
        tax_by_label={label: f"{tax[label]:.2f}" for label in LABELS if label in tax},
        explanations=explanations,
        draft_3b=draft_3b_resp,
        ignored_columns={
            k: v for k, v in {"books": books_unused, "gstr2b": twob_unused}.items() if v
        },
        results=items,
    )


async def _read(upload: UploadFile, source: Source) -> tuple[list[Invoice], list[str]]:
    """Read and validate a multi-format financial upload (CSV, JSON, XLSX).

    Upload Privacy & Spooling Boundary:
    Starlette's UploadFile uses Python's tempfile.SpooledTemporaryFile(max_size=1024*1024).
    Files <= 1 MB remain strictly in RAM. Files between 1 MB and 5 MB (MAX_BYTES)
    are spooled by the Python runtime to the OS temporary directory (/tmp or %TEMP%).
    To achieve true zero-disk persistence in production deployments, the container
    or host environment must mount /tmp as a RAM-backed tmpfs and configure reverse-proxy
    request buffering accordingly.
    """
    name = upload.filename or source
    data = await upload.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, f"{name}: larger than 5 MB.")
    try:
        rows, unused = parse_financial_upload(data, name, source)
    except (ValueError, KeyError) as exc:
        raise HTTPException(422, str(exc)) from None
    if len(rows) > MAX_ROWS:
        raise HTTPException(413, f"{name}: over {MAX_ROWS} rows.")
    return rows, unused


@router.post(
    "/reconcile",
    response_model=ReconcileResponse,
    responses={200: {"content": {"text/csv": {}}, "description": "JSON, or CSV with format=csv"}},
)
async def reconcile_endpoint(
    purchase_register: Annotated[UploadFile, File(description="Your purchase register CSV")],
    gstr2b: Annotated[UploadFile, File(description="GSTR-2B (B2B invoices) CSV")],
    tolerance: Annotated[float | None, Query(ge=0, le=100, description="Rupees")] = None,
    format: Annotated[Literal["json", "csv"], Query()] = "json",
    claim_date: Annotated[
        date | None,
        Query(description="Date credit is taken (return furnished). Enables section 16(4)."),
    ] = None,
    date_tolerance_days: Annotated[
        int, Query(ge=0, le=365, description="Date matching window tolerance in days")
    ] = 30,
) -> ReconcileResponse | Response:
    books, books_unused = await _read(purchase_register, "books")
    twob, twob_unused = await _read(gstr2b, "gstr2b")
    tol = Decimal(
        str(tolerance if tolerance is not None else get_settings().recon_tolerance_rupees)
    )
    results = reconcile(books, twob, tol, date_tolerance_days=date_tolerance_days)
    summary: Counter[str] = Counter(r.label for r in results)
    log.info(
        "reconciled",
        extra={"fields": {"books_rows": len(books), "gstr2b_rows": len(twob),
                          **summary}},
    )  # fmt: skip

    if format == "csv":
        return Response(
            results_csv(results),
            media_type="text/csv",
            headers={"Content-Disposition": 'attachment; filename="reconciliation.csv"'},
        )

    return _build_reconcile_response(
        books, twob, results, tol, books_unused, twob_unused, claim_date
    )


@router.post(
    "/reconcile/export-excel",
    responses={
        200: {
            "content": {"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": {}},
            "description": "Multi-Tab Excel Reconciliation Pack (.xlsx)",
        }
    },
)
async def export_reconciliation_excel_endpoint(
    purchase_register: Annotated[
        UploadFile, File(description="Your purchase register (XLSX, JSON, or CSV)")
    ],
    gstr2b: Annotated[UploadFile, File(description="GSTR-2B statement (JSON, XLSX, or CSV)")],
    tolerance: Annotated[float | None, Query(ge=0, le=100, description="Rupees")] = None,
    claim_date: Annotated[
        date | None,
        Query(description="Date credit is taken. Enables section 16(4)."),
    ] = None,
    date_tolerance_days: Annotated[
        int, Query(ge=0, le=365, description="Date matching window tolerance in days")
    ] = 30,
) -> Response:
    """Generate and download the complete 4-tab Excel Reconciliation Pack."""
    books, _ = await _read(purchase_register, "books")
    twob, _ = await _read(gstr2b, "gstr2b")
    tol = Decimal(
        str(tolerance if tolerance is not None else get_settings().recon_tolerance_rupees)
    )
    results = reconcile(books, twob, tol, date_tolerance_days=date_tolerance_days)
    draft_3b = compile_table4(books, twob, results, claim_date=claim_date)
    excel_bytes = generate_reconciliation_excel_pack(books, twob, results, draft_3b, tol)

    return Response(
        content=excel_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="gst_reconciliation_pack.xlsx"'},
    )


@router.post(
    "/reconcile/jobs",
    response_model=JobStatusResponse,
    status_code=202,
)
async def start_reconciliation_job_endpoint(
    purchase_register: Annotated[UploadFile, File(description="Your purchase register")],
    gstr2b: Annotated[UploadFile, File(description="GSTR-2B statement")],
    tolerance: Annotated[float | None, Query(ge=0, le=100, description="Rupees")] = None,
    claim_date: Annotated[
        date | None,
        Query(description="Date credit is taken. Enables section 16(4)."),
    ] = None,
    date_tolerance_days: Annotated[
        int, Query(ge=0, le=365, description="Date matching window tolerance in days")
    ] = 30,
) -> JobStatusResponse:
    """Start asynchronous reconciliation job in the background."""
    books_data = await purchase_register.read(MAX_BYTES + 1)
    if len(books_data) > MAX_BYTES:
        raise HTTPException(413, "Purchase register exceeds 5 MB limit.")
    gstr2b_data = await gstr2b.read(MAX_BYTES + 1)
    if len(gstr2b_data) > MAX_BYTES:
        raise HTTPException(413, "GSTR-2B file exceeds 5 MB limit.")

    tol = Decimal(
        str(tolerance if tolerance is not None else get_settings().recon_tolerance_rupees)
    )
    job = create_job(
        books_filename=purchase_register.filename or "books",
        gstr2b_filename=gstr2b.filename or "gstr2b",
        tolerance=tol,
        date_tolerance_days=date_tolerance_days,
        claim_date=claim_date,
    )
    asyncio.create_task(execute_reconciliation_job(job.job_id, books_data, gstr2b_data))

    return JobStatusResponse(
        job_id=job.job_id,
        status=job.status,
        progress_pct=job.progress_pct,
        stage=job.stage,
    )


@router.get(
    "/reconcile/jobs/{job_id}",
    response_model=JobStatusResponse,
)
async def get_reconciliation_job_status_endpoint(job_id: str) -> JobStatusResponse:
    """Query progress and execution status of a reconciliation background job."""
    job = get_job(job_id)
    if not job:
        raise HTTPException(404, f"Reconciliation job '{job_id}' not found.")
    return JobStatusResponse(
        job_id=job.job_id,
        status=job.status,
        progress_pct=job.progress_pct,
        stage=job.stage,
        books_count=job.books_count,
        gstr2b_count=job.gstr2b_count,
        summary=job.summary,
        error_message=job.error_message,
    )


@router.get(
    "/reconcile/jobs/{job_id}/export-excel",
    responses={
        200: {
            "content": {"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": {}},
            "description": "Multi-Tab Excel Reconciliation Pack (.xlsx)",
        }
    },
)
async def download_job_excel_endpoint(job_id: str) -> Response:
    """Download the pre-generated Excel Reconciliation Pack for a completed job."""
    job = get_job(job_id)
    if not job:
        raise HTTPException(404, f"Reconciliation job '{job_id}' not found.")
    if job.status == "FAILED":
        raise HTTPException(400, f"Reconciliation job failed: {job.error_message}")
    if job.status != "COMPLETED" or not job.excel_bytes:
        raise HTTPException(409, f"Job '{job_id}' is still {job.status} ({job.progress_pct}%).")

    return Response(
        content=job.excel_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="reconciliation_{job.job_id[:8]}.xlsx"'
        },
    )
