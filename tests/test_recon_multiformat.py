"""Unit and integration tests for Multi-Format Ingestion (JSON and Excel).

Verifies:
- Robust date parsing across ISO, Indian (DD-MM-YYYY), and Excel serial numbers.
- Official GST Portal GSTR-2B JSON ingestion (B2B, CDNR, IMPG).
- Excel (.xlsx) purchase register ingestion with fuzzy header mapping.
- Auto-detection dispatch in parse_financial_upload.
- Multi-format /reconcile API integration (Excel Books + JSON GSTR-2B).
"""

import io
import json
from datetime import date
from decimal import Decimal

import pytest
import xlsxwriter
from httpx import ASGITransport, AsyncClient

from gst_copilot.api.main import create_app
from gst_copilot.recon.parsers import (
    _parse_date,
    parse_excel_purchase_register,
    parse_financial_upload,
    parse_gstr2b_json,
)


def _make_sample_excel_register() -> bytes:
    """Helper to generate a genuine in-memory .xlsx purchase register using xlsxwriter."""
    buf = io.BytesIO()
    wb = xlsxwriter.Workbook(buf)
    ws = wb.add_worksheet("Purchase Register")

    headers = [
        "Vendor GSTIN",
        "Party Name",
        "Bill No",
        "Bill Date",
        "Taxable Amount",
        "CGST Amount",
        "SGST Amount",
        "IGST Amount",
        "Cess Amount",
    ]
    for col_idx, h in enumerate(headers):
        ws.write(0, col_idx, h)

    rows = [
        [
            "27AAAAA0000A1Z5",
            "Supplier Alpha Corp",
            "INV-2024-101",
            "2024-06-15",
            10000.00,
            900.00,
            900.00,
            0.00,
            0.00,
        ],
        [
            "29BBBBB2222B1Z3",
            "Supplier Beta Ltd",
            "INV-2024-102",
            "18-06-2024",
            20000.00,
            0.00,
            0.00,
            3600.00,
            0.00,
        ],
        [
            "27CCCCCC3333C1Z1",
            "Supplier Gamma Enterprise",
            "INV-2024-103",
            "2024/06/20",
            5000.00,
            250.00,
            250.00,
            0.00,
            100.00,
        ],
    ]
    for row_idx, r in enumerate(rows, start=1):
        for col_idx, val in enumerate(r):
            ws.write(row_idx, col_idx, val)

    wb.close()
    buf.seek(0)
    return buf.getvalue()


def _make_sample_gstr2b_json() -> bytes:
    """Helper to generate official GST Portal GSTR-2B JSON bytes."""
    payload = {
        "gstin": "27ABCDE1234F1Z5",
        "fp": "062024",
        "data": {
            "b2b": [
                {
                    "ctin": "27AAAAA0000A1Z5",
                    "trdnm": "Supplier Alpha Corp",
                    "inv": [
                        {
                            "inum": "INV-2024-101",
                            "idt": "15-06-2024",
                            "val": 11800.00,
                            "pos": "27",
                            "rchrg": "N",
                            "inv_typ": "R",
                            "itcavl": "Y",
                            "itms": [
                                {
                                    "num": 1,
                                    "txval": 10000.00,
                                    "rt": 18.0,
                                    "iamt": 0.00,
                                    "camt": 900.00,
                                    "samt": 900.00,
                                    "csamt": 0.00,
                                }
                            ],
                        }
                    ],
                },
                {
                    "ctin": "29BBBBB2222B1Z3",
                    "trdnm": "Supplier Beta Ltd",
                    "inv": [
                        {
                            "inum": "INV-2024-102",
                            "idt": "18-06-2024",
                            "val": 23600.00,
                            "pos": "27",
                            "rchrg": "N",
                            "inv_typ": "R",
                            "itcavl": "N",
                            "rsn": "SECTION_16_4_CUTOFF",
                            "itms": [
                                {
                                    "num": 1,
                                    "txval": 20000.00,
                                    "rt": 18.0,
                                    "iamt": 3600.00,
                                    "camt": 0.00,
                                    "samt": 0.00,
                                    "csamt": 0.00,
                                }
                            ],
                        }
                    ],
                },
            ],
            "cdnr": [
                {
                    "ctin": "27AAAAA0000A1Z5",
                    "trdnm": "Supplier Alpha Corp",
                    "nt": [
                        {
                            "nt_num": "CN-2024-001",
                            "nt_dt": "22-06-2024",
                            "typ": "C",
                            "val": 118.00,
                            "itcavl": "Y",
                            "itms": [
                                {
                                    "num": 1,
                                    "txval": 100.00,
                                    "rt": 18.0,
                                    "iamt": 0.00,
                                    "camt": 9.00,
                                    "samt": 9.00,
                                    "csamt": 0.00,
                                }
                            ],
                        }
                    ],
                }
            ],
            "impg": [
                {
                    "port_cd": "INNSA1",
                    "boe_num": "7654321",
                    "boe_dt": "10-06-2024",
                    "txval": 500000.00,
                    "iamt": 90000.00,
                    "csamt": 0.00,
                    "itcavl": "Y",
                }
            ],
        },
    }
    return json.dumps(payload).encode("utf-8")


