"""TDS pack (ADR 0043): PAN and TAN, the Form 140 statement, tasks and the workflow."""

from datetime import date
from pathlib import Path

import pytest
from httpx import AsyncClient
from test_workspace import GSTIN_B, add_member, app, auth, client, signup  # noqa: F401

from gst_copilot.countries import due_items
from gst_copilot.tds import statement as st
from gst_copilot.tds.ids import is_pan, is_tan, pan_from_gstin, pan_holder

REGISTER = (
    Path(__file__).parent.parent / "src/gst_copilot/ui/samples/tds_deductee_register.csv"
).read_text()


def test_ids() -> None:
    assert is_pan("abcpk 1234a") and pan_holder("ABCPK1234A") == "individual"
    assert pan_holder("AAACI1234F") == "company"
    assert not is_pan("ABCZK1234A")  # Z is not a holder type
    assert is_tan("BLRA12345B") and not is_tan("BLR12345B")
    assert pan_from_gstin("29ABCCE1234F1ZY") == "ABCCE1234F"


def test_dates_and_months() -> None:
    assert st.deposit_due(date(2026, 12, 10)) == date(2027, 1, 7)
    assert st.deposit_due(date(2027, 3, 31)) == date(2027, 4, 30)
    assert st.calendar_months(date(2026, 4, 25), date(2026, 5, 8)) == 2
    assert st.quarter_of("2026-12")[2] == date(2027, 1, 31)
    assert st.quarter_of("2027-03")[2] == date(2027, 5, 31)
    with pytest.raises(ValueError, match="quarter"):
        st.quarter_of("2026-11")
    items = due_items("IN", 2026, 12, "monthly", "29", tds=True)
    tds = {i.kind: i.due_date for i in items if i.kind.startswith("tds")}
    assert tds == {"tds_deposit": date(2027, 1, 7), "tds": date(2027, 1, 31)}
    assert not any(i.kind == "tds" for i in due_items("IN", 2026, 11, "monthly", "29", tds=True))
    assert not any(i.kind.startswith("tds") for i in due_items("IN", 2026, 12, "monthly", "29"))


def test_statement_from_sample() -> None:
    rows = st.parse_register(REGISTER)
    s = st.compute("2026-12", rows, date(2027, 1, 20)).summary()
    assert s["financial_year"] == "2026-27" and s["quarter"] == "Q3"
    assert s["total_tds"] == "52300.00" and s["rows"] == 9
    # Rao & Co, a firm: 10% on 80,000 is 8,000; 4,000 deducted. 3 months (Nov-Jan) at 1%.
    # Ramesh Transport, no PAN: 20% on 1,00,000; 1,000 deducted. 3 months at 1%.
    assert s["short_deduction"] == "23000.00" and s["interest_short_deduction"] == "690.00"
    # Metro rent deposited 20 Dec (due 7 Dec): 2 months at 1.5% on 12,000 = 360.
    # SoftServe not deposited: Dec-Jan, 2 months on 1,000 = 30.
    assert s["interest_late_deposit"] == "405.00" and s["not_deposited"] == "1500.00"
    assert s["late_fee"] == "0.00" and s["total_payable"] == "25595.00"
    issues = " | ".join(e["issue"] for e in s["exceptions"])
    assert (
        "PAN missing" in issues and "not deposited" in issues and "Deposited 20 Dec 2026" in issues
    )
    assert s["by_nature"]["CONTRACT"]["expected"] == "32000.00"  # 2,000 + 10,000 + 20,000


def test_late_fee_capped() -> None:
    rows = st.parse_register(
        "deductee_pan,deductee_name,nature,payment_date,amount,tds_deducted,deposit_date\n"
        "AABPS5678K,A,PROF_FEES,2026-10-20,10000,1000,2026-11-05\n"
    )
    s = st.compute("2026-12", rows, date(2027, 3, 1)).summary()
    assert s["days_late"] == 29 and s["late_fee"] == "1000.00"  # 29 x 200 capped at the TDS
    with pytest.raises(ValueError, match="nature"):
        st.parse_register(
            "deductee_name,nature,payment_date,amount,tds_deducted\nA,SALARY,2026-10-01,1,0\n"
        )


async def test_tds_workflow(client: AsyncClient) -> None:  # noqa: F811
    owner = await signup(client)
    _, manager = await add_member(client, owner, "meena@sharma.in", "manager")
    r = await client.post("/clients", headers=auth(owner), json={
        "name": "Acme Traders", "gstin": GSTIN_B, "tan": "blra 12345b"})  # fmt: skip
    assert r.status_code == 201, r.text
    c = r.json()
    assert c["tan"] == "BLRA12345B" and c["pan"] == GSTIN_B[2:12]
    cid = c["id"]
    bad = await client.post("/clients", headers=auth(owner), json={
        "name": "Bad", "gstin": "27AAPFU0939F1ZV", "tan": "XX"})  # fmt: skip
    assert bad.status_code == 422
    r = await client.patch(f"/clients/{cid}", headers=auth(owner), json={"tan": "BAD"})
    assert r.status_code == 422

    r = await client.post("/tasks/generate", headers=auth(owner), json={"year": 2026, "month": 12})
    tasks = (await client.get(f"/clients/{cid}", headers=auth(owner))).json()["tasks"]
    kinds = {t["kind"]: t["due_date"] for t in tasks}
    assert kinds["tds"] == "2027-01-31" and kinds["tds_deposit"] == "2027-01-07"

    files = {"deductee_register": ("tds.csv", REGISTER.encode(), "text/csv")}
    data = {"client_id": str(cid), "period": "2026-12", "file_on": "2027-01-20"}
    r = await client.post("/filings/tds140", headers=auth(owner), data=data, files=files)
    assert r.status_code == 201, r.text
    f = r.json()
    assert f["form"] == "TDS140" and f["gstin"] == "BLRA12345B"
    assert f["summary"]["total_payable"] == "25595.00"
    assert any("Form 140 replaces Form 26Q" in a for a in f["assumptions"])
    j = await client.get(f"/filings/{f['id']}/json", headers=auth(owner))
    assert "TDS140_BLRA12345B_2026-12" in j.headers["content-disposition"]
    assert j.json()["deductees"][4]["pan"] == "PANNOTAVBL"
    html = (await client.get(f"/filings/{f['id']}/workpaper", headers=auth(owner))).text
    assert "Form 140" in html and "Ramesh Transport" in html and "TAN" in html

    r = await client.post(f"/filings/{f['id']}/approve", headers=auth(manager))
    assert r.status_code == 200
    r = await client.post(f"/filings/{f['id']}/record", headers=auth(manager), json={
        "arn": "123456789012345", "filed_on": str(date.today())})  # fmt: skip
    assert r.status_code == 200 and r.json()["status"] == "filed"
    tasks = (await client.get(f"/clients/{cid}", headers=auth(owner))).json()["tasks"]
    assert next(t for t in tasks if t["kind"] == "tds")["status"] == "done"

    # Before Form 140 existed, and for a client without a TAN.
    data["period"] = "2026-03"
    r = await client.post("/filings/tds140", headers=auth(owner), data=data, files=files)
    assert r.status_code == 422 and "26Q" in r.json()["detail"]
    r = await client.post("/clients", headers=auth(owner), json={
        "name": "No Tan", "gstin": "27AAPFU0939F1ZV"})  # fmt: skip
    data.update(client_id=str(r.json()["id"]), period="2026-12")
    r = await client.post("/filings/tds140", headers=auth(owner), data=data, files=files)
    assert r.status_code == 422 and "TAN" in r.json()["detail"]
