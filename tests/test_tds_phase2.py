# ruff: noqa: E501
"""TDS phase 2 (ADR 0044): thresholds, the firm's own rates, Form 143 (TCS) and Form 144
(non-residents)."""

from datetime import date
from decimal import Decimal
from pathlib import Path

from httpx import AsyncClient
from test_workspace import GSTIN_B, add_member, app, auth, client, signup  # noqa: F401

from gst_copilot.tds import statement as st

SAMPLES = Path(__file__).parent.parent / "src/gst_copilot/ui/samples"
TCS = (SAMPLES / "tcs_collectee_register.csv").read_text()
NR = (SAMPLES / "tds144_nonresident_register.csv").read_text()
HEAD = "deductee_pan,deductee_name,nature,payment_date,amount,tds_deducted,paid_earlier_in_year\n"


def _sum(text: str, **kw: object) -> dict[str, object]:
    rows = st.parse_register(HEAD + text)
    return st.compute("2026-12", rows, date(2027, 1, 20), **kw).summary()  # type: ignore[arg-type]


def test_thresholds() -> None:
    # Contractor: Rs 25,000 alone is below both thresholds ...
    s = _sum("ABCPK1234A,K,CONTRACT,2026-10-05,25000,0,\n")
    assert s["below_threshold"] == 1 and s["short_deduction"] == "0.00"
    # ... but not once the year's total passes Rs 1,00,000.
    s = _sum("ABCPK1234A,K,CONTRACT,2026-10-05,25000,0,80000\n")
    assert s["below_threshold"] == 0 and s["short_deduction"] == "250.00"
    # Four payments in the quarter: the fourth crosses Rs 1,00,000.
    rows = "".join(f"ABCPK1234A,K,CONTRACT,2026-1{m}-05,28000,0,\n" for m in (0, 1, 2)) + (
        "ABCPK1234A,K,CONTRACT,2026-12-20,28000,280,\n"
    )
    s = _sum(rows)
    assert s["below_threshold"] == 3 and s["short_deduction"] == "0.00"
    # Professional fees: Rs 50,000 is not more than Rs 50,000.
    assert _sum("AABPS5678K,A,PROF_FEES,2026-10-20,50000,0,\n")["below_threshold"] == 1
    # Goods: TDS only on the part above Rs 50 lakh.
    s = _sum("AAACI1234F,I,PURCHASE_GOODS,2026-10-01,2000000,0,4000000\n")
    assert s["by_nature"]["PURCHASE_GOODS"]["expected"] == "1000.00"  # 0.1% of 10 lakh
    # Rent is per month: Rs 45,000 is below, Rs 60,000 is not.
    s = _sum(
        "AAACM9876Q,M,RENT_BUILDING,2026-10-01,45000,0,\nAAACM9876Q,M,RENT_BUILDING,2026-11-01,60000,6000,\n"
    )
    assert s["below_threshold"] == 1 and s["by_nature"]["RENT_BUILDING"]["expected"] == "6000.00"


def test_overrides() -> None:
    o = {"PROF_FEES": {"rate": "7.5", "aggregate": None}, "NOT_A_CODE": {"rate": "1"}}
    s = _sum("AABPS5678K,A,PROF_FEES,2026-10-20,40000,4000,\n", overrides=o)
    assert s["by_nature"]["PROF_FEES"]["expected"] == "3000.00"  # 7.5%, no threshold
    assert s["by_nature"]["PROF_FEES"]["rate"] == "7.5" and s["rates_overridden"] == ["PROF_FEES"]
    assert st.pct(Decimal("20.00")) == "20" and st.pct(Decimal("20.8")) == "20.8"


def test_tcs_sample() -> None:
    sc = st.FORM143
    s = st.compute("2026-12", st.parse_register(TCS, "tcs", sc), date(2027, 1, 14), sc).summary()
    assert s["form"] == "TCS143" and s["due_date"] == "2027-01-15" and s["days_late"] == 0
    assert s["total_tds"] == "25500.00" and s["below_threshold"] == 1  # car under Rs 10 lakh
    assert s["short_deduction"] == "10000.00"  # no PAN at 5%; timber at 2.5%
    assert s["interest_short_deduction"] == "240.00" and s["not_deposited"] == "12500.00"
    assert s["interest_late_deposit"] == "250.00" and s["total_payable"] == "22990.00"
    assert any("PAN missing or invalid: 5%" in e["issue"] for e in s["exceptions"])
    assert st.deposit_due(date(2027, 3, 10), sc.march_deposit_day) == date(2027, 4, 7)