# ============================================================================
# 1. Date Parsing Invariants
# ============================================================================


def test_parse_date_formats() -> None:
    # ISO format
    assert _parse_date("2024-06-15") == date(2024, 6, 15)
    # Indian hyphen & slash formats
    assert _parse_date("15-06-2024") == date(2024, 6, 15)
    assert _parse_date("15/06/2024") == date(2024, 6, 15)
    # Slash ISO
    assert _parse_date("2024/06/15") == date(2024, 6, 15)
    # Excel serial number (45458 = 2024-06-15)
    assert _parse_date(45458) == date(2024, 6, 15)

    with pytest.raises(ValueError, match="Cannot parse"):
        _parse_date("invalid-date-string")


# ============================================================================
# 2. GSTR-2B Official JSON Ingestion Tests
# ============================================================================


def test_parse_gstr2b_json() -> None:
    json_bytes = _make_sample_gstr2b_json()
    invoices, unused = parse_gstr2b_json(json_bytes, "gstr2b_test.json")

    assert unused == []
    # 2 B2B + 1 CDNR + 1 IMPG = 4 items
    assert len(invoices) == 4

    b2b_inv1 = invoices[0]
    assert b2b_inv1.source == "gstr2b"
    assert b2b_inv1.supplier_gstin == "27AAAAA0000A1Z5"
    assert b2b_inv1.invoice_no == "INV-2024-101"
    assert b2b_inv1.invoice_date == date(2024, 6, 15)
    assert b2b_inv1.taxable_value == Decimal("10000.00")
    assert b2b_inv1.cgst == Decimal("900.00")
    assert b2b_inv1.sgst == Decimal("900.00")
    assert b2b_inv1.total_tax == Decimal("1800.00")
    assert b2b_inv1.itc_available is True
    assert b2b_inv1.extra["gstr2b_section"] == "B2B"

    # Ineligible B2B invoice
    b2b_inv2 = invoices[1]
    assert b2b_inv2.invoice_no == "INV-2024-102"
    assert b2b_inv2.itc_available is False
    assert b2b_inv2.extra["itc_reason"] == "SECTION_16_4_CUTOFF"

    # Credit Note
    cdn_inv = invoices[2]
    assert cdn_inv.invoice_no == "CN-2024-001"
    assert cdn_inv.taxable_value == Decimal("100.00")
    assert cdn_inv.extra["gstr2b_section"] == "CDNR"

    # ICEGATE BoE Import
    impg_inv = invoices[3]
    assert impg_inv.invoice_no == "INNSA1-7654321"
    assert impg_inv.supplier_gstin == "CUSTOMS_IMPORT"
    assert impg_inv.taxable_value == Decimal("500000.00")
    assert impg_inv.igst == Decimal("90000.00")
    assert impg_inv.extra["gstr2b_section"] == "IMPG"


