"""Phase 1B: statutory Table 4 behaviour through the REAL production path.

Every test here posts CSV bytes to POST /reconcile, so the chain exercised is
upload -> csvio.parse_invoices -> annotations validation -> Invoice -> matcher ->
compile_table4 -> JSON. None of these tests constructs Invoice(extra={...}), which
is precisely the shortcut that hid the original defect: the reversal branches
existed but no uploaded file could reach them.
"""

import csv
import io
from collections.abc import AsyncIterator
from decimal import Decimal
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from gst_copilot.api.main import create_app
from gst_copilot.recon.csvio import all_columns

SUPPLIER = "27AAPFU0939F1ZV"


@pytest.fixture
async def client() -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://t") as c:
        yield c


def _csv(source: str, rows: list[dict[str, Any]]) -> bytes:
    buf = io.StringIO(newline="")
    writer = csv.writer(buf, lineterminator="\n")
    columns = all_columns(source)  # type: ignore[arg-type]
    writer.writerow(columns)
    name_col = "supplier_name" if source == "books" else "trade_name"
    period_col = "books_period" if source == "books" else "return_period"
    for i, r in enumerate(rows, start=1):
        base = {
            "row_id": f"{'R' if source == 'books' else 'B'}{i:04d}",
            "supplier_gstin": SUPPLIER,
            name_col: "Alpha Tech",
            "invoice_no": "INV-1",
            "invoice_date": "2026-04-10",
            "taxable_value": "100000.00",
            "igst": "18000.00",
            "cgst": "0.00",
            "sgst": "0.00",
            "cess": "0.00",
            period_col: "2026-04",
        }
        if source == "gstr2b":
            base["itc_available"] = "Y"
        base.update({k: v for k, v in r.items()})
        writer.writerow([base.get(c, "") for c in columns])
    return buf.getvalue().encode("utf-8")


async def _post(
    client: AsyncClient,
    books: list[dict[str, Any]],
    twob: list[dict[str, Any]],
    query: str = "",
) -> Any:
    r = await client.post(
        f"/reconcile{query}",
        files={
            "purchase_register": ("books.csv", _csv("books", books), "text/csv"),
            "gstr2b": ("2b.csv", _csv("gstr2b", twob), "text/csv"),
        },
    )
    return r


def _t4(body: Any) -> Any:
    return body["draft_3b"]


def _total(row: Any) -> Decimal:
    return Decimal(row["tax"]["total"])


async def test_backward_compatible_csv_without_annotations(
    client: AsyncClient,
) -> None:
    """A legacy file with only the original columns still reconciles."""
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(
        ["row_id", "supplier_gstin", "supplier_name", "invoice_no", "invoice_date",
         "taxable_value", "igst", "cgst", "sgst", "books_period"]
    )  # fmt: skip
    w.writerow(
        ["R1", SUPPLIER, "Alpha", "INV-1", "2026-04-10", "100000", "18000", "0", "0", "2026-04"]
    )
    r = await client.post(
        "/reconcile",
        files={
            "purchase_register": ("legacy.csv", buf.getvalue().encode(), "text/csv"),
            "gstr2b": ("2b.csv", _csv("gstr2b", [{}]), "text/csv"),
        },
    )
    assert r.status_code == 200, r.text
    assert _total(_t4(r.json())["a5_all_other_itc"]) == Decimal("18000.00")


async def test_section_17_5_blocked_credit_reverses_permanently(client: AsyncClient) -> None:
    r = await _post(client, [{"blocked_section": "17(5)"}], [{}])
    assert r.status_code == 200, r.text
    t4 = _t4(r.json())
    assert _total(t4["a5_all_other_itc"]) == Decimal("18000.00")
    assert _total(t4["b1_permanent_reversals"]) == Decimal("18000.00")
    assert _total(t4["c_net_itc"]) == Decimal("0.00")


async def test_blocked_flag_alone_also_reverses(client: AsyncClient) -> None:
    r = await _post(client, [{"blocked": "Y"}], [{}])
    assert r.status_code == 200, r.text
    assert _total(_t4(r.json())["b1_permanent_reversals"]) == Decimal("18000.00")


