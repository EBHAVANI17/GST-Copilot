"""Tests for Compliance API Router (/api/v1/compliance)."""

from collections.abc import AsyncIterator

import pytest
from httpx import ASGITransport, AsyncClient

from gst_copilot.api.main import create_app


@pytest.fixture
async def client() -> AsyncIterator[AsyncClient]:
    async with AsyncClient(
        transport=ASGITransport(app=create_app()),
        base_url="http://testserver",
    ) as c:
        yield c


SAMPLE_BOOKS_CSV = (
    "row_id,supplier_gstin,supplier_name,invoice_no,invoice_date,taxable_value,"
    "igst,cgst,sgst,books_period\n"
    "R0001,29WFQCA3362Q6ZT,Kaveri Industries,INV/001,2026-05-10,6000000.00,"
    "1080000.00,0.00,0.00,2026-05\n"
    "R0002,29ZHGCQ8073L1ZL,Coral Distributors,INV/002,2026-05-15,500000.00,"
    "90000.00,0.00,0.00,2026-05\n"
)

SAMPLE_TWOB_CSV = (
    "row_id,supplier_gstin,trade_name,invoice_no,invoice_date,taxable_value,"
    "igst,cgst,sgst,return_period,itc_available\n"
    "B0001,29WFQCA3362Q6ZT,Kaveri Industries,INV/001,2026-05-10,6000000.00,"
    "1080000.00,0.00,0.00,2026-05,Y\n"
)


async def test_tds_194q_api_endpoint(client: AsyncClient) -> None:
    files = {
        "purchase_register": ("books.csv", SAMPLE_BOOKS_CSV.encode("utf-8"), "text/csv"),
    }
    res = await client.post(
        "/api/v1/compliance/tds-194q?buyer_turnover_exceeds_10cr=true",
        files=files,
    )
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["financial_year"] == "2026-27"
    assert data["total_suppliers_analyzed"] == 2
    assert data["suppliers_breaching_threshold"] == 1
    # Kaveri Industries: 60 Lakhs > 50 Lakhs by 10 Lakhs -> TDS 1,000.00
    assert data["total_excess_subject_to_tds"] == "1000000.00"
    assert data["total_mandatory_tds_liability"] == "1000.00"

    kaveri_summary = next(
        s for s in data["supplier_summaries"] if s["supplier_pan"] == "WFQCA3362Q"
    )
    assert kaveri_summary["threshold_breached"] is True
    assert kaveri_summary["mandatory_tds_amount"] == "1000.00"


async def test_vendor_notices_api_endpoint(client: AsyncClient) -> None:
    # Books has Kaveri (matched) and Coral (missing in 2B)
    files = {
        "purchase_register": ("books.csv", SAMPLE_BOOKS_CSV.encode("utf-8"), "text/csv"),
        "gstr2b": ("twob.csv", SAMPLE_TWOB_CSV.encode("utf-8"), "text/csv"),
    }
    res = await client.post(
        "/api/v1/compliance/vendor-notices",
        files=files,
    )
    assert res.status_code == 200, res.text
    data = res.json()
    # 1 supplier notice generated for Coral Distributors (missing in 2B)
    assert data["total_notices_generated"] == 1
    assert data["total_invoices_at_risk"] == 1
    assert data["total_tax_at_risk"] == "90000.00"

    notice = data["notices"][0]
    assert notice["supplier_gstin"] == "29ZHGCQ8073L1ZL"
    assert notice["total_tax_at_risk"] == "90000.00"
    assert "Section 16(2)(aa)" in notice["notice_text"]


async def test_vendor_notice_render_html_endpoint(client: AsyncClient) -> None:
    files = {
        "purchase_register": ("books.csv", SAMPLE_BOOKS_CSV.encode("utf-8"), "text/csv"),
        "gstr2b": ("twob.csv", SAMPLE_TWOB_CSV.encode("utf-8"), "text/csv"),
    }
    res = await client.post(
        "/api/v1/compliance/vendor-notices/render-html?supplier_gstin=29ZHGCQ8073L1ZL",
        files=files,
    )
    assert res.status_code == 200, res.text
    assert "text/html" in res.headers["content-type"]
    assert "<!DOCTYPE html>" in res.text
    assert "Statutory Demand Notice" in res.text
    assert "29ZHGCQ8073L1ZL" in res.text
    assert "90,000.00" in res.text


async def test_ais_cross_recon_api_endpoint(client: AsyncClient) -> None:
    import json

    sample_ais = json.dumps(
        [
            {
                "deductorPan": "WFQCA3362Q",
                "deductorName": "Kaveri Industries",
                "section": "194Q",
                "date": "2026-05-10",
                "grossAmount": "6000000.00",
                "tdsDeposited": "6000.00",
                "period": "Q1",
            }
        ]
    ).encode("utf-8")

    files = {
        "gst_sales_register": ("sales.csv", SAMPLE_BOOKS_CSV.encode("utf-8"), "text/csv"),
        "ais_statement": ("ais.json", sample_ais, "application/json"),
    }
    res = await client.post(
        "/api/v1/compliance/ais-cross-recon?tolerance=100.00",
        files=files,
    )
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["financial_year"] == "2026-27"
    assert data["total_customers_analyzed"] == 2
    assert data["matched_customers_count"] == 1  # Kaveri matched at 60 Lakhs
    assert data["total_ais_turnover"] == "6000000.00"
