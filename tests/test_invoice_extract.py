"""Tests for PDF invoice extraction and POST /check-invoice/upload."""

import io
from collections.abc import AsyncIterator
from unittest.mock import MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient
from pypdf import PdfWriter

from gst_copilot.api.main import create_app
from gst_copilot.invoice.extract import InvoiceExtractionError, extract_invoice_from_pdf


@pytest.fixture
async def client() -> AsyncIterator[AsyncClient]:
    app = create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


def test_extract_invoice_from_mocked_pdf() -> None:
    sample_text = """
    TAX INVOICE
    Supplier GSTIN: 27AAPFU0939F1ZV
    Recipient GSTIN: 09AAAUP8175A1ZG
    Invoice Number: INV/2026/042
    Invoice Date: 2026-04-10
    Place of Supply: 09
    Taxable Value: 100,000.00
    IGST: 18,000.00
    Total Invoice Value: 118,000.00
    """
    mock_page = MagicMock()
    mock_page.extract_text.return_value = sample_text

    with patch("gst_copilot.invoice.extract.PdfReader") as mock_reader_cls:
        mock_reader = MagicMock()
        mock_reader.pages = [mock_page]
        mock_reader_cls.return_value = mock_reader

        inv = extract_invoice_from_pdf(b"%PDF-1.4-dummy")

        assert inv.supplier_gstin == "27AAPFU0939F1ZV"
        assert inv.recipient_gstin == "09AAAUP8175A1ZG"
        assert inv.invoice_no == "INV/2026/042"
        assert inv.place_of_supply == "09"
        assert str(inv.taxable_value) == "100000.00"
        assert str(inv.igst) == "18000.00"
        assert str(inv.invoice_total) == "118000.00"


def test_extract_invoice_rejects_blank_pdf() -> None:
    """Verifies that a blank PDF raises InvoiceExtractionError with zero dummy fallbacks."""
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    buf = io.BytesIO()
    writer.write(buf)

    with pytest.raises(InvoiceExtractionError) as exc_info:
        extract_invoice_from_pdf(buf.getvalue())

    err = exc_info.value
    assert "supplier_gstin" in err.missing_fields
    assert "invoice_no" in err.missing_fields
    assert "invoice_date" in err.missing_fields
    assert "taxable_value" in err.missing_fields
    assert err.extracted_data["supplier_gstin"] is None
    assert err.extracted_data["invoice_no"] is None


def test_extract_invoice_partial_missing_fields() -> None:
    """Verifies that partial extraction preserves extracted fields and identifies missing ones."""
    sample_text = """
    TAX INVOICE
    Supplier GSTIN: 27AAPFU0939F1ZV
    Invoice Number: INV/2026/099
    """
    mock_page = MagicMock()
    mock_page.extract_text.return_value = sample_text

    with patch("gst_copilot.invoice.extract.PdfReader") as mock_reader_cls:
        mock_reader = MagicMock()
        mock_reader.pages = [mock_page]
        mock_reader_cls.return_value = mock_reader

        with pytest.raises(InvoiceExtractionError) as exc_info:
            extract_invoice_from_pdf(b"%PDF-1.4-dummy")

        err = exc_info.value
        assert "taxable_value" in err.missing_fields
        assert "invoice_date" in err.missing_fields
        assert "supplier_gstin" not in err.missing_fields
        assert err.extracted_data["supplier_gstin"] == "27AAPFU0939F1ZV"
        assert err.extracted_data["invoice_no"] == "INV/2026/099"


async def test_api_check_invoice_upload_rejects_blank_pdf(client: AsyncClient) -> None:
    """Verifies that POST /check-invoice/upload rejects an unparseable blank PDF with 422."""
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    buf = io.BytesIO()
    writer.write(buf)
    pdf_bytes = buf.getvalue()

    files = {"invoice_file": ("invoice.pdf", pdf_bytes, "application/pdf")}
    res = await client.post("/check-invoice/upload", files=files)
    assert res.status_code == 422
    data = res.json()
    assert "Failed to parse PDF invoice" in data["detail"]
    assert "supplier_gstin" in data["detail"]


async def test_api_check_invoice_upload_valid_pdf(client: AsyncClient) -> None:
    """Verifies that POST /check-invoice/upload succeeds on a PDF with valid invoice text."""
    sample_text = """
    TAX INVOICE
    Supplier GSTIN: 27AAPFU0939F1ZV
    Recipient GSTIN: 09AAAUP8175A1ZG
    Invoice Number: INV/2026/042
    Invoice Date: 2026-04-10
    Place of Supply: 09
    Taxable Value: 100,000.00
    IGST: 18,000.00
    Total Invoice Value: 118,000.00
    """
    mock_page = MagicMock()
    mock_page.extract_text.return_value = sample_text

    with patch("gst_copilot.invoice.extract.PdfReader") as mock_reader_cls:
        mock_reader = MagicMock()
        mock_reader.pages = [mock_page]
        mock_reader_cls.return_value = mock_reader

        files = {"invoice_file": ("invoice.pdf", b"%PDF-valid", "application/pdf")}
        res = await client.post("/check-invoice/upload", files=files)
        assert res.status_code == 200
        data = res.json()
        assert data["ok"] is True
        assert "extracted_invoice" in data
        assert data["extracted_invoice"]["supplier_gstin"] == "27AAPFU0939F1ZV"
        assert data["extracted_invoice"]["invoice_no"] == "INV/2026/042"
        assert data["extracted_invoice"]["taxable_value"] == "100000.00"
        assert data["extracted_invoice"]["igst"] == "18000.00"
        assert data["extracted_invoice"]["invoice_total"] == "118000.00"
