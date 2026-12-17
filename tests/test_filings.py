"""Return filing (ADR 0039): GSTR-1 portal JSON, maker-checker, portal ARN and GSP sandbox."""

from datetime import date
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from test_workspace import GSTIN_B, add_member, app, auth, client, signup  # noqa: F401

from gst_copilot.config import get_settings
from gst_copilot.filing.gsp import SANDBOX_OTP
from gst_copilot.returns.outward import compile_outward
from gst_copilot.returns.portal_json import build_gstr1, gstr1_totals, return_period
from gst_copilot.returns.sales import parse_sales

SAMPLE = (Path(__file__).parent / "fixtures" / "sales_register_sample.csv").read_text()


@pytest.fixture(scope="module")
def gstr1() -> tuple[dict[str, Any], list[str]]:
    return build_gstr1(compile_outward(parse_sales(SAMPLE), "29"), GSTIN_B, "2026-11")


def test_portal_json_layout(gstr1: tuple[dict[str, Any], list[str]]) -> None:
    data, warnings = gstr1
    assert warnings == []
    assert data["gstin"] == GSTIN_B and data["fp"] == "112026"
    ctins = [p["ctin"] for p in data["b2b"]]
    assert ctins == sorted(ctins)
    inv = next(i for p in data["b2b"] for i in p["inv"] if i["inum"] == "INV-001")
    assert inv["idt"] == "03-11-2026" and inv["rchrg"] == "N" and inv["inv_typ"] == "R"
    assert inv["itms"][0]["itm_det"] == {
        "txval": 105000.0,
        "rt": 18.0,
        "iamt": 0.0,
        "camt": 9450.0,
        "samt": 9450.0,
        "csamt": 0.0,
    }
    sez = next(i for p in data["b2b"] for i in p["inv"] if i["inum"] == "INV-007")
    assert sez["inv_typ"] == "SEWP"
    assert (
        data["b2cl"][0]["pos"] == "33"
        and "camt" not in data["b2cl"][0]["inv"][0]["itms"][0]["itm_det"]
    )
    intra = next(r for r in data["b2cs"] if r["sply_ty"] == "INTRA")
    assert "camt" in intra and "iamt" not in intra and intra["typ"] == "OE"
    assert data["exp"][0]["exp_typ"] == "WOPAY"
    assert {n["ntty"] for p in data["cdnr"] for n in p["nt"]} <= {"C", "D"}
    assert set(data["hsn"]) <= {"hsn_b2b", "hsn_b2c"} and data["hsn"]
    assert data["doc_issue"]["doc_det"][0]["doc_num"] == 1


def test_totals_add_up(gstr1: tuple[dict[str, Any], list[str]]) -> None:
    t = gstr1_totals(gstr1[0])
    assert t["counts"]["b2b_invoices"] == 4
    assert t["total_tax"] == "65160.00"


def test_bad_inputs() -> None:
    draft = compile_outward(parse_sales(SAMPLE), "29")
    with pytest.raises(ValueError, match="GSTIN"):
        build_gstr1(draft, "29ABC", "2026-11")
    with pytest.raises(ValueError, match="YYYY-MM"):
        return_period("2026-13")
    _, warnings = build_gstr1(draft, "27AAPFU0939F1ZV", "2026-11")
    assert any("state 27" in w for w in warnings)


# --- workflow -------------------------------------------------------------------


async def _setup(client: AsyncClient) -> tuple[str, str, int]:  # noqa: F811
    owner = await signup(client)
    _, manager = await add_member(client, owner, "meena@sharma.in", "manager")
    r = await client.post(
        "/clients", headers=auth(owner), json={"name": "Acme Traders", "gstin": GSTIN_B}
    )
    assert r.status_code == 201, r.text
    return owner, manager, r.json()["id"]


async def _prepare(client: AsyncClient, token: str, cid: int) -> dict[str, Any]:  # noqa: F811
    r = await client.post(
        "/filings",
        headers=auth(token),
        data={"client_id": str(cid), "period": "2026-11"},
        files={"sales_register": ("sales.csv", SAMPLE.encode(), "text/csv")},
    )
    assert r.status_code == 201, r.text
    return dict(r.json())


