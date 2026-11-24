"""FastAPI router for Section 194Q TDS / 206C(1H) TCS and Automated Vendor Discrepancy Notices.

Endpoints:
- POST /api/v1/compliance/tds-194q: Analyze purchase register for 194Q threshold & TDS
- POST /api/v1/compliance/vendor-notices: Generate legal demand notices for mismatched suppliers
- POST /api/v1/compliance/vendor-notices/render-html: Render HTML notice for a specific supplier
"""

from __future__ import annotations

import logging
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from gst_copilot.recon.ais_26as import parse_ais_data, reconcile_gst_with_ais
from gst_copilot.recon.matcher import reconcile
from gst_copilot.recon.notices import generate_vendor_notices
from gst_copilot.recon.parsers import parse_financial_upload
from gst_copilot.recon.tds_tcs import analyze_section_194q_compliance

log = logging.getLogger("gst_copilot.compliance")
router = APIRouter(prefix="/api/v1/compliance", tags=["compliance"])


# Pydantic Schemas
class SupplierTdsResponse(BaseModel):
    financial_year: str
    supplier_pan: str
    supplier_name: str
    gstins: list[str]
    invoice_count: int
    total_taxable_value: str
    total_tax_amount: str
    total_invoice_value: str
    threshold_limit: str
    threshold_breached: bool
    excess_over_threshold: str
    tds_rate: str
    mandatory_tds_amount: str
    pan_valid: bool
    status: str
    action_required: str
    tcs_206c1h_applicable: bool
    conflict_note: str
    invoice_numbers: list[str]


class TdsTcsReportResponse(BaseModel):
    financial_year: str
    total_suppliers_analyzed: int
    suppliers_breaching_threshold: int
    total_turnover_analyzed: str
    total_excess_subject_to_tds: str
    total_mandatory_tds_liability: str
    buyer_turnover_exceeds_10cr: bool
    supplier_summaries: list[SupplierTdsResponse]


class NoticeItemResponse(BaseModel):
    invoice_no: str
    invoice_date: str
    taxable_value: str
    books_tax: str
    gstr2b_tax: str
    tax_at_risk: str
    discrepancy_type: str
    variance_details: dict[str, str]
    section_16_4_cutoff: str
    days_to_cutoff: int


class VendorNoticeResponse(BaseModel):
    notice_reference: str
    notice_date: str
    recipient_name: str
    recipient_gstin: str
    supplier_name: str
    supplier_gstin: str
    financial_year: str
    total_invoices_affected: int
    total_taxable_value: str
    total_tax_at_risk: str
    nearest_cutoff_date: str
    minimum_days_remaining: int
    urgency_level: str
    items: list[NoticeItemResponse]
    notice_text: str
    notice_html: str


class VendorNoticesListResponse(BaseModel):
    total_notices_generated: int
    total_invoices_at_risk: int
    total_tax_at_risk: str
    notices: list[VendorNoticeResponse]