async def test_rule_37_full_reversal_is_temporary(client: AsyncClient) -> None:
    r = await _post(client, [{"reversal_rule": "37"}], [{}])
    assert r.status_code == 200, r.text
    t4 = _t4(r.json())
    assert _total(t4["b2_temporary_reversals"]) == Decimal("18000.00")
    assert _total(t4["b1_permanent_reversals"]) == Decimal("0.00")
    assert _total(t4["c_net_itc"]) == Decimal("0.00")


async def test_rule_37_proportionate_reversal_amount(client: AsyncClient) -> None:
    r = await _post(client, [{"reversal_rule": "37", "reversal_amount": "4500.00"}], [{}])
    assert r.status_code == 200, r.text
    t4 = _t4(r.json())
    assert _total(t4["b2_temporary_reversals"]) == Decimal("4500.00")
    assert _total(t4["c_net_itc"]) == Decimal("13500.00")


async def test_reversal_amount_splits_odd_paise_without_losing_any(client: AsyncClient) -> None:
    """100.01 across CGST+SGST must not create a sub-paise 50.005 head."""
    books = [{
        "igst": "0.00", "cgst": "9000.00", "sgst": "9000.00",
        "reversal_rule": "37", "reversal_amount": "100.01",
    }]  # fmt: skip
    twob = [{"igst": "0.00", "cgst": "9000.00", "sgst": "9000.00"}]
    r = await _post(client, books, twob)
    assert r.status_code == 200, r.text
    tax = _t4(r.json())["b2_temporary_reversals"]["tax"]
    cgst, sgst = Decimal(tax["cgst"]), Decimal(tax["sgst"])
    assert cgst + sgst == Decimal("100.01")
    assert cgst == cgst.quantize(Decimal("0.01"))
    assert sgst == sgst.quantize(Decimal("0.01"))


async def test_rule_37_reclaim_on_payment(client: AsyncClient) -> None:
    """A reclaim row absent from 2B is availed in 4(A)(5) and tracked in 4(D)(1)."""
    r = await _post(client, [{"invoice_no": "INV-RECLAIM", "reclaim_rule": "37"}], [])
    assert r.status_code == 200, r.text
    t4 = _t4(r.json())
    assert _total(t4["a5_all_other_itc"]) == Decimal("18000.00")
    assert _total(t4["d1_reclaimed"]) == Decimal("18000.00")


async def test_goods_in_transit_missing_from_books(client: AsyncClient) -> None:
    r = await _post(client, [], [{"invoice_no": "INV-TRANSIT"}])
    assert r.status_code == 200, r.text
    t4 = _t4(r.json())
    assert _total(t4["a5_all_other_itc"]) == Decimal("18000.00")
    assert _total(t4["b2_temporary_reversals"]) == Decimal("18000.00")
    assert _total(t4["c_net_itc"]) == Decimal("0.00")


async def test_commercial_dispute_is_held_not_reversed(client: AsyncClient) -> None:
    r = await _post(client, [{"disputed": "Y", "dispute_reason": "commercial_dispute"}], [{}])
    assert r.status_code == 200, r.text
    t4 = _t4(r.json())
    assert _total(t4["pending_review"]) == Decimal("18000.00")
    assert _total(t4["a5_all_other_itc"]) == Decimal("0.00")
    assert _total(t4["b2_temporary_reversals"]) == Decimal("0.00")


async def test_goods_not_received_dispute_reverses_under_16_2_b(client: AsyncClient) -> None:
    r = await _post(client, [{"disputed": "Y", "dispute_reason": "goods_not_received"}], [{}])
    assert r.status_code == 200, r.text
    t4 = _t4(r.json())
    assert _total(t4["a5_all_other_itc"]) == Decimal("18000.00")
    assert _total(t4["b2_temporary_reversals"]) == Decimal("18000.00")


