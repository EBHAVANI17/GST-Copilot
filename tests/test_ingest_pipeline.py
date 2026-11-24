"""Tests for Milestone 1.1 Ingestion Pipeline: Magic Sniffer & Multi-Record Splitters."""

import io
import json
import zipfile
from decimal import Decimal

from pypdf import PdfWriter

from gst_copilot.ingest.sniffer import sniff_bytes
from gst_copilot.ingest.splitter import (
    split_archive_files,
    split_csv,
    split_gstr2b_json,
    split_pdf_pages,
    split_xlsx,
)


def _make_dummy_pdf(num_pages: int = 2, boe: bool = False) -> bytes:
    """Helper to generate a valid minimal PDF in-memory using pypdf."""
    writer = PdfWriter()
    for _ in range(num_pages):
        writer.add_blank_page(width=72, height=72)
    buf = io.BytesIO()
    writer.write(buf)
    pdf_bytes = buf.getvalue()
    if boe:
        # Prepend or embed Bill of Entry marker
        pdf_bytes = b"%PDF-1.4\n% ICEGATE Bill of Entry Document\n" + pdf_bytes[9:]
    return pdf_bytes


def _make_dummy_xlsx() -> bytes:
    """Helper to build a valid minimal OpenXML .xlsx archive in-memory."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("[Content_Types].xml", b"<Types><Default Extension='xml'/></Types>")
        zf.writestr(
            "xl/sharedStrings.xml",
            b'<?xml version="1.0" encoding="UTF-8"?>'
            b'<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            b"<si><t>Supplier GSTIN</t></si>"
            b"<si><t>Invoice No</t></si>"
            b"<si><t>Taxable Value</t></si>"
            b"<si><t>IGST</t></si>"
            b"<si><t>27AAAAA0000A1Z5</t></si>"
            b"<si><t>INV-9001</t></si>"
            b"</sst>",
        )
        sheet_xml = (
            b'<?xml version="1.0" encoding="UTF-8"?>'
            b'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            b"<sheetData>"
            b'<row r="1">'
            b'<c r="A1" t="s"><v>0</v></c>'
            b'<c r="B1" t="s"><v>1</v></c>'
            b'<c r="C1" t="s"><v>2</v></c>'
            b'<c r="D1" t="s"><v>3</v></c>'
            b"</row>"
            b'<row r="2">'
            b'<c r="A2" t="s"><v>4</v></c>'
            b'<c r="B2" t="s"><v>5</v></c>'
            b'<c r="C2"><v>50000.00</v></c>'
            b'<c r="D2"><v>9000.00</v></c>'
            b"</row>"
            b"</sheetData></worksheet>"
        )
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)
    return buf.getvalue()


# ============================================================================
# 1. Magic Sniffer Tests
# ============================================================================


def test_sniff_empty_content() -> None:
    res = sniff_bytes(b"")
    assert not res.is_valid
    assert res.error_message == "File content is empty"


def test_sniff_pdf_tax_invoice() -> None:
    pdf_bytes = _make_dummy_pdf(num_pages=1, boe=False)
    res = sniff_bytes(pdf_bytes)
    assert res.is_valid
    assert res.mime_type == "application/pdf"
    assert res.file_format == "PDF"
    assert res.doc_category_guess == "TAX_INVOICE"


def test_sniff_pdf_bill_of_entry() -> None:
    pdf_bytes = _make_dummy_pdf(num_pages=1, boe=True)
    res = sniff_bytes(pdf_bytes)
    assert res.is_valid
    assert res.mime_type == "application/pdf"
    assert res.doc_category_guess == "BILL_OF_ENTRY"


def test_sniff_xlsx() -> None:
    xlsx_bytes = _make_dummy_xlsx()
    res = sniff_bytes(xlsx_bytes)
    assert res.is_valid
    assert res.mime_type == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    assert res.file_format == "XLSX"
    assert res.doc_category_guess == "PURCHASE_REGISTER"
    assert not res.is_archive


def test_sniff_raw_zip() -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("test.txt", b"plain text")
    zip_bytes = buf.getvalue()
    res = sniff_bytes(zip_bytes)
    assert res.is_valid
    assert res.mime_type == "application/zip"
    assert res.file_format == "ZIP"
    assert res.is_archive


def test_sniff_images() -> None:
    jpeg_bytes = b"\xff\xd8\xff\xe0\x00\x10JFIF" + b"\x00" * 20
    res_jpeg = sniff_bytes(jpeg_bytes)
    assert res_jpeg.is_valid
    assert res_jpeg.mime_type == "image/jpeg"

    png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 20
    res_png = sniff_bytes(png_bytes)
    assert res_png.is_valid
    assert res_png.mime_type == "image/png"


def test_sniff_binary_masquerading_as_text() -> None:
    # Contains null byte in header
    fake_csv = b"supplier_gstin,invoice_no\x00\x01\x02,taxable"
    res = sniff_bytes(fake_csv)
    assert not res.is_valid
    assert "null bytes" in (res.error_message or "")


def test_sniff_gstr2b_json() -> None:
    payload = json.dumps({"data": {"b2b": [{"ctin": "27AAAAA0000A1Z5"}]}}).encode("utf-8")
    res = sniff_bytes(payload)
    assert res.is_valid
    assert res.mime_type == "application/json"
    assert res.file_format == "JSON"
    assert res.doc_category_guess == "GSTR2B"


# ============================================================================
# 2. Splitter Tests
# ============================================================================


def test_split_csv_purchase_register() -> None:
    csv_content = (
        "Supplier GSTIN,Invoice Number,Invoice Date,Taxable Value,CGST,SGST,IGST,Doc Type\n"
        "27AAAAA0000A1Z5,INV-101,2024-01-15,100000.00,9000.00,9000.00,,TAX_INVOICE\n"
        "29BBBBB1111B1Z2,CRN-501,2024-01-18,20000.00,,,3600.00,CREDIT NOTE\n"
    )
    records = split_csv(csv_content)
    assert len(records) == 2

    # First record
    r1 = records[0]
    assert r1.record_index == 1
    assert r1.doc_category == "TAX_INVOICE"
    assert r1.supplier_gstin == "27AAAAA0000A1Z5"
    assert r1.invoice_number == "INV-101"
    assert r1.taxable_value == Decimal("100000.00")
    assert r1.cgst == Decimal("9000.00")
    assert r1.sgst == Decimal("9000.00")
    assert r1.igst is None  # Zero default avoided: empty column is None

    # Second record (Credit Note)
    r2 = records[1]
    assert r2.record_index == 2
    assert r2.doc_category == "CREDIT_NOTE"
    assert r2.supplier_gstin == "29BBBBB1111B1Z2"
    assert r2.invoice_number == "CRN-501"
    assert r2.igst == Decimal("3600.00")
    assert r2.cgst is None


def test_split_xlsx_purchase_register() -> None:
    xlsx_bytes = _make_dummy_xlsx()
    records = split_xlsx(xlsx_bytes)
    assert len(records) == 1
    r = records[0]
    assert r.supplier_gstin == "27AAAAA0000A1Z5"
    assert r.invoice_number == "INV-9001"
    assert r.taxable_value == Decimal("50000.00")
    assert r.igst == Decimal("9000.00")


def test_split_gstr2b_json() -> None:
    payload = {
        "data": {
            "b2b": [
                {
                    "ctin": "06AAAAA9999A1Z1",
                    "inv": [
                        {
                            "inum": "INV-2024-001",
                            "idt": "10-01-2024",
                            "val": 118000.00,
                            "pos": "06",
                            "items": [
                                {
                                    "itm_det": {
                                        "txval": 100000.00,
                                        "camt": 9000.00,
                                        "samt": 9000.00,
                                        "iamt": 0.00,
                                        "csamt": 0.00,
                                    }
                                }
                            ],
                        }
                    ],
                }
            ],
            "cdnr": [
                {
                    "ctin": "06AAAAA9999A1Z1",
                    "nt": [
                        {
                            "nt_num": "CRN-2024-001",
                            "nt_dt": "15-01-2024",
                            "ntty": "C",
                            "val": 11800.00,
                            "items": [
                                {
                                    "itm_det": {
                                        "txval": 10000.00,
                                        "camt": 900.00,
                                        "samt": 900.00,
                                        "iamt": 0.00,
                                        "csamt": 0.00,
                                    }
                                }
                            ],
                        }
                    ],
                }
            ],
        }
    }
    records = split_gstr2b_json(json.dumps(payload))
    assert len(records) == 2

    # B2B invoice
    inv = records[0]
    assert inv.doc_category == "TAX_INVOICE"
    assert inv.supplier_gstin == "06AAAAA9999A1Z1"
    assert inv.invoice_number == "INV-2024-001"
    assert inv.taxable_value == Decimal("100000.00")
    assert inv.cgst == Decimal("9000.00")
    assert inv.sgst == Decimal("9000.00")
    assert inv.invoice_total == Decimal("118000.00")

    # CDNR Credit note
    note = records[1]
    assert note.doc_category == "CREDIT_NOTE"
    assert note.supplier_gstin == "06AAAAA9999A1Z1"
    assert note.invoice_number == "CRN-2024-001"
    assert note.taxable_value == Decimal("10000.00")
    assert note.cgst == Decimal("900.00")
    assert note.sgst == Decimal("900.00")
    assert note.invoice_total == Decimal("11800.00")


def test_split_pdf_pages() -> None:
    pdf_bytes = _make_dummy_pdf(num_pages=3)
    slices = split_pdf_pages(pdf_bytes, pages_per_split=1)
    assert len(slices) == 3
    assert slices[0][0] == 1 and slices[0][1] == 1
    assert slices[1][0] == 2 and slices[1][1] == 2
    assert slices[2][0] == 3 and slices[2][1] == 3
    assert slices[0][2].startswith(b"%PDF-")


def test_split_archive_files() -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("invoices/inv1.csv", b"supplier_gstin,invoice_no,taxable\n27AAA,INV-1,100\n")
        zf.writestr("invoices/inv2.csv", b"supplier_gstin,invoice_no,taxable\n27BBB,INV-2,200\n")
    zip_bytes = buf.getvalue()

    extracted = split_archive_files(zip_bytes)
    assert len(extracted) == 2
    paths = [item[0] for item in extracted]
    assert "invoices/inv1.csv" in paths
    assert "invoices/inv2.csv" in paths
    assert extracted[0][2].file_format == "CSV"
