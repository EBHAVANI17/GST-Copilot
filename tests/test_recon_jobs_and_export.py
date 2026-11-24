"""Tests for Reconciliation Async Job Engine and Multi-Tab Excel Export (ADR 0027, P2/P3).

Verifies:
- generate_reconciliation_excel_pack creates valid 4-tab OpenXML (.xlsx) archive.
- POST /reconcile/export-excel produces downloadable Excel pack.
- POST /reconcile/jobs initiates background execution with progress tracking.
- GET /reconcile/jobs/{job_id} reports real-time execution state.
- GET /reconcile/jobs/{job_id}/export-excel streams completed workbook.
"""

import asyncio
import io
import zipfile
from decimal import Decimal

import pytest
from httpx import ASGITransport, AsyncClient
from tests.test_recon_multiformat import (
    _make_sample_excel_register,
    _make_sample_gstr2b_json,
)

from gst_copilot.api.main import create_app
from gst_copilot.recon.export_excel import generate_reconciliation_excel_pack
from gst_copilot.recon.gstr3b import compile_table4
from gst_copilot.recon.jobs import (
    create_job,
    execute_reconciliation_job,
    get_job,
)
from gst_copilot.recon.matcher import reconcile
from gst_copilot.recon.parsers import parse_financial_upload


def test_generate_reconciliation_excel_pack_structure() -> None:
    """Verify generate_reconciliation_excel_pack creates a genuine multi-tab OpenXML workbook."""
    books_bytes = _make_sample_excel_register()
    gstr2b_bytes = _make_sample_gstr2b_json()

    books, _ = parse_financial_upload(books_bytes, "books.xlsx", "books")
    twob, _ = parse_financial_upload(gstr2b_bytes, "2b.json", "gstr2b")
    results = reconcile(books, twob)
    draft_3b = compile_table4(books, twob, results)

    xlsx_bytes = generate_reconciliation_excel_pack(
        books, twob, results, draft_3b, tolerance=Decimal("1.00")
    )

    # 1. Must be a genuine ZIP archive with OpenXML structure
    assert xlsx_bytes.startswith(b"PK\x03\x04")
    with zipfile.ZipFile(io.BytesIO(xlsx_bytes)) as z:
        names = z.namelist()
        assert "[Content_Types].xml" in names
        assert "xl/workbook.xml" in names

        # 4 Worksheets created
        sheets = [n for n in names if n.startswith("xl/worksheets/sheet")]
        assert len(sheets) == 4

        # Read shared strings to verify key statutory sections are written
        shared_strings = z.read("xl/sharedStrings.xml").decode("utf-8")
        assert "4(A)(1)" in shared_strings
        assert "4(A)(5)" in shared_strings
        assert "4(C)" in shared_strings
        assert "FORM GSTR-3B TABLE 4" in shared_strings


@pytest.mark.asyncio
async def test_reconcile_export_excel_api() -> None:
    """Integration: Test POST /reconcile/export-excel downloads valid .xlsx workbook."""
    app = create_app()
    books_bytes = _make_sample_excel_register()
    gstr2b_bytes = _make_sample_gstr2b_json()

    xlsx_mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    files = {
        "purchase_register": ("purchase_register.xlsx", books_bytes, xlsx_mime),
        "gstr2b": ("gstr2b.json", gstr2b_bytes, "application/json"),
    }

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.post("/reconcile/export-excel", files=files)
        assert resp.status_code == 200
        assert resp.headers["content-type"] == xlsx_mime
        assert "attachment; filename=" in resp.headers["content-disposition"]

        content = resp.content
        assert content.startswith(b"PK\x03\x04")
        with zipfile.ZipFile(io.BytesIO(content)) as z:
            assert len([n for n in z.namelist() if n.startswith("xl/worksheets/sheet")]) == 4


@pytest.mark.asyncio
async def test_reconcile_background_job_workflow() -> None:
    """End-to-end integration: Start async job, track progress, download Excel pack."""
    app = create_app()
    books_bytes = _make_sample_excel_register()
    gstr2b_bytes = _make_sample_gstr2b_json()

    xlsx_mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    files = {
        "purchase_register": ("purchase_register.xlsx", books_bytes, xlsx_mime),
        "gstr2b": ("gstr2b.json", gstr2b_bytes, "application/json"),
    }

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # 1. Start job (202 Accepted)
        start_resp = await client.post("/reconcile/jobs", files=files)
        assert start_resp.status_code == 202
        data = start_resp.json()
        assert "job_id" in data
        job_id = data["job_id"]
        assert data["status"] in ("PENDING", "PROCESSING", "COMPLETED")

        # 2. Wait for completion (give background task time to run)
        for _ in range(20):
            status_resp = await client.get(f"/reconcile/jobs/{job_id}")
            assert status_resp.status_code == 200
            st_data = status_resp.json()
            if st_data["status"] == "COMPLETED":
                break
            await asyncio.sleep(0.1)

        assert st_data["status"] == "COMPLETED"
        assert st_data["progress_pct"] == 100
        assert st_data["books_count"] == 3
        assert st_data["gstr2b_count"] == 4
        assert "matched" in st_data["summary"]

        # 3. Download generated Excel pack
        excel_resp = await client.get(f"/reconcile/jobs/{job_id}/export-excel")
        assert excel_resp.status_code == 200
        assert excel_resp.headers["content-type"] == xlsx_mime
        assert excel_resp.content.startswith(b"PK\x03\x04")


@pytest.mark.asyncio
async def test_reconcile_job_not_found_and_errors() -> None:
    """Test 404 on nonexistent job and error handling."""
    app = create_app()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # 1. Nonexistent job status
        resp = await client.get("/reconcile/jobs/nonexistent-uuid-1234")
        assert resp.status_code == 404

        # 2. Nonexistent job excel export
        resp_exp = await client.get("/reconcile/jobs/nonexistent-uuid-1234/export-excel")
        assert resp_exp.status_code == 404

        # 3. Premature export on pending job
        job = create_job("test_books.csv", "test_2b.csv")
        resp_premature = await client.get(f"/reconcile/jobs/{job.job_id}/export-excel")
        assert resp_premature.status_code == 409
        assert "is still PENDING" in resp_premature.json()["detail"]


@pytest.mark.asyncio
async def test_execute_reconciliation_job_failure_handling() -> None:
    """Test execution failure sets status=FAILED and records error message."""
    job = create_job("corrupted.bin", "corrupted2.bin")
    # Pass corrupted non-UTF8/non-excel bytes
    corrupted_data = b"\x00\xff\xfe\x01\x02\x03"
    await execute_reconciliation_job(job.job_id, corrupted_data, corrupted_data)

    retrieved = get_job(job.job_id)
    assert retrieved is not None
    assert retrieved.status == "FAILED"
    assert retrieved.error_message is not None
    assert "not a UTF-8 CSV file" in retrieved.error_message