async def test_elected_reversal_of_disputed_invoice(client: AsyncClient) -> None:
    r = await _post(
        client,
        [
            {
                "disputed": "Y",
                "dispute_reason": "commercial_dispute",
                "statutory_treatment": "reverse_4b2",
            }
        ],
        [{}],
    )
    assert r.status_code == 200, r.text
    t4 = _t4(r.json())
    assert _total(t4["b2_temporary_reversals"]) == Decimal("18000.00")
    assert _total(t4["pending_review"]) == Decimal("18000.00")


async def test_place_of_supply_restriction_is_ineligible(client: AsyncClient) -> None:
    books = [{"igst": "0.00", "cgst": "9000.00", "sgst": "9000.00"}]
    twob = [{"igst": "18000.00", "cgst": "0.00", "sgst": "0.00", "pos_restricted": "Y"}]
    r = await _post(client, books, twob)
    assert r.status_code == 200, r.text
    assert r.json()["summary"].get("tax_type") == 1
    t4 = _t4(r.json())
    assert _total(t4["d2_ineligible"]) == Decimal("18000.00")
    assert _total(t4["a5_all_other_itc"]) == Decimal("0.00")


async def test_tax_head_reason_pos_restriction_from_books(client: AsyncClient) -> None:
    books = [
        {"igst": "0.00", "cgst": "9000.00", "sgst": "9000.00", "tax_head_reason": "pos_restriction"}
    ]
    twob = [{"igst": "18000.00", "cgst": "0.00", "sgst": "0.00"}]
    r = await _post(client, books, twob)
    assert r.status_code == 200, r.text
    assert _total(_t4(r.json())["d2_ineligible"]) == Decimal("18000.00")


async def test_section_77_election_reverses_through_4b2(client: AsyncClient) -> None:
    books = [
        {"igst": "0.00", "cgst": "9000.00", "sgst": "9000.00", "tax_head_action": "reverse_4b2"}
    ]
    twob = [{"igst": "18000.00", "cgst": "0.00", "sgst": "0.00"}]
    r = await _post(client, books, twob)
    assert r.status_code == 200, r.text
    t4 = _t4(r.json())
    assert _total(t4["a5_all_other_itc"]) == Decimal("18000.00")
    assert _total(t4["b2_temporary_reversals"]) == Decimal("18000.00")


async def test_unresolved_tax_head_mismatch_is_held_for_review(client: AsyncClient) -> None:
    books = [{"igst": "0.00", "cgst": "9000.00", "sgst": "9000.00"}]
    twob = [{"igst": "18000.00", "cgst": "0.00", "sgst": "0.00"}]
    r = await _post(client, books, twob)
    assert r.status_code == 200, r.text
    t4 = _t4(r.json())
    assert _total(t4["pending_review"]) == Decimal("18000.00")
    assert _total(t4["a5_all_other_itc"]) == Decimal("0.00")


async def test_cess_flows_through_every_head(client: AsyncClient) -> None:
    row = {"igst": "18000.00", "cess": "1000.00"}
    r = await _post(client, [row], [row])
    assert r.status_code == 200, r.text
    tax = _t4(r.json())["a5_all_other_itc"]["tax"]
    assert Decimal(tax["cess"]) == Decimal("1000.00")
    assert Decimal(tax["total"]) == Decimal("19000.00")


async def test_cess_is_reversed_with_blocked_credit(client: AsyncClient) -> None:
    row = {"igst": "18000.00", "cess": "1000.00"}
    r = await _post(client, [{**row, "blocked_section": "17(5)"}], [row])
    assert r.status_code == 200, r.text
    t4 = _t4(r.json())
    assert Decimal(t4["b1_permanent_reversals"]["tax"]["cess"]) == Decimal("1000.00")
    assert _total(t4["c_net_itc"]) == Decimal("0.00")


async def test_cess_included_in_proportionate_reversal(client: AsyncClient) -> None:
    row = {"igst": "9000.00", "cess": "1000.00"}
    r = await _post(client, [{**row, "reversal_rule": "37", "reversal_amount": "5000.00"}], [row])
    assert r.status_code == 200, r.text
    tax = _t4(r.json())["b2_temporary_reversals"]["tax"]
    assert Decimal(tax["cess"]) > 0
    assert Decimal(tax["igst"]) + Decimal(tax["cess"]) == Decimal("5000.00")


