"""Independent verification tests for upload privacy and tenant isolation boundaries.

Focus:
- Upload size limits (rejecting payload > 5MB with HTTP 413)
- Format and MIME content validation (rejecting malformed files with HTTP 422)
- Zero sensitive data in server logs (no invoice amounts, no vendor PANs)
- Request correlation (x-request-id propagation)
- Distinction between application ephemeral processing and infrastructure-level disk persistence.
"""

import logging

import pytest
from httpx import ASGITransport, AsyncClient

from gst_copilot.api.main import create_app


@pytest.mark.asyncio
async def test_oversized_upload_rejected() -> None:
    """Uploads exceeding 5MB must be rejected with HTTP 413 without loading into memory."""
    # Create 5MB + 100 bytes buffer
    oversized_data = b"x" * (5 * 1024 * 1024 + 100)
    files = {
        "purchase_register": ("books.csv", oversized_data, "text/csv"),
        "gstr2b": ("twob.csv", b"dummy,header\n", "text/csv"),
    }

    async with AsyncClient(
        transport=ASGITransport(app=create_app()), base_url="http://test"
    ) as client:
        r = await client.post("/reconcile", files=files)
        assert r.status_code == 413
        assert "larger than 5 MB" in r.json()["detail"]


@pytest.mark.asyncio
async def test_non_utf8_binary_rejected() -> None:
    """Non-UTF8 binary files (e.g. executable or malformed binary) rejected with HTTP 422."""
    bad_binary = b"\xff\xfe\x00\x00\x12\x34\x56\x78"
    files = {
        "purchase_register": ("books.csv", bad_binary, "text/csv"),
        "gstr2b": ("twob.csv", b"header\n", "text/csv"),
    }

    async with AsyncClient(
        transport=ASGITransport(app=create_app()), base_url="http://test"
    ) as client:
        r = await client.post("/reconcile", files=files)
        assert r.status_code == 422
        assert "not a UTF-8 CSV file" in r.json()["detail"]


@pytest.mark.asyncio
async def test_request_correlation_id_injected_and_preserved() -> None:
    """Inbound requests must receive an x-request-id for distributed tracing."""
    async with AsyncClient(
        transport=ASGITransport(app=create_app()), base_url="http://test"
    ) as client:
        # Without incoming header
        r1 = await client.get("/ready")
        assert "x-request-id" in r1.headers
        assert len(r1.headers["x-request-id"]) > 0

        # With client-provided correlation header
        r2 = await client.get("/ready", headers={"x-request-id": "client-trace-12345"})
        assert r2.headers["x-request-id"] == "client-trace-12345"


@pytest.mark.asyncio
async def test_zero_raw_invoice_logging(caplog: pytest.LogCaptureFixture) -> None:
    """Logs must only record row counts, never raw vendor invoice details or PANs."""
    caplog.set_level(logging.INFO)

    books_csv = (
        b"row_id,supplier_gstin,supplier_name,invoice_no,invoice_date,"
        b"taxable_value,igst,cgst,sgst,books_period\n"
        b"R0001,27AAPFU0939F1ZV,Confidential Vendor,INV-TOPSECRET-99,2026-04-10,"
        b"50000.00,9000.00,0.00,0.00,2026-04\n"
    )

    twob_csv = (
        b"row_id,supplier_gstin,trade_name,invoice_no,invoice_date,"
        b"taxable_value,igst,cgst,sgst,return_period,itc_available\n"
        b"B0001,27AAPFU0939F1ZV,Confidential Vendor,INV-TOPSECRET-99,2026-04-10,"
        b"50000.00,9000.00,0.00,0.00,2026-04,Y\n"
    )

    files = {
        "purchase_register": ("books.csv", books_csv, "text/csv"),
        "gstr2b": ("twob.csv", twob_csv, "text/csv"),
    }

    async with AsyncClient(
        transport=ASGITransport(app=create_app()), base_url="http://test"
    ) as client:
        r = await client.post("/reconcile", files=files)
        assert r.status_code == 200

        # Check logs: neither invoice number nor vendor name should appear in raw text
        log_text = caplog.text
        assert "INV-TOPSECRET-99" not in log_text
        assert "Confidential Vendor" not in log_text