@router.post(
    "/tds-194q",
    response_model=TdsTcsReportResponse,
)
async def check_section_194q_endpoint(
    purchase_register: Annotated[
        UploadFile,
        File(description="Purchase Register file (.xlsx, .csv, or .json)"),
    ],
    buyer_turnover_exceeds_10cr: Annotated[
        bool,
        Query(description="Whether buyer gross sales exceeded INR 10 Cr in preceding FY"),
    ] = True,
    financial_year: Annotated[
        str | None,
        Query(description="Specific financial year to evaluate (e.g. '2026-27')"),
    ] = None,
) -> TdsTcsReportResponse:
    """Evaluate inward purchase register invoices for Section 194Q TDS ₹50 Lakhs threshold."""
    contents = await purchase_register.read()
    if not contents:
        raise HTTPException(400, "Empty purchase register file uploaded.")

    filename = purchase_register.filename or "purchase_register.csv"
    try:
        invoices, _ = parse_financial_upload(contents, filename=filename, source="books")
    except Exception as exc:
        raise HTTPException(400, f"Error parsing purchase register '{filename}': {exc}") from exc

    report = analyze_section_194q_compliance(
        invoices=invoices,
        buyer_turnover_exceeds_10cr=buyer_turnover_exceeds_10cr,
        target_fy=financial_year,
    )

    summaries = [
        SupplierTdsResponse(
            financial_year=s.financial_year,
            supplier_pan=s.supplier_pan,
            supplier_name=s.supplier_name,
            gstins=s.gstins,
            invoice_count=s.invoice_count,
            total_taxable_value=f"{s.total_taxable_value:.2f}",
            total_tax_amount=f"{s.total_tax_amount:.2f}",
            total_invoice_value=f"{s.total_invoice_value:.2f}",
            threshold_limit=f"{s.threshold_limit:.2f}",
            threshold_breached=s.threshold_breached,
            excess_over_threshold=f"{s.excess_over_threshold:.2f}",
            tds_rate=f"{s.tds_rate:.3f}",
            mandatory_tds_amount=f"{s.mandatory_tds_amount:.2f}",
            pan_valid=s.pan_valid,
            status=s.status,
            action_required=s.action_required,
            tcs_206c1h_applicable=s.tcs_206c1h_applicable,
            conflict_note=s.conflict_note,
            invoice_numbers=s.invoice_numbers,
        )
        for s in report.supplier_summaries
    ]

    return TdsTcsReportResponse(
        financial_year=report.financial_year,
        total_suppliers_analyzed=report.total_suppliers_analyzed,
        suppliers_breaching_threshold=report.suppliers_breaching_threshold,
        total_turnover_analyzed=f"{report.total_turnover_analyzed:.2f}",
        total_excess_subject_to_tds=f"{report.total_excess_subject_to_tds:.2f}",
        total_mandatory_tds_liability=f"{report.total_mandatory_tds_liability:.2f}",
        buyer_turnover_exceeds_10cr=report.buyer_turnover_exceeds_10cr,
        supplier_summaries=summaries,
    )


