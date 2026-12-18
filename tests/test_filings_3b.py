"""GSTR-3B in the filing workflow (ADR 0040): ITC sources, cross-checks, task closing."""

from datetime import date
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from test_workspace import GSTIN_B, add_member, app, auth, client, signup  # noqa: F401

from gst_copilot.config import get_settings
from gst_copilot.filing.gsp import SANDBOX_OTP

SAMPLE = (Path(__file__).parent / "fixtures" / "sales_register_sample.csv").read_bytes()
DEMO = Path(__file__).parent.parent / "docs" / "demo"
BOOKS = (DEMO / "purchase_register.csv").read_bytes()
TWOB = (DEMO / "gstr2b.csv").read_bytes()


async def _setup(client: AsyncClient) -> tuple[str, str, int]:  # noqa: F811
    owner = await signup(client)
    _, manager = await add_member(client, owner, "meena@sharma.in", "manager")
    r = await client.post(
        "/clients", headers=auth(owner), json={"name": "Acme Traders", "gstin": GSTIN_B}
    )
    assert r.status_code == 201, r.text
    return owner, manager, r.json()["id"]


async def _prepare3b(
    client: AsyncClient,  # noqa: F811
    token: str,
    cid: int,
    files: dict[str, Any] | None = None,
    **data: str,
) -> Any:
    return await client.post(
        "/filings/gstr3b",
        headers=auth(token),
        data={"client_id": str(cid), "period": "2026-11", "file_on": "2026-12-18", **data},
        files={"sales_register": ("sales.csv", SAMPLE, "text/csv"), **(files or {})},
    )


async def test_gstr3b_manual_itc_and_cross_checks(client: AsyncClient) -> None:  # noqa: F811
    owner, manager, cid = await _setup(client)
    r = await _prepare3b(
        client, owner, cid, itc_cgst="5000", itc_sgst="5000", rcm_igst="900",
        opening_igst="1000",
    )  # fmt: skip
    assert r.status_code == 201, r.text
    f = r.json()
    assert f["form"] == "GSTR3B" and f["status"] == "prepared"
    s = f["summary"]
    assert s["itc_source"] == "manual" and s["days_late"] == 0
    assert s["late_fee"]["cgst"] == "0.00" and s["interest"]["igst"] == "0.00"
    assert s["reverse_charge_liability"]["igst"] == "900.00"
    assert s["itc"]["4(A)(3)"]["igst"] == "900.00"  # credit for reverse charge
    assert s["total_tax"] == f"{65160 + 900:.2f}"
    w = " ".join(f["warnings"])
    assert "DRC-01C" in w and "No GSTR-1" in w
    assert any("set-off" in a.lower() for a in f["assumptions"])
    r = await client.get(f"/filings/{f['id']}/json", headers=auth(owner))
    assert r.json()["ret_period"] == "112026" and "GSTR3B_" in r.headers["content-disposition"]

    # Now with a GSTR-1 for the month: the totals agree, so only "not filed yet" remains.
    r = await client.post(
        "/filings",
        headers=auth(owner),
        data={"client_id": str(cid), "period": "2026-11"},
        files={"sales_register": ("sales.csv", SAMPLE, "text/csv")},
    )
    assert r.status_code == 201
    r = await _prepare3b(client, owner, cid)
    f2 = r.json()
    assert f2["id"] == f["id"]  # the draft is replaced, not duplicated
    assert f2["summary"]["gstr1_check"] == {
        "status": "prepared", "gstr1_tax": "65160.00", "gstr3b_tax": "65160.00",
    }  # fmt: skip
    w = " ".join(f2["warnings"])
    assert "differs" not in w and "not filed yet" in w and "DRC-01C" not in w
    assert f2["summary"]["itc_source"] == "none"
    # No credit at all: everything is paid in cash.
    assert f2["summary"]["total_payable"] == "65160.00"


async def test_gstr3b_from_registers_late_and_filed(
    client: AsyncClient,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(get_settings(), "gsp_mode", "sandbox")
    owner, manager, cid = await _setup(client)
    task = {"client_id": cid, "title": "GSTR-3B Nov", "kind": "gstr3b", "period": "2026-11"}
    r = await client.post("/tasks", headers=auth(owner), json=task)
    task_id = r.json()["id"]
    reg = {
        "purchase_register": ("books.csv", BOOKS, "text/csv"),
        "gstr2b": ("2b.csv", TWOB, "text/csv"),
    }
    # Only one of the two files is refused, and so is mixing files with typed ITC.
    r = await _prepare3b(client, owner, cid, {"gstr2b": reg["gstr2b"]})
    assert r.status_code == 422
    r = await _prepare3b(client, owner, cid, reg, itc_igst="1")
    assert r.status_code == 422
    r = await _prepare3b(client, owner, cid, reg, file_on="2027-01-04", turnover_band="above_5cr")
    assert r.status_code == 201, r.text
    f = r.json()
    s = f["summary"]
    assert s["itc_source"] == "reconciled"
    assert float(s["itc"]["4(A)(5)"]["cgst"]) > 0
    assert s["days_late"] == 15 and s["late_fee"]["cgst"] == "375.00"
    assert any("after the due date" in w for w in f["warnings"])
    assert s["task_period"] == "2026-11"

    fid = f["id"]
    assert (await client.post(f"/filings/{fid}/approve", headers=auth(manager))).status_code == 200
    up = await client.post(f"/filings/{fid}/gsp/upload", headers=auth(manager),
                           json={"username": "acme", "otp": SANDBOX_OTP})  # fmt: skip
    assert up.status_code == 200 and up.json()["status"] == "uploaded", up.text
    # Record by hand: the task for 3B closes.
    r = await client.post(f"/filings/{fid}/record", headers=auth(manager), json={
        "arn": "AA291226123456X", "filed_on": str(date.today())})  # fmt: skip
    assert r.status_code == 200 and r.json()["status"] == "filed"
    assert (await client.get(f"/tasks/{task_id}", headers=auth(owner))).json()["status"] == "done"


async def test_gstr3b_bad_inputs(client: AsyncClient) -> None:  # noqa: F811
    owner, _, cid = await _setup(client)
    assert (await _prepare3b(client, owner, cid, turnover_band="huge")).status_code == 422
    assert (await _prepare3b(client, owner, cid, itc_igst="-5")).status_code == 422
    r = await client.patch(
        f"/clients/{cid}", headers=auth(owner), json={"filing_frequency": "quarterly"}
    )
    assert r.status_code == 200, r.text
    r = await _prepare3b(client, owner, cid)
    assert r.status_code == 422 and "quarter" in r.json()["detail"]
