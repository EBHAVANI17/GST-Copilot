"""M9: GSTR-1 tables and GSTR-3B 3.1/3.2 drafted from a sales register (ADR 0033)."""

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from gst_copilot.api.main import app
from gst_copilot.returns.outward import b2cl_limit_on, compile_outward, rate_of
from gst_copilot.returns.sales import parse_sales

SAMPLE = (Path(__file__).parent / "fixtures" / "sales_register_sample.csv").read_text()


@pytest.fixture(scope="module")
def draft():
    return compile_outward(parse_sales(SAMPLE), "29")


def test_parse_reads_every_row():
    lines = parse_sales(SAMPLE)
    assert len(lines) == 14
    assert lines[0].taxable_value == Decimal("100000.00")
    assert lines[10].doc_type == "credit_note" and lines[10].sign == -1
    assert lines[9].cancelled and lines[13].reverse_charge


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("doc_no,doc_date,place_of_supply\nA,2026-01-01,29\n", "missing columns"),
        ("doc_no,doc_date,place_of_supply,taxable_value\nA,01/01/2026,29,1\n", "YYYY-MM-DD"),
        ("doc_no,doc_date,place_of_supply,taxable_value\nA,2026-01-01,KA,1\n", "state code"),
        ("doc_no,doc_date,place_of_supply,taxable_value\nA,2026-01-01,29,abc\n", "line 2"),
        (
            "doc_no,doc_date,place_of_supply,taxable_value,doc_type\nA,2026-01-01,29,1,x\n",
            "doc_type",
        ),
    ],
)
def test_parse_errors_name_the_line(text, message):
    with pytest.raises(ValueError, match=message):
        parse_sales(text)


def test_rate_from_tax_when_blank():
    (ln,) = parse_sales(
        "doc_no,doc_date,place_of_supply,taxable_value,igst\nA,2026-01-01,27,1000,180\n"
    )
    assert rate_of(ln) == Decimal("18")


def test_b2cl_limit_by_date():
    assert b2cl_limit_on(date(2024, 7, 31)) == Decimal("250000")
    assert b2cl_limit_on(date(2024, 8, 1)) == Decimal("100000")


def test_b2b_groups_lines_into_invoices(draft):
    nos = [d["doc_no"] for d in draft.b2b]
    assert nos == ["INV-001", "INV-002", "INV-007", "INV-011"]
    inv1 = draft.b2b[0]
    assert inv1["value"] == "123900.00"  # 105000 + 18900 tax
    assert inv1["rates"] == [
        {
            "rate": "18.00",
            "taxable_value": "105000.00",
            "igst": "0.00",
            "cgst": "9450.00",
            "sgst": "9450.00",
            "cess": "0.00",
        }
    ]
    assert draft.b2b[2]["invoice_type"] == "SEZ supplies with payment"
    assert draft.b2b[3]["reverse_charge"] is True


def test_b2cl_b2cs_and_exports(draft):
    assert [d["doc_no"] for d in draft.b2cl] == ["INV-003"]  # inter-state, over Rs 1 lakh
    assert [d["doc_no"] for d in draft.exports] == ["INV-006"]
    assert draft.exports[0]["export_type"] == "WOPAY"
    b2cs = {(r["place_of_supply"], r["rate"]): r for r in draft.b2cs}
    # INV-005 10000 less CN-003 2000 in Karnataka; INV-004 inter-state under the limit.
    assert b2cs[("29", "18.00")]["taxable_value"] == "8000.00"
    assert b2cs[("29", "18.00")]["cgst"] == "720.00"
    assert b2cs[("33", "18.00")]["taxable_value"] == "20000.00"
    assert b2cs[("33", "18.00")]["supply"] == "Inter-state"


def test_notes(draft):
    assert [d["doc_no"] for d in draft.cdnr] == ["CN-001"]
    # A note against a B2CL invoice goes to CDNUR; one against B2CS nets into B2CS.
    assert [(d["doc_no"], d["ur_type"]) for d in draft.cdnur] == [("CN-002", "B2CL")]