@router.post(
    "/vendor-notices",
    response_model=VendorNoticesListResponse,
)
async def generate_vendor_notices_endpoint(
    purchase_register: Annotated[
        UploadFile,
        File(description="Purchase Register file (.xlsx, .csv, or .json)"),
    ],
    gstr2b: Annotated[
        UploadFile,
        File(description="GSTR-2B Statement file (.xlsx, .csv, or .json)"),
    ],
    tolerance: Annotated[
        str,
        Query(description="Amount tolerance in Rupees (default: 1.00)"),
    ] = "1.00",
    recipient_gstin: Annotated[
        str,
        Query(description="Recipient GSTIN generating the notices"),
    ] = "29TESTG1234F1Z5",
    recipient_name: Annotated[
        str,
        Query(description="Recipient legal business name"),
    ] = "Corporate Enterprise Limited",
) -> VendorNoticesListResponse:
    """Generate formal legal demand notices for suppliers with GSTR-2B discrepancies."""
    books_bytes = await purchase_register.read()
    twob_bytes = await gstr2b.read()

    if not books_bytes or not twob_bytes:
        raise HTTPException(400, "Both purchase_register and gstr2b files are required.")

    try:
        tol = Decimal(tolerance)
    except Exception:
        tol = Decimal("1.00")

    books_invs, _ = parse_financial_upload(
        books_bytes,
        filename=purchase_register.filename or "books.csv",
        source="books",
    )
    twob_invs, _ = parse_financial_upload(
        twob_bytes,
        filename=gstr2b.filename or "gstr2b.json",
        source="gstr2b",
    )

    results = reconcile(books_invs, twob_invs, tolerance=tol)
    notices = generate_vendor_notices(
        results=results,
        books=books_invs,
        gstr2b=twob_invs,
        recipient_gstin=recipient_gstin,
        recipient_name=recipient_name,
    )

    tot_invs = sum(n.total_invoices_affected for n in notices)
    tot_tax_risk = sum((n.total_tax_at_risk for n in notices), Decimal("0.00"))

    notice_responses: list[VendorNoticeResponse] = []
    for n in notices:
        items_resp = [
            NoticeItemResponse(
                invoice_no=itm.invoice_no,
                invoice_date=itm.invoice_date.isoformat(),
                taxable_value=f"{itm.taxable_value:.2f}",
                books_tax=f"{itm.books_tax:.2f}",
                gstr2b_tax=f"{itm.gstr2b_tax:.2f}",
                tax_at_risk=f"{itm.tax_at_risk:.2f}",
                discrepancy_type=itm.discrepancy_type,
                variance_details=itm.variance_details,
                section_16_4_cutoff=itm.section_16_4_cutoff.isoformat(),
                days_to_cutoff=itm.days_to_cutoff,
            )
            for itm in n.items
        ]
        notice_responses.append(
            VendorNoticeResponse(
                notice_reference=n.notice_reference,
                notice_date=n.notice_date.isoformat(),
                recipient_name=n.recipient_name,
                recipient_gstin=n.recipient_gstin,
                supplier_name=n.supplier_name,
                supplier_gstin=n.supplier_gstin,
                financial_year=n.financial_year,
                total_invoices_affected=n.total_invoices_affected,
                total_taxable_value=f"{n.total_taxable_value:.2f}",
                total_tax_at_risk=f"{n.total_tax_at_risk:.2f}",
                nearest_cutoff_date=n.nearest_cutoff_date.isoformat(),
                minimum_days_remaining=n.minimum_days_remaining,
                urgency_level=n.urgency_level,
                items=items_resp,
                notice_text=n.notice_text,
                notice_html=n.notice_html,
            )
        )

    return VendorNoticesListResponse(
        total_notices_generated=len(notices),
        total_invoices_at_risk=tot_invs,
        total_tax_at_risk=f"{tot_tax_risk:.2f}",
        notices=notice_responses,
    )


@router.post(
    "/vendor-notices/render-html",
    response_class=HTMLResponse,
)
async def render_vendor_notice_html_endpoint(
    purchase_register: Annotated[
        UploadFile,
        File(description="Purchase Register file (.xlsx, .csv, or .json)"),
    ],
    gstr2b: Annotated[
        UploadFile,
        File(description="GSTR-2B Statement file (.xlsx, .csv, or .json)"),
    ],
    supplier_gstin: Annotated[
        str,
        Query(description="Supplier GSTIN to render the notice for"),
    ],
    tolerance: Annotated[
        str,
        Query(description="Amount tolerance in Rupees (default: 1.00)"),
    ] = "1.00",
    recipient_gstin: Annotated[
        str,
        Query(description="Recipient GSTIN generating the notices"),
    ] = "29TESTG1234F1Z5",
    recipient_name: Annotated[
        str,
        Query(description="Recipient legal business name"),
    ] = "Corporate Enterprise Limited",
) -> HTMLResponse:
    """Render printable statutory HTML notice for a single supplier."""
    books_bytes = await purchase_register.read()
    twob_bytes = await gstr2b.read()

    books_invs, _ = parse_financial_upload(
        books_bytes,
        filename=purchase_register.filename or "books.csv",
        source="books",
    )
    twob_invs, _ = parse_financial_upload(
        twob_bytes,
        filename=gstr2b.filename or "gstr2b.json",
        source="gstr2b",
    )

    try:
        tol = Decimal(tolerance)
    except Exception:
        tol = Decimal("1.00")

    results = reconcile(books_invs, twob_invs, tolerance=tol)
    notices = generate_vendor_notices(
        results=results,
        books=books_invs,
        gstr2b=twob_invs,
        recipient_gstin=recipient_gstin,
        recipient_name=recipient_name,
    )

    target_notice = next((n for n in notices if n.supplier_gstin == supplier_gstin), None)
    if not target_notice:
        raise HTTPException(
            404,
            f"No discrepancy notice found for supplier GSTIN '{supplier_gstin}'.",
        )

    return HTMLResponse(content=target_notice.notice_html, status_code=200)