async def test_section_170_rounding_appears_at_the_return_boundary(client: AsyncClient) -> None:
    row = {"igst": "18000.50"}
    r = await _post(client, [row], [row])
    assert r.status_code == 200, r.text
    a5 = _t4(r.json())["a5_all_other_itc"]
    assert Decimal(a5["tax"]["igst"]) == Decimal("18000.50")  # exact paise retained
    assert Decimal(a5["tax_rupees"]["igst"]) == Decimal("18001")  # s.170 nearest rupee


async def test_section_170_rounds_down_below_fifty_paise(client: AsyncClient) -> None:
    row = {"igst": "18000.49"}
    r = await _post(client, [row], [row])
    assert r.status_code == 200, r.text
    a5 = _t4(r.json())["a5_all_other_itc"]
    assert Decimal(a5["tax_rupees"]["igst"]) == Decimal("18000")


async def test_section_16_2_ba_restriction_is_reported_separately(client: AsyncClient) -> None:
    r = await _post(client, [{}], [{"itc_restricted": "Y"}])
    assert r.status_code == 200, r.text
    t4 = _t4(r.json())
    assert _total(t4["d2_ineligible"]) == Decimal("18000.00")
    assert _total(t4["a5_all_other_itc"]) == Decimal("0.00")
    bases = [x["basis"] for x in t4["restrictions"]]
    assert bases == ["s.16(2)(ba)"]


async def test_section_16_4_time_bar_moves_credit_to_ineligible(client: AsyncClient) -> None:
    row = {"invoice_date": "2024-05-10", "books_period": "2024-05", "return_period": "2024-05"}
    r = await _post(
        client,
        [{**row, "annual_return_status": "not_filed"}],
        [row],
        "?claim_date=2025-12-20",
    )
    assert r.status_code == 200, r.text
    t4 = _t4(r.json())
    # FY 2024-25 -> deadline 2025-11-30; claiming 2025-12-20 is late.
    assert _total(t4["d2_ineligible"]) == Decimal("18000.00")
    assert _total(t4["a5_all_other_itc"]) == Decimal("0.00")
    assert t4["restrictions"][0]["basis"] == "s.16(4)"
    assert "2025-11-30" in t4["restrictions"][0]["detail"]


async def test_section_16_4_within_time_keeps_credit(client: AsyncClient) -> None:
    row = {"invoice_date": "2024-05-10", "books_period": "2024-05", "return_period": "2024-05"}
    r = await _post(
        client, [{**row, "annual_return_status": "not_filed"}], [row], "?claim_date=2025-06-20"
    )
    assert r.status_code == 200, r.text
    t4 = _t4(r.json())
    assert _total(t4["a5_all_other_itc"]) == Decimal("18000.00")
    assert t4["restrictions"] == []


async def test_section_16_4_annual_return_date_can_be_the_earlier_deadline(
    client: AsyncClient,
) -> None:
    row = {"invoice_date": "2024-05-10", "books_period": "2024-05", "return_period": "2024-05"}
    r = await _post(
        client,
        [{**row, "annual_return_status": "filed", "annual_return_filed_on": "2025-09-15"}],
        [row],
        "?claim_date=2025-10-01",
    )
    assert r.status_code == 200, r.text
    t4 = _t4(r.json())
    assert _total(t4["d2_ineligible"]) == Decimal("18000.00")
    assert "2025-09-15" in t4["restrictions"][0]["detail"]


async def test_missing_claim_date_is_disclosed_not_assumed(client: AsyncClient) -> None:
    r = await _post(client, [{}], [{}])
    assert r.status_code == 200, r.text
    t4 = _t4(r.json())
    assert any("16(4)" in n and "not evaluated" in n for n in t4["notes"])


