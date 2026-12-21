"""Country packs and the UAE VAT 201 return (ADR 0041)."""

from datetime import date
from decimal import Decimal as D
from pathlib import Path

import pytest
from httpx import AsyncClient
from test_workspace import GSTIN_B, add_member, app, auth, client, signup  # noqa: F401

from gst_copilot.countries import due_items, normalise_tax_id
from gst_copilot.countries.ae import vat201

SAMPLES = Path(__file__).parent.parent / "src" / "gst_copilot" / "ui" / "samples"
SALES = (SAMPLES / "uae_sales_register.csv").read_text()
PURCHASES = (SAMPLES / "uae_purchase_register.csv").read_text()
TRN = "100123456700003"


def test_tax_ids_and_due_dates() -> None:
    assert normalise_tax_id("AE", "100-1234-5670-0003") == TRN
    with pytest.raises(ValueError, match="TRN"):
        normalise_tax_id("AE", "200123456700003")
    with pytest.raises(ValueError, match="GSTIN"):
        normalise_tax_id("IN", TRN)
    [item] = due_items("AE", 2026, 12, "monthly", "AE")
    assert (item.kind, item.period, item.due_date) == ("vat201", "2026-12", date(2027, 1, 28))
    assert due_items("AE", 2026, 11, "quarterly", "AE") == []
    [q] = due_items("AE", 2026, 12, "quarterly", "AE")
    assert q.title == "VAT 201 for Oct-Dec 2026"
    assert {i.kind for i in due_items("IN", 2026, 11, "monthly", "29")} >= {"gstr1", "gstr3b"}


def test_vat201_boxes_from_sample_registers() -> None:
    r = vat201.compute(
        period="2026-12",
        due=date(2027, 1, 28),
        filed_on=date(2027, 1, 20),
        sales=vat201.parse_sales(SALES),
        purchases=vat201.parse_purchases(PURCHASES),
    )
    b = r.boxes
    assert (b["1b"].amount, b["1b"].vat) == (D("175500"), D("8775"))  # Dubai, net of credit note
    assert b["1a"].vat == D("3800") and b["1c"].vat == D("1100") and b["1d"].vat == D("1550")
    assert b["3"].vat == D("450") and b["6"].vat == D("7500")
    assert b["4"].amount == D("135000") and b["5"].amount == D("60000")
    assert b["8"].amount == D("658500") and b["8"].vat == D("23175")
    # Entertainment is blocked: not in box 9.
    assert (b["9"].amount, b["9"].vat) == (D("140200"), D("7010"))
    assert (b["10"].amount, b["10"].vat) == (D("159000"), D("7950"))
    assert r.payable == D("8215")
    assert r.late_return_penalty == 0 and r.late_payment_penalty == 0 and r.warnings == []
    j = vat201.build_json(r, TRN)
    assert j["net_vat_due"]["box_14_payable"] == 8215.0
    assert j["vat_on_sales_and_all_other_outputs"]["box_1b_dubai"]["vat"] == 8775.0


def test_vat201_penalties_and_checks() -> None:
    sales = vat201.parse_sales(
        "doc_no,doc_date,emirate,supply_type,amount,vat\n"
        "A1,2026-12-01,DU,standard,10000,450\n"
        "A2,2026-12-02,DU,exempt,500,25\n"
    )
    r = vat201.compute(period="2026-12", due=date(2027, 1, 28), filed_on=date(2027, 3, 1),
                       sales=sales, purchases=[], repeat_late=True)  # fmt: skip
    assert r.days_late == 32 and r.late_return_penalty == D("2000")
    assert vat201.months_late(date(2027, 1, 28), date(2027, 3, 1)) == 2
    assert r.late_payment_penalty.quantize(D("0.01")) == D("10.50")  # 450 x 14% / 12 x 2
    text = " ".join(r.warnings)
    assert "not 5%" in text and "exempt supply carries VAT" in text
    with pytest.raises(ValueError, match="emirate"):
        vat201.parse_sales(
            "doc_no,doc_date,emirate,supply_type,amount,vat\nA,2026-12-01,XX,standard,1,0\n"
        )
    with pytest.raises(ValueError, match="missing column"):
        vat201.parse_purchases("doc_no,amount\n1,2\n")