class CustomerAisScheduleResponse(BaseModel):
    customer_pan: str
    customer_name: str
    gstins: list[str]
    financial_year: str
    gst_taxable_turnover: str
    gst_invoices_count: int
    ais_reported_turnover: str
    ais_transactions_count: int
    total_tds_deducted: str
    variance_amount: str
    status: str
    audit_risk_level: str
    statutory_explanation: str
    recommended_action: str


class AisGstReconciliationResponse(BaseModel):
    financial_year: str
    total_customers_analyzed: int
    matched_customers_count: int
    variance_customers_count: int
    total_gst_turnover: str
    total_ais_turnover: str
    net_variance: str
    high_risk_unreported_gst_exposure: str
    schedules: list[CustomerAisScheduleResponse]


@router.post(
    "/ais-cross-recon",
    response_model=AisGstReconciliationResponse,
)
async def reconcile_ais_endpoint(
    gst_sales_register: Annotated[
        UploadFile,
        File(description="GST Sales/Outward Register file (.xlsx, .csv, or .json)"),
    ],
    ais_statement: Annotated[
        UploadFile,
        File(description="Income Tax Form 26AS or AIS file (.json or .csv)"),
    ],
    tolerance: Annotated[
        str,
        Query(description="Variance tolerance in Rupees (default: 100.00)"),
    ] = "100.00",
    financial_year: Annotated[
        str | None,
        Query(description="Financial Year to evaluate (e.g. '2026-27')"),
    ] = None,
) -> AisGstReconciliationResponse:
    """Cross-reconcile GST outward supplies against Income Tax Form 26AS / AIS data."""
    sales_bytes = await gst_sales_register.read()
    ais_bytes = await ais_statement.read()

    if not sales_bytes or not ais_bytes:
        raise HTTPException(400, "Both gst_sales_register and ais_statement files are required.")

    sales_invs, _ = parse_financial_upload(
        sales_bytes,
        filename=gst_sales_register.filename or "sales.csv",
        source="books",
    )
    ais_txs = parse_ais_data(
        ais_bytes,
        filename=ais_statement.filename or "ais.json",
    )

    try:
        tol = Decimal(tolerance)
    except Exception:
        tol = Decimal("100.00")

    report = reconcile_gst_with_ais(
        gst_outward_invoices=sales_invs,
        ais_transactions=ais_txs,
        tolerance=tol,
        target_fy=financial_year,
    )

    schedules_resp = [
        CustomerAisScheduleResponse(
            customer_pan=s.customer_pan,
            customer_name=s.customer_name,
            gstins=s.gstins,
            financial_year=s.financial_year,
            gst_taxable_turnover=f"{s.gst_taxable_turnover:.2f}",
            gst_invoices_count=s.gst_invoices_count,
            ais_reported_turnover=f"{s.ais_reported_turnover:.2f}",
            ais_transactions_count=s.ais_transactions_count,
            total_tds_deducted=f"{s.total_tds_deducted:.2f}",
            variance_amount=f"{s.variance_amount:.2f}",
            status=s.status,
            audit_risk_level=s.audit_risk_level,
            statutory_explanation=s.statutory_explanation,
            recommended_action=s.recommended_action,
        )
        for s in report.schedules
    ]

    return AisGstReconciliationResponse(
        financial_year=report.financial_year,
        total_customers_analyzed=report.total_customers_analyzed,
        matched_customers_count=report.matched_customers_count,
        variance_customers_count=report.variance_customers_count,
        total_gst_turnover=f"{report.total_gst_turnover:.2f}",
        total_ais_turnover=f"{report.total_ais_turnover:.2f}",
        net_variance=f"{report.net_variance:.2f}",
        high_risk_unreported_gst_exposure=f"{report.high_risk_unreported_gst_exposure:.2f}",
        schedules=schedules_resp,
    )