def test_nonresident_sample() -> None:
    sc = st.FORM144
    rows = st.parse_register(NR, "nr", sc)
    s = st.compute("2026-12", rows, date(2027, 1, 20), sc).summary()
    assert s["total_tds"] == "240800.00"
    # Tanaka: no certificate, so 20% + 4% cess = 20.8% of 5 lakh, Rs 54,000 short.
    assert s["short_deduction"] == "54000.00" and s["interest_short_deduction"] == "1620.00"
    assert s["not_deposited"] == "20800.00" and s["total_payable"] == "77044.00"
    # Globex has no PAN but a certificate and a foreign tax number: no 20% exception.
    assert not any(e["deductee"].startswith("Globex") for e in s["exceptions"])
    j = st.build_json(
        st.compute("2026-12", rows, date(2027, 1, 20), sc), "BLRA12345B", "Acme", rows
    )
    assert j["form"] == "TDS144" and j["deductees"][0]["dtaa_rate"] == 15.0
    assert j["deductees"][0]["trc"] is True and j["totals"]["tds"] == 240800.0


async def test_rates_api_and_filings(client: AsyncClient) -> None:  # noqa: F811
    owner = await signup(client)
    _, staff = await add_member(client, owner, "ravi@sharma.in", "staff")
    r = await client.get("/tds-rates", headers=auth(staff))
    assert r.status_code == 200
    forms = {t["form"]: t for t in r.json()}
    assert set(forms) == {"TDS140", "TDS144", "TCS143"}
    contract = next(n for n in forms["TDS140"]["natures"] if n["code"] == "CONTRACT")
    assert (
        contract["rate"] == "1" and contract["single"] == "30000.00" and not contract["overridden"]
    )

    body = {"rate": "7.5", "aggregate": "30000"}
    r = await client.put("/tds-rates/TDS140/PROF_FEES", headers=auth(staff), json=body)
    assert r.status_code == 403
    r = await client.put("/tds-rates/TDS140/PROF_FEES", headers=auth(owner), json=body)
    assert r.status_code == 200, r.text
    prof = next(n for n in r.json()[0]["natures"] if n["code"] == "PROF_FEES")
    assert prof["rate"] == "7.5" and prof["aggregate"] == "30000.00"
    assert prof["overridden"] == ["rate", "aggregate"] and prof["built_in"]["rate"] == "10"
    bad = await client.put("/tds-rates/TDS140/PROF_FEES", headers=auth(owner), json={
        "rate": "5", "rate_company": "6"})  # fmt: skip
    assert bad.status_code == 422
    assert (
        await client.put("/tds-rates/TDS999/X", headers=auth(owner), json=body)
    ).status_code == 404

    r = await client.post("/clients", headers=auth(owner), json={
        "name": "Acme Traders", "gstin": GSTIN_B, "tan": "BLRA12345B"})  # fmt: skip
    cid = r.json()["id"]
    reg = HEAD + "AABPS5678K,A,PROF_FEES,2026-10-20,40000,3000,\n"
    data = {"client_id": str(cid), "period": "2026-12", "file_on": "2027-01-20"}
    r = await client.post("/filings/tds140", headers=auth(owner), data=data,
                          files={"deductee_register": ("t.csv", reg.encode(), "text/csv")})  # fmt: skip
    assert r.status_code == 201, r.text
    s = r.json()["summary"]
    assert s["by_nature"]["PROF_FEES"]["expected"] == "3000.00" and s["rates_overridden"] == [
        "PROF_FEES"
    ]
    assert any("firm's own rates" in w for w in r.json()["warnings"])

    r = await client.delete("/tds-rates/TDS140/PROF_FEES", headers=auth(owner))
    prof = next(n for n in r.json()[0]["natures"] if n["code"] == "PROF_FEES")
    assert prof["rate"] == "10" and not prof["overridden"]

    r = await client.post("/filings/tcs143", headers=auth(owner), data={**data, "file_on": "2027-01-14"},
                          files={"collectee_register": ("tcs.csv", TCS.encode(), "text/csv")})  # fmt: skip
    assert r.status_code == 201, r.text
    f = r.json()
    assert f["form"] == "TCS143" and f["summary"]["total_payable"] == "22990.00"
    assert f["gstin"] == "BLRA12345B"
    html = (await client.get(f"/filings/{f['id']}/workpaper", headers=auth(owner))).text
    assert "Form 143" in html and "Collectee" in html and "Raju Scrap Dealer" in html
    j = (await client.get(f"/filings/{f['id']}/json", headers=auth(owner))).json()
    assert j["collectees"][2]["pan"] == "PANNOTAVBL"

    r = await client.post("/filings/tds144", headers=auth(owner), data=data,
                          files={"deductee_register": ("nr.csv", NR.encode(), "text/csv")})  # fmt: skip
    assert r.status_code == 201, r.text
    assert r.json()["summary"]["total_payable"] == "77044.00"
    assert any("treaty" in a for a in r.json()["assumptions"])

    data["period"] = "2026-03"
    r = await client.post("/filings/tcs143", headers=auth(owner), data=data,
                          files={"collectee_register": ("tcs.csv", TCS.encode(), "text/csv")})  # fmt: skip
    assert r.status_code == 422 and "27EQ" in r.json()["detail"]

    acts = (await client.get("/activity", headers=auth(owner))).json()
    assert any(a["kind"] == "tds.rate_changed" for a in acts)