async def _uae_client(client: AsyncClient, owner: str, **extra: str) -> int:  # noqa: F811
    body = {"name": "Al Noor Trading LLC", "gstin": "100 1234 5670 0003", "country": "AE"}
    r = await client.post("/clients", headers=auth(owner), json={**body, **extra})
    assert r.status_code == 201, r.text
    assert r.json()["country"] == "AE" and r.json()["gstin"] == TRN
    return int(r.json()["id"])


async def test_vat201_workflow(client: AsyncClient) -> None:  # noqa: F811
    owner = await signup(client)
    _, manager = await add_member(client, owner, "meena@sharma.in", "manager")
    cid = await _uae_client(client, owner)
    r = await client.post("/clients", headers=auth(owner), json={
        "name": "Bad", "gstin": "29ABCCE1234F1ZY", "country": "AE"})  # fmt: skip
    assert r.status_code == 422

    # Tasks: a UAE client gets VAT 201, not GSTR-1 or GSTR-3B.
    r = await client.post("/tasks/generate", headers=auth(owner), json={"year": 2026, "month": 12})
    assert r.status_code == 200, r.text
    tasks = (await client.get(f"/clients/{cid}", headers=auth(owner))).json()["tasks"]
    assert [(t["kind"], t["due_date"]) for t in tasks] == [("vat201", "2027-01-28")]

    files = {
        "sales_register": ("sales.csv", SALES.encode(), "text/csv"),
        "purchase_register": ("purchases.csv", PURCHASES.encode(), "text/csv"),
    }
    data = {"client_id": str(cid), "period": "2026-12", "file_on": "2027-01-20"}
    # GST returns are refused for a UAE client.
    r = await client.post("/filings", headers=auth(owner), data=data,
                          files={"sales_register": files["sales_register"]})  # fmt: skip
    assert r.status_code == 422 and "United Arab Emirates" in r.json()["detail"]
    r = await client.post("/filings/vat201", headers=auth(owner), data=data, files=files)
    assert r.status_code == 201, r.text
    f = r.json()
    assert f["form"] == "VAT201" and f["currency"] == "AED"
    assert f["summary"]["box14_payable"] == "8215.00" and f["summary"]["total_payable"] == "8215.00"
    assert any("EmaraTax" in a for a in f["assumptions"])
    r = await client.get(f"/filings/{f['id']}/json", headers=auth(owner))
    assert r.json()["trn"] == TRN and f"VAT201_{TRN}_2026-12" in r.headers["content-disposition"]

    fid = f["id"]
    assert (await client.post(f"/filings/{fid}/approve", headers=auth(manager))).status_code == 200
    r = await client.post(f"/filings/{fid}/gsp/otp", headers=auth(manager), json={"username": "x"})
    assert r.status_code == 409 and "EmaraTax" in r.json()["detail"]
    r = await client.post(f"/filings/{fid}/record", headers=auth(manager), json={
        "arn": "VAT-230012345678", "filed_on": str(date.today())})  # fmt: skip
    assert r.status_code == 200 and r.json()["status"] == "filed"
    tasks = (await client.get(f"/clients/{cid}", headers=auth(owner))).json()["tasks"]
    assert tasks[0]["status"] == "done"


async def test_vat201_refused_for_indian_and_off_period(client: AsyncClient) -> None:  # noqa: F811
    owner = await signup(client)
    r = await client.post("/clients", headers=auth(owner), json={"name": "Acme", "gstin": GSTIN_B})
    in_id = r.json()["id"]
    assert r.json()["country"] == "IN"
    files = {"sales_register": ("s.csv", SALES.encode(), "text/csv")}
    data = {"client_id": str(in_id), "period": "2026-12"}
    r = await client.post("/filings/vat201", headers=auth(owner), data=data, files=files)
    assert r.status_code == 422 and "India" in r.json()["detail"]
    q = await _uae_client(client, owner, filing_frequency="quarterly")
    r = await client.post("/filings/vat201", headers=auth(owner),
                          data={"client_id": str(q), "period": "2026-11"}, files=files)  # fmt: skip
    assert r.status_code == 422 and "quarterly" in r.json()["detail"]
    r = await client.post("/filings/vat201", headers=auth(owner),
                          data={"client_id": str(q), "period": "2026-12"}, files=files)  # fmt: skip
    assert r.status_code == 201
    assert any("No purchase register" in w for w in r.json()["warnings"])
