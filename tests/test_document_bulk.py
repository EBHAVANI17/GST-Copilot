"""Document requests for many clients at once (ADR 0070)."""
# ruff: noqa: F811

from typing import Any

from httpx import AsyncClient
from test_workspace import GSTIN_A, GSTIN_B, GSTIN_C, add_member, app, auth, client, signup  # noqa: F401

from gst_copilot.config import get_settings
from gst_copilot.workspace import mailer


def _mail_on(monkeypatch: Any) -> list[Any]:
    monkeypatch.setattr(get_settings(), "email_backend", "memory")
    monkeypatch.setattr(get_settings(), "app_base_url", "https://gst.example.in")
    mailer.OUTBOX.clear()
    return mailer.OUTBOX


async def _firm(client: AsyncClient) -> tuple[str, str, list[int]]:
    owner = await signup(client)
    staff_id, staff = await add_member(client, owner, "ravi@sharma.in")
    ids = []
    for name, gstin, email, lead in [
        ("Acme Traders", GSTIN_A, "a@acme.in", staff_id),
        ("Bharat Foods", GSTIN_B, None, staff_id),
        ("Chawla Metals", GSTIN_C, "c@chawla.in", None),
    ]:
        body: dict[str, Any] = {"name": name, "gstin": gstin, "assigned_to": lead}
        if email:
            body["contact_email"] = email
        ids.append((await client.post("/clients", headers=auth(owner), json=body)).json()["id"])
    return owner, staff, ids


async def test_bulk_request(client: AsyncClient, monkeypatch: Any) -> None:
    owner, staff, ids = await _firm(client)
    outbox = _mail_on(monkeypatch)
    a, b, c = ids
    # Chawla already has an open request for the same papers.
    await client.post(
        f"/clients/{c}/document-requests",
        headers=auth(owner),
        json={"title": "Annual return papers"},
    )
    outbox.clear()
    r = await client.post(
        "/document-requests/bulk",
        headers=auth(owner),
        json={
            "client_ids": [a, b, c, 999999, a],
            "title": "Annual return papers",
            "note": "FY 2025-26",
        },
    )
    assert r.status_code == 200, r.text
    got = {(i["client_name"], i["ok"], i["emailed"]): i["detail"] for i in r.json()}
    assert got == {
        ("Acme Traders", True, True): "Emailed to a@acme.in.",
        ("Bharat Foods", True, False): "Made. Not emailed: send the link from the client.",
        ("Chawla Metals", False, False): "Already asked for this; the open request was kept.",
        (None, False, False): "Not found.",
    }
    assert len(r.json()) == 4  # the repeat of Acme is dropped
    (mail,) = outbox
    assert mail.to == "a@acme.in" and mail.subject == "Sharma & Co needs Annual return papers"
    # Each client has its own link.
    ra = (await client.get(f"/clients/{a}/document-requests", headers=auth(owner))).json()
    rb = (await client.get(f"/clients/{b}/document-requests", headers=auth(owner))).json()
    la = (await client.get(f"/document-requests/{ra[0]['id']}/link", headers=auth(owner))).json()[
        "url"
    ]
    lb = (await client.get(f"/document-requests/{rb[0]['id']}/link", headers=auth(owner))).json()[
        "url"
    ]
    assert la != lb and la in mail.body

    # Without email: made, nothing sent.
    outbox.clear()
    r = await client.post(
        "/document-requests/bulk",
        headers=auth(owner),
        json={"client_ids": [a], "title": "Bank statement", "send_email": False},
    )
    assert r.json()[0]["detail"] == "Made." and outbox == []


async def test_bulk_respects_visibility_and_archive(client: AsyncClient) -> None:
    owner, staff, ids = await _firm(client)
    a, b, c = ids
    await client.patch("/org", headers=auth(owner), json={"staff_client_scope": "assigned"})
    await client.patch(f"/clients/{b}", headers=auth(owner), json={"is_active": False})
    r = await client.post(
        "/document-requests/bulk",
        headers=auth(staff),
        json={"client_ids": ids, "title": "Bank statement"},
    )
    got = [(i["client_name"], i["detail"]) for i in r.json()]
    # Staff see their own clients only; Chawla (not theirs) reads as not found.
    # Email is off in this test, so the made request says to send the link by hand.
    assert got == [
        ("Acme Traders", "Made. Not emailed: send the link from the client."),
        ("Bharat Foods", "Archived."),
        (None, "Not found."),
    ]
    other = await signup(client, firm="Other & Co", email="boss@other.in")
    r = await client.post(
        "/document-requests/bulk", headers=auth(other), json={"client_ids": ids, "title": "X bills"}
    )
    assert all(i["detail"] == "Not found." for i in r.json())
    # Limits.
    r = await client.post(
        "/document-requests/bulk",
        headers=auth(owner),
        json={"client_ids": list(range(1, 102)), "title": "Bills"},
    )
    assert r.status_code == 422
    r = await client.post(
        "/document-requests/bulk", headers=auth(owner), json={"client_ids": [], "title": "Bills"}
    )
    assert r.status_code == 422


async def test_bulk_schedule(client: AsyncClient) -> None:
    owner, staff, ids = await _firm(client)
    a, b, c = ids
    await client.put(
        f"/clients/{a}/document-schedule",
        headers=auth(owner),
        json={"title": "Old bills, {month}", "day_of_month": 3},
    )
    r = await client.put(
        "/document-schedules/bulk",
        headers=auth(owner),
        json={
            "client_ids": ids,
            "title": "Purchase and sales invoices, {month}",
            "day_of_month": 7,
        },
    )
    assert r.status_code == 200, r.text
    assert [(i["client_name"], i["detail"]) for i in r.json()] == [
        ("Acme Traders", "Replaced the earlier monthly request."),
        ("Bharat Foods", "Set up."),
        ("Chawla Metals", "Set up."),
    ]
    for cid in ids:
        sc = (await client.get(f"/clients/{cid}/document-schedule", headers=auth(owner))).json()
        assert sc["title"] == "Purchase and sales invoices, {month}" and sc["day_of_month"] == 7
        assert sc["active"] is True