async def test_prepare_approve_and_record(client: AsyncClient) -> None:  # noqa: F811
    owner, manager, cid = await _setup(client)
    r = await client.post(
        "/tasks",
        headers=auth(owner),
        json={"client_id": cid, "title": "GSTR-1 Nov", "kind": "gstr1", "period": "2026-11"},
    )
    assert r.status_code == 201, r.text
    task_id = r.json()["id"]

    f = await _prepare(client, owner, cid)
    assert f["status"] == "prepared" and f["prepared_by"] == "Priya Sharma"
    assert f["summary"]["total_tax"] == "65160.00"

    r = await client.get(f"/filings/{f['id']}/json", headers=auth(owner))
    assert r.status_code == 200 and r.json()["fp"] == "112026"
    assert "GSTR1_" in r.headers["content-disposition"]

    # The preparer cannot approve their own return when the firm has a second manager.
    r = await client.post(f"/filings/{f['id']}/approve", headers=auth(owner))
    assert r.status_code == 403
    r = await client.post(f"/filings/{f['id']}/record", headers=auth(manager), json={
        "arn": "AA291126123456X", "filed_on": str(date.today())})  # fmt: skip
    assert r.status_code == 409  # not approved yet
    r = await client.post(f"/filings/{f['id']}/approve", headers=auth(manager))
    assert r.status_code == 200 and r.json()["approved_by"] == "meena"

    # GSP is off by default: the portal route only.
    r = await client.post(
        f"/filings/{f['id']}/gsp/otp", headers=auth(manager), json={"username": "acme"}
    )
    assert r.status_code == 409

    r = await client.post(f"/filings/{f['id']}/record", headers=auth(manager), json={
        "arn": "aa291126123456x", "filed_on": str(date.today())})  # fmt: skip
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "filed" and r.json()["arn"] == "AA291126123456X"
    assert not r.json()["practice"]
    task = (await client.get(f"/tasks/{task_id}", headers=auth(owner))).json()
    assert task["status"] == "done"

    # A filed return cannot be replaced or deleted.
    r = await client.post(
        "/filings",
        headers=auth(owner),
        data={"client_id": str(cid), "period": "2026-11"},
        files={"sales_register": ("sales.csv", SAMPLE.encode(), "text/csv")},
    )
    assert r.status_code == 409
    assert (await client.delete(f"/filings/{f['id']}", headers=auth(owner))).status_code == 409
    listed = (await client.get("/filings", headers=auth(owner))).json()
    assert [x["id"] for x in listed] == [f["id"]]


async def test_sandbox_filing(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    monkeypatch.setattr(get_settings(), "gsp_mode", "sandbox")
    owner, manager, cid = await _setup(client)
    assert (await client.get("/filings/gsp", headers=auth(owner))).json()["mode"] == "sandbox"
    f = await _prepare(client, owner, cid)
    fid = f["id"]
    assert (await client.post(f"/filings/{fid}/approve", headers=auth(manager))).status_code == 200

    r = await client.post(
        f"/filings/{fid}/gsp/otp", headers=auth(manager), json={"username": "acme"}
    )
    assert r.status_code == 204
    r = await client.post(
        f"/filings/{fid}/gsp/upload",
        headers=auth(manager),
        json={"username": "acme", "otp": "111111"},
    )
    assert r.status_code == 422 and SANDBOX_OTP in r.json()["detail"]
    r = await client.post(
        f"/filings/{fid}/gsp/upload",
        headers=auth(manager),
        json={"username": "acme", "otp": SANDBOX_OTP},
    )
    assert r.status_code == 200 and r.json()["status"] == "uploaded", r.text
    assert r.json()["gsp_reference"].startswith("SBX")

    r = await client.post(f"/filings/{fid}/gsp/evc", headers=auth(manager), json={"pan": "bad"})
    assert r.status_code == 422
    r = await client.post(
        f"/filings/{fid}/gsp/evc", headers=auth(manager), json={"pan": "ABCDE1234F"}
    )
    assert r.status_code == 204
    r = await client.post(
        f"/filings/{fid}/gsp/file",
        headers=auth(manager),
        json={"pan": "ABCDE1234F", "otp": SANDBOX_OTP},
    )
    body = r.json()
    assert r.status_code == 200 and body["status"] == "filed" and body["practice"]
    assert body["arn"].startswith("SANDBOX-")
    # A practice filing can be reopened and redone.
    r = await client.post(f"/filings/{fid}/reopen", headers=auth(manager))
    assert r.status_code == 200 and r.json()["status"] == "prepared"


async def test_staff_and_other_firms(client: AsyncClient) -> None:  # noqa: F811
    owner, _, cid = await _setup(client)
    _, staff = await add_member(client, owner, "ravi@sharma.in", "staff")
    f = await _prepare(client, owner, cid)
    # Staff see the firm's filings (unless the firm limits them to assigned clients) but
    # cannot approve, file or delete.
    assert (await client.get(f"/filings/{f['id']}", headers=auth(staff))).status_code == 200
    assert (await client.delete(f"/filings/{f['id']}", headers=auth(staff))).status_code == 403
    assert (
        await client.post(f"/filings/{f['id']}/approve", headers=auth(staff))
    ).status_code == 403
    other = await signup(client, "Other Firm", "x@other.in")
    assert (await client.get(f"/filings/{f['id']}", headers=auth(other))).status_code == 404
    assert (await client.get("/filings", headers=auth(other))).json() == []


async def test_solo_firm_can_self_approve(client: AsyncClient) -> None:  # noqa: F811
    owner = await signup(client)
    r = await client.post(
        "/clients", headers=auth(owner), json={"name": "Acme Traders", "gstin": GSTIN_B}
    )
    f = await _prepare(client, owner, r.json()["id"])
    r = await client.post(f"/filings/{f['id']}/approve", headers=auth(owner))
    assert r.status_code == 200