@pytest.mark.parametrize(
    "annotation, message",
    [
        ({"blocked": "maybe"}, "must be Y or N"),
        ({"blocked_section": "17(2)"}, "must be one of"),
        ({"reversal_rule": "42"}, "must be one of"),
        ({"reversal_amount": "500.00"}, "requires reversal_rule=37"),
        ({"reversal_rule": "37", "reversal_amount": "99000.00"}, "exceeds"),
        ({"reversal_rule": "37", "reversal_amount": "-1.00"}, "must not be negative"),
        ({"reversal_rule": "37", "reversal_amount": "abc"}, "is not a number"),
        ({"blocked_section": "17(5)", "reclaim": "Y"}, "contradictory"),
        ({"blocked_section": "17(5)", "reversal_rule": "37"}, "contradictory"),
        ({"reclaim": "Y", "reversal_rule": "37"}, "contradictory"),
        ({"dispute_reason": "commercial_dispute"}, "require disputed=Y"),
        ({"disputed": "Y", "dispute_reason": "made_up_reason"}, "must be one of"),
        ({"disputed": "Y", "dispute_status": "resolved"}, "must be one of"),
        ({"statutory_treatment": "reverse_4b2"}, "requires disputed=Y"),
        ({"tax_head_reason": "pos_restriction", "tax_head_action": "reverse_4b2"}, "contradictory"),
        ({"annual_return_filed_on": "2025-09-15"}, "requires annual_return_status=filed"),
        ({"annual_return_status": "filed"}, "requires annual_return_filed_on"),
        ({"annual_return_status": "filed", "annual_return_filed_on": "15/09/2025"}, "YYYY-MM-DD"),
    ],
)
async def test_invalid_or_contradictory_annotations_are_rejected(
    client: AsyncClient, annotation: dict[str, str], message: str
) -> None:
    r = await _post(client, [annotation], [{}])
    assert r.status_code == 422, r.text
    assert message in r.json()["detail"]
    assert "books.csv line 2" in r.json()["detail"]


async def test_unsupported_statutory_column_is_never_silently_ignored(
    client: AsyncClient,
) -> None:
    """A statutory field outside the contract must fail closed, not fall through."""
    text = _csv("books", [{}]).decode()
    header, rest = text.split("\n", 1)
    tampered = (header + ",itc_blocked_reason\n" + rest.rstrip("\n") + ",section_17_5\n").encode()
    r = await client.post(
        "/reconcile",
        files={
            "purchase_register": ("books.csv", tampered, "text/csv"),
            "gstr2b": ("2b.csv", _csv("gstr2b", [{}]), "text/csv"),
        },
    )
    assert r.status_code == 422, r.text
    detail = r.json()["detail"]
    assert "unsupported statutory columns" in detail
    assert "itc_blocked_reason" in detail


async def test_non_statutory_extra_columns_are_disclosed(client: AsyncClient) -> None:
    text = _csv("books", [{}]).decode()
    header, rest = text.split("\n", 1)
    extra = (header + ",vendor_email\n" + rest.rstrip("\n") + ",a@b.example\n").encode()
    r = await client.post(
        "/reconcile",
        files={
            "purchase_register": ("books.csv", extra, "text/csv"),
            "gstr2b": ("2b.csv", _csv("gstr2b", [{}]), "text/csv"),
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["ignored_columns"] == {"books": ["vendor_email"]}


async def test_itc_unavailable_from_2b_still_goes_to_4d2(client: AsyncClient) -> None:
    r = await _post(client, [{}], [{"itc_available": "N"}])
    assert r.status_code == 200, r.text
    assert _total(_t4(r.json())["d2_ineligible"]) == Decimal("18000.00")


async def test_malformed_csv_is_a_clear_422_not_a_server_error(client: AsyncClient) -> None:
    """A bare CR inside an unquoted header must be reported, not crash the request."""
    broken = _csv("books", [{}]).decode().replace("\n", "\r", 1)
    r = await client.post(
        "/reconcile",
        files={
            "purchase_register": ("broken.csv", broken.encode(), "text/csv"),
            "gstr2b": ("2b.csv", _csv("gstr2b", [{}]), "text/csv"),
        },
    )
    assert r.status_code == 422, r.text
    assert "broken.csv: malformed CSV" in r.json()["detail"]