# ============================================================================
# 3. Excel Purchase Register Ingestion Tests
# ============================================================================


def test_parse_excel_purchase_register() -> None:
    xlsx_bytes = _make_sample_excel_register()
    invoices, unused = parse_excel_purchase_register(xlsx_bytes, "books", "books.xlsx")

    assert len(invoices) == 3

    row1 = invoices[0]
    assert row1.source == "books"
    assert row1.supplier_gstin == "27AAAAA0000A1Z5"
    assert row1.invoice_no == "INV-2024-101"
    assert row1.invoice_date == date(2024, 6, 15)
    assert row1.taxable_value == Decimal("10000.00")
    assert row1.cgst == Decimal("900.00")
    assert row1.sgst == Decimal("900.00")
    assert row1.total_tax == Decimal("1800.00")

    row2 = invoices[1]
    assert row2.supplier_gstin == "29BBBBB2222B1Z3"
    assert row2.invoice_no == "INV-2024-102"
    assert row2.invoice_date == date(2024, 6, 18)
    assert row2.igst == Decimal("3600.00")

    row3 = invoices[2]
    assert row3.invoice_no == "INV-2024-103"
    assert row3.cess == Decimal("100.00")


# ============================================================================
# 4. Dispatcher Auto-Detection Tests
# ============================================================================


def test_parse_financial_upload_dispatch() -> None:
    # 1. JSON
    json_bytes = _make_sample_gstr2b_json()
    invoices_json, _ = parse_financial_upload(json_bytes, "test_file.json", "gstr2b")
    assert len(invoices_json) == 4

    # 2. Excel
    xlsx_bytes = _make_sample_excel_register()
    invoices_xlsx, _ = parse_financial_upload(xlsx_bytes, "test_file.xlsx", "books")
    assert len(invoices_xlsx) == 3

    # 3. CSV
    csv_text = (
        "row_id,supplier_gstin,supplier_name,invoice_no,invoice_date,taxable_value,igst,cgst,sgst,books_period\n"
        "R001,27AAAAA0000A1Z5,Vendor,INV-01,2024-06-15,1000.00,0.00,90.00,90.00,2024-06\n"
    )
    invoices_csv, _ = parse_financial_upload(csv_text.encode("utf-8"), "test.csv", "books")
    assert len(invoices_csv) == 1
    assert invoices_csv[0].invoice_no == "INV-01"


# ============================================================================
# 5. Multi-Format REST API Reconcile Integration Test
# ============================================================================


@pytest.mark.asyncio
async def test_reconcile_api_mixed_excel_and_json() -> None:
    """End-to-end integration: Upload Excel Books + Official GSTR-2B JSON to /reconcile."""
    app = create_app()
    books_bytes = _make_sample_excel_register()
    gstr2b_bytes = _make_sample_gstr2b_json()

    xlsx_mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    files = {
        "purchase_register": ("purchase_register.xlsx", books_bytes, xlsx_mime),
        "gstr2b": ("gstr2b.json", gstr2b_bytes, "application/json"),
    }

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.post("/reconcile", files=files)
        assert resp.status_code == 200

        data = resp.json()
        assert data["books_rows"] == 3
        assert data["gstr2b_rows"] == 4
        assert "matched" in data["summary"]
        assert data["draft_3b"] is not None
        assert "a5_all_other_itc" in data["draft_3b"]

        # GSTR-3B Table 4 section-aware segregation per CBIC Circular 170:
        # 1. IMPG (Customs Bill of Entry import) must be segregated into 4(A)(1), NOT 4(A)(5)
        assert data["draft_3b"]["a1_import_goods"] is not None
        assert data["draft_3b"]["a1_import_goods"]["tax"]["igst"] == "90000.00"
        assert data["draft_3b"]["a1_import_goods"]["invoice_refs"] == ["IMPG_0004"]

        # 2. Since IMPG was not yet recorded in books, it is temporarily reversed in 4(B)(2)
        assert "IMPG_0004" in data["draft_3b"]["b2_temporary_reversals"]["invoice_refs"]

        # 3. Deterministic confidence scoring on results
        for res in data["results"]:
            assert "confidence" in res
            assert float(res["confidence"]) >= 0.0


