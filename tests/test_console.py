# ruff: noqa: F811  (pytest fixtures imported from test_workspace)
"""Admin console: quick search and firm notes (ADR 0051)."""

import pytest
from httpx import AsyncClient
from test_workspace import add_member, app, auth, client, signup  # noqa: F401

from gst_copilot.config import get_settings


@pytest.fixture
async def setup(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> dict[str, object]:
    admin = await signup(client)  # owner@sharma.in runs the platform
    rao = await signup(client, firm="Rao Associates", email="owner@rao.in")
    await add_member(client, rao, "meena@rao.in", "staff")
    monkeypatch.setattr(get_settings(), "platform_admin_emails", "owner@sharma.in")
    return {"admin": admin, "rao": rao}


async def test_quick_search(client: AsyncClient, setup: dict) -> None:
    admin, rao = setup["admin"], setup["rao"]
    assert (await client.get("/platform/search?q=rao", headers=auth(rao))).status_code == 404
    t = (
        await client.post(
            "/support/tickets",
            headers=auth(rao),
            json={"subject": "Rao cannot export", "body": "Help"},
        )
    ).json()
    r = (await client.get("/platform/search", headers=auth(admin), params={"q": "rao"})).json()
    assert [f["title"] for f in r["firms"]] == ["Rao Associates"]
    assert {u["subtitle"].split(" · ")[0] for u in r["users"]} == {"owner@rao.in", "meena@rao.in"}
    assert [x["id"] for x in r["tickets"]] == [t["id"]]
    r = (
        await client.get("/platform/search", headers=auth(admin), params={"q": f"#{t['id']}"})
    ).json()
    assert [x["id"] for x in r["tickets"]] == [t["id"]]
    r = (await client.get("/platform/search", headers=auth(admin), params={"q": "%"})).json()
    assert len(r["firms"]) <= 6  # wildcards are not special


async def test_firm_notes_are_private(client: AsyncClient, setup: dict) -> None:
    admin, rao = setup["admin"], setup["rao"]
    firms = (await client.get("/platform/firms", headers=auth(admin))).json()
    fid = next(f["id"] for f in firms if f["name"] == "Rao Associates")
    url = f"/platform/firms/{fid}/notes"
    assert (await client.get(url, headers=auth(rao))).status_code == 404
    a = await client.post(url, headers=auth(admin), json={"body": "Renewal due in March"})
    assert a.status_code == 201 and a.json()["author_name"] == "Priya Sharma"
    b = (await client.post(url, headers=auth(admin), json={"body": "Wants GSTR-9"})).json()
    assert (await client.post(url, headers=auth(admin), json={"body": "   "})).status_code == 422
    r = await client.patch(f"{url}/{a.json()['id']}", headers=auth(admin), json={"pinned": True})
    assert r.json()["pinned"] is True
    notes = (await client.get(url, headers=auth(admin))).json()
    assert [n["body"] for n in notes] == ["Renewal due in March", "Wants GSTR-9"]  # pinned first
    # Not part of the firm's own data export.
    export = await client.get("/org/export", headers=auth(rao))
    assert "Renewal due in March" not in export.text
    assert (await client.delete(f"{url}/{b['id']}", headers=auth(admin))).status_code == 204
    assert (await client.delete(f"{url}/{b['id']}", headers=auth(admin))).status_code == 404
    assert (await client.get("/platform/firms/99999/notes", headers=auth(admin))).status_code == 404