def test_nil_exempt(draft):
    assert draft.nil_exempt == [
        {
            "description": "Intra-state supplies to unregistered persons",
            "nil": "0.00",
            "exempt": "3000.00",
            "non_gst": "0.00",
        }
    ]


def test_hsn_split_and_credit_notes(draft):
    b2b = {(r["hsn"], r["rate"]): r for r in draft.hsn_b2b}
    assert b2b[("8473", "18.00")]["taxable_value"] == "4000.00"  # 5000 less CN-001 1000
    assert b2b[("8473", "18.00")]["quantity"] == "8.00"
    b2c = {(r["hsn"], r["rate"]): r for r in draft.hsn_b2c}
    assert b2c[("8471", "18.00")]["taxable_value"] == "100000.00"  # 150000 less CN-002
    assert b2c[("8471", "0.00")]["taxable_value"] == "400000.00"  # the export
    assert b2c[("0401", "0.00")]["taxable_value"] == "3000.00"


def test_document_summary_counts_cancelled(draft):
    inv = next(d for d in draft.documents if d["doc_type"] == "invoice")
    assert (inv["from"], inv["to"], inv["total"], inv["cancelled"]) == ("INV-001", "INV-011", 10, 1)
    assert any("INV-001..INV-011: 1 number(s) missing" in w for w in draft.warnings)


def test_gstr3b_table_3_1(draft):
    t = draft.table_3_1
    # 105000 + 50000 + 150000 + 20000 + 10000 - 1000 - 50000 - 2000; RCM excluded.
    assert t["a_outward_taxable"]["taxable_value"] == "282000.00"
    assert t["a_outward_taxable"]["igst"] == "30600.00"  # 9000 + 27000 + 3600 - 9000
    assert t["a_outward_taxable"]["cgst"] == "10080.00"  # 9450 + 900 - 90 - 180
    assert t["b_zero_rated"]["taxable_value"] == "480000.00"
    assert t["b_zero_rated"]["igst"] == "14400.00"
    assert t["c_nil_exempt"]["taxable_value"] == "3000.00"
    assert t["d_inward_reverse_charge"]["note"]


def test_gstr3b_table_3_2(draft):
    assert draft.table_3_2 == [
        {"place_of_supply": "33", "taxable_value": "120000.00", "igst": "21600.00"}
    ]


def test_warnings_flag_wrong_tax_type():
    text = (
        "doc_no,doc_date,place_of_supply,taxable_value,igst,cgst,sgst,hsn,recipient_gstin\n"
        "A1,2026-11-01,29,1000,180,0,0,1001,29AABCU9603R1ZM\n"
        "A2,2026-11-01,27,1000,0,90,90,1001,29AABCU9603R1ZM\n"
        "A3,2026-11-01,29,1000,0,90,80,,\n"
    )
    w = compile_outward(parse_sales(text), "29").warnings
    assert any("A1" in x and "IGST is charged" in x for x in w)
    assert any("A2" in x and "expected IGST" in x for x in w)
    assert any("A3" in x and "differ" in x for x in w)
    assert any("A3" in x and "no HSN" in x for x in w)


def test_limit_override_and_assumptions_unverified():
    d = compile_outward(parse_sales(SAMPLE), "29", Decimal("200000"))
    assert d.b2cl == [] and d.b2cl_limit == Decimal("200000")
    assert all(a["verified"] is False for a in d.assumptions)


def test_api(tmp_path):
    client = TestClient(app)
    files = {"sales_register": ("sales.csv", SAMPLE.encode(), "text/csv")}
    r = client.post("/returns/outward?supplier_state=29", files=files)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["counts"]["b2b"] == 4
    assert body["gstr3b"]["table_3_1"]["a_outward_taxable"]["taxable_value"] == "282000.00"
    assert body["disclaimer"].startswith("Draft")

    assert client.post("/returns/outward", files=files).status_code == 422  # no state
    bad = {"sales_register": ("s.csv", b"doc_no,doc_date\n", "text/csv")}
    r = client.post("/returns/outward?supplier_state=29", files=bad)
    assert r.status_code == 422 and "missing columns" in r.json()["detail"]
    t = client.get("/returns/sales-template")
    assert t.status_code == 200 and parse_sales(t.text)