# ============================================================================
# 6. Advanced Reconciliation Invariants (Credit Notes & Date Tolerance)
# ============================================================================


def test_reconcile_negative_credit_notes() -> None:
    """ERP purchase registers often store credit notes as negative amounts (-100.00),
    whereas GSTR-2B CDNR stores magnitudes (+100.00). Reconcile engine must match them.
    """
    from gst_copilot.recon.matcher import reconcile
    from gst_copilot.recon.models import Invoice

    book_cdn = Invoice(
        row_id="B_CN_01",
        source="books",
        supplier_gstin="27AAAAA0000A1Z5",
        supplier_name="Vendor",
        invoice_no="CN-2024-001",
        invoice_date=date(2024, 6, 20),
        taxable_value=Decimal("-1000.00"),
        cgst=Decimal("-90.00"),
        sgst=Decimal("-90.00"),
        period="2024-06",
    )
    gstr2b_cdn = Invoice(
        row_id="G_CN_01",
        source="gstr2b",
        supplier_gstin="27AAAAA0000A1Z5",
        supplier_name="Vendor",
        invoice_no="CN-2024-001",
        invoice_date=date(2024, 6, 20),
        taxable_value=Decimal("1000.00"),
        cgst=Decimal("90.00"),
        sgst=Decimal("90.00"),
        period="2024-06",
        extra={"gstr2b_section": "CDNR", "note_type": "C"},
    )

    results = reconcile([book_cdn], [gstr2b_cdn])
    assert len(results) == 1
    res = results[0]
    assert res.books_id == "B_CN_01"
    assert res.gstr2b_id == "G_CN_01"
    assert res.label == "matched"
    assert res.confidence == Decimal("1.0000")


def test_reconcile_date_tolerance_gstin_typo() -> None:
    """Pass 4 matches GSTIN typos within date window tolerance (ERP booking date jitter)."""
    from gst_copilot.recon.matcher import reconcile
    from gst_copilot.recon.models import Invoice

    # Vendor invoice raised on 2024-06-10 with valid GSTIN 27AAAAA0000A1Z5
    gstr2b_inv = Invoice(
        row_id="G_01",
        source="gstr2b",
        supplier_gstin="27AAAAA0000A1Z5",
        supplier_name="Vendor Alpha",
        invoice_no="INV-1001",
        invoice_date=date(2024, 6, 10),
        taxable_value=Decimal("5000.00"),
        igst=Decimal("900.00"),
        period="2024-06",
    )
    # Books entered on 2024-06-15 (5 days later) with 1-char typo in GSTIN ('27AAAAA0000A1Y5')
    books_inv = Invoice(
        row_id="B_01",
        source="books",
        supplier_gstin="27AAAAA0000A1Y5",
        supplier_name="Vendor Alpha",
        invoice_no="INV-1001",
        invoice_date=date(2024, 6, 15),
        taxable_value=Decimal("5000.00"),
        igst=Decimal("900.00"),
        period="2024-06",
    )

    # 1. With default date_tolerance_days=30: successfully matches as gstin_typo
    results_tol = reconcile([books_inv], [gstr2b_inv], date_tolerance_days=30)
    assert len(results_tol) == 1
    assert results_tol[0].label == "gstin_typo"
    assert results_tol[0].confidence == Decimal("0.8500")

    # 2. With date_tolerance_days=0 (strict exact date): fails to match typo, falls to missing
    results_strict = reconcile([books_inv], [gstr2b_inv], date_tolerance_days=0)
    assert len(results_strict) == 2
    labels = {r.label for r in results_strict}
    assert labels == {"missing_in_2b", "missing_in_books"}
