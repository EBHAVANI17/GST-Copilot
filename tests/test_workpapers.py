"""Review points and working papers on returns (ADR 0042)."""

import hashlib
from pathlib import Path

from httpx import AsyncClient
from test_workspace import GSTIN_B, add_member, app, auth, client, signup  # noqa: F401

SAMPLE = (Path(__file__).parent / "fixtures" / "sales_register_sample.csv").read_bytes()
SAMPLES = Path(__file__).parent.parent / "src" / "gst_copilot" / "ui" / "samples"


async def _setup(client: AsyncClient) -> tuple[str, str, str, int]:  # noqa: F811
    owner = await signup(client)
    _, manager = await add_member(client, owner, "meena@sharma.in", "manager")
    _, staff = await add_member(client, owner, "ravi@sharma.in", "staff")
    r = await client.post(
        "/clients", headers=auth(owner), json={"name": "Acme Traders", "gstin": GSTIN_B}
    )
    return owner, manager, staff, r.json()["id"]


async def test_review_points_block_approval(client: AsyncClient) -> None:  # noqa: F811
    owner, manager, staff, cid = await _setup(client)
    # Staff prepare; the manager reviews.
    r = await client.post(
        "/filings",
        headers=auth(staff),
        data={"client_id": str(cid), "period": "2026-11"},
        files={"sales_register": ("sales.csv", SAMPLE, "text/csv")},
    )
    fid = r.json()["id"]
    note = {"text": "Tie B2B total to the sales ledger <b>please</b>"}
    r = await client.post(f"/filings/{fid}/notes", headers=auth(manager), json=note)
    assert r.status_code == 201, r.text
    nid = r.json()["id"]
    assert r.json()["status"] == "open" and r.json()["author"] == "meena"
    f = (await client.get(f"/filings/{fid}", headers=auth(owner))).json()
    assert f["open_notes"] == 1
    r = await client.post(f"/filings/{fid}/approve", headers=auth(manager))
    assert r.status_code == 409 and "review point" in r.json()["detail"]

    # Another staff member who neither prepared nor raised it cannot clear it.
    _, other = await add_member(client, owner, "anjali@sharma.in", "staff")
    r = await client.post(f"/filings/{fid}/notes/{nid}/clear", headers=auth(other), json={})
    assert r.status_code == 403
    # The preparer answers and clears it.
    r = await client.post(f"/filings/{fid}/notes/{nid}/clear", headers=auth(staff),
                          json={"response": "Agreed to ledger: Rs 4,20,000."})  # fmt: skip
    assert r.status_code == 200 and r.json()["status"] == "cleared"
    assert r.json()["cleared_by"] == "ravi"
    r = await client.post(f"/filings/{fid}/notes/{nid}/clear", headers=auth(staff), json={})
    assert r.status_code == 409
    assert (await client.post(f"/filings/{fid}/approve", headers=auth(manager))).status_code == 200
    # No new points once approved: reopen first.
    r = await client.post(f"/filings/{fid}/notes", headers=auth(manager), json={"text": "Late"})
    assert r.status_code == 409

    # The working paper.
    r = await client.get(f"/filings/{fid}/workpaper", headers=auth(owner))
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    html = r.text
    assert "GSTR-1: details of outward supplies" in html and "65,160.00" in html
    assert "&lt;b&gt;please&lt;/b&gt;" in html and "<b>please</b>" not in html  # escaped
    assert "Agreed to ledger" in html and "DRAFT" not in html
    assert "Reviewed and approved" in html and "meena" in html and "ravi" in html
    body = (await client.get(f"/filings/{fid}/json", headers=auth(owner))).content
    assert hashlib.sha256(body).hexdigest() in html
    assert "Raised a review point" in html and "Approved GSTR-1" in html  # audit trail

    other_firm = await signup(client, "Other Firm", "x@other.in")
    r = await client.get(f"/filings/{fid}/workpaper", headers=auth(other_firm))
    assert r.status_code == 404
    notes = (await client.get(f"/filings/{fid}/notes", headers=auth(owner))).json()
    assert len(notes) == 1
    export = await client.get("/org/export", headers=auth(owner))
    if export.status_code == 200:
        assert len(export.json()["filing_notes"]) == 1


async def test_workpaper_for_3b_and_vat(client: AsyncClient) -> None:  # noqa: F811
    owner, _, _, cid = await _setup(client)
    r = await client.post(
        "/filings/gstr3b",
        headers=auth(owner),
        data={"client_id": str(cid), "period": "2026-11", "file_on": "2026-12-18"},
        files={"sales_register": ("sales.csv", SAMPLE, "text/csv")},
    )
    html = (await client.get(f"/filings/{r.json()['id']}/workpaper", headers=auth(owner))).text
    assert "Set-off: Table 6.1" in html and "DRAFT" in html and "GSTIN" in html

    r = await client.post("/clients", headers=auth(owner), json={
        "name": "Al Noor", "gstin": "100123456700003", "country": "AE"})  # fmt: skip
    r = await client.post(
        "/filings/vat201",
        headers=auth(owner),
        data={"client_id": str(r.json()["id"]), "period": "2026-12", "file_on": "2027-01-20"},
        files={
            "sales_register": ("s.csv", (SAMPLES / "uae_sales_register.csv").read_bytes()),
            "purchase_register": ("p.csv", (SAMPLES / "uae_purchase_register.csv").read_bytes()),
        },
    )
    html = (await client.get(f"/filings/{r.json()['id']}/workpaper", headers=auth(owner))).text
    assert "VAT 201: UAE VAT return" in html and "TRN" in html and "8,215.00" in html
