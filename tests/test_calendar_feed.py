"""Private calendar links (ADR 0066)."""

from datetime import date, timedelta

from fastapi import FastAPI
from httpx import AsyncClient
from test_workspace import GSTIN_A, GSTIN_B, add_member, app, auth, client, signup  # noqa: F401

from gst_copilot.api.calendar_feed import token_hash


def events(text: str) -> list[str]:
    lines = text.replace("\r\n ", "").split("\r\n")
    return [line[len("SUMMARY:") :] for line in lines if line.startswith("SUMMARY:")]


async def _path(client: AsyncClient, token: str, scope: str = "mine") -> str:  # noqa: F811
    r = await client.post("/calendar/link", headers=auth(token), json={"scope": scope})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["url"].endswith(".ics") and "/calendar/feed/gcf_" in body["url"]
    assert body["webcal_url"].startswith("webcal://")
    return "/calendar/feed/" + body["url"].split("/calendar/feed/", 1)[1]


async def test_link_lifecycle(client: AsyncClient, app: FastAPI) -> None:  # noqa: F811
    owner = await signup(client)
    staff_id, staff = await add_member(client, owner, "ravi@sharma.in")
    acme = (
        await client.post(
            "/clients",
            headers=auth(owner),
            json={"name": "Acme", "gstin": GSTIN_A, "assigned_to": staff_id},
        )
    ).json()
    soon = (date.today() + timedelta(days=5)).isoformat()
    for title, who in [("Ravi's 3B", staff_id), ("Owner's 1", None)]:
        r = await client.post(
            "/tasks",
            headers=auth(owner),
            json={"client_id": acme["id"], "title": title, "due_date": soon, "assignee_id": who},
        )
        assert r.status_code in (200, 201), r.text

    assert (await client.get("/calendar/link", headers=auth(staff))).json() == {
        "active": False,
        "scope": None,
        "created_at": None,
        "last_used_at": None,
        "url": None,
        "webcal_url": None,
    }
    path = await _path(client, staff)
    client.cookies.clear()  # the calendar app has no sign-in
    r = await client.get(path)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/calendar")
    assert r.headers["cache-control"].startswith("private")
    assert "REFRESH-INTERVAL;VALUE=DURATION:PT1H" in r.text
    assert events(r.text) == ["Ravi's 3B (Acme)"]  # "mine": only their own tasks

    status = (await client.get("/calendar/link", headers=auth(staff))).json()
    assert status["active"] and status["scope"] == "mine" and status["last_used_at"]
    assert status["url"] is None  # the link is shown once only

    # Only the hash is stored.
    token = path.rsplit("/", 1)[1].removesuffix(".ics")
    from sqlalchemy import select

    from gst_copilot.db.models import CalendarFeed
    from gst_copilot.db.session import get_session

    async for s in app.dependency_overrides[get_session]():
        stored = (await s.execute(select(CalendarFeed.token_hash))).scalars().all()
        assert stored == [token_hash(token)] and token not in stored

    # A new link ends the old one; "all" shows every task they can see.
    new_path = await _path(client, staff, scope="all")
    client.cookies.clear()
    assert (await client.get(path)).status_code == 404
    assert sorted(events((await client.get(new_path)).text)) == [
        "Owner's 1 (Acme)",
        "Ravi's 3B (Acme)",
    ]

    # Turning it off ends it.
    assert (await client.delete("/calendar/link", headers=auth(staff))).status_code == 204
    client.cookies.clear()
    assert (await client.get(new_path)).status_code == 404

    # Garbage and guessed links are just "not found".
    assert (await client.get("/calendar/feed/nope.ics")).status_code == 404
    assert (await client.get("/calendar/feed/gcf_" + "A" * 43 + ".ics")).status_code == 404


async def test_link_ends_with_sign_out_everywhere_and_deactivation(client: AsyncClient) -> None:  # noqa: F811
    owner = await signup(client)
    staff_id, staff = await add_member(client, owner, "ravi@sharma.in")

    path = await _path(client, staff)
    assert (await client.post("/auth/logout-all", headers=auth(staff))).status_code == 204
    client.cookies.clear()
    assert (await client.get(path)).status_code == 404

    _, staff = await add_member(client, owner, "meena@sharma.in")
    path = await _path(client, staff)
    client.cookies.clear()
    assert (await client.get(path)).status_code == 200
    meena = next(
        u
        for u in (await client.get("/org/users", headers=auth(owner))).json()
        if u["email"] == "meena@sharma.in"
    )
    r = await client.patch(
        f"/org/users/{meena['id']}", headers=auth(owner), json={"is_active": False}
    )
    assert r.status_code == 200
    client.cookies.clear()
    assert (await client.get(path)).status_code == 404


async def test_link_follows_current_permissions(client: AsyncClient) -> None:  # noqa: F811
    """A client taken away from someone drops out of their calendar at the next fetch."""
    owner = await signup(client)
    staff_id, staff = await add_member(client, owner, "ravi@sharma.in")
    soon = (date.today() + timedelta(days=3)).isoformat()
    names = {}
    for name, gstin in [("Acme", GSTIN_A), ("Bharat", GSTIN_B)]:
        c = (
            await client.post(
                "/clients",
                headers=auth(owner),
                json={"name": name, "gstin": gstin, "assigned_to": staff_id},
            )
        ).json()
        names[name] = c["id"]
        await client.post(
            "/tasks",
            headers=auth(owner),
            json={"client_id": c["id"], "title": f"{name} return", "due_date": soon},
        )
    path = await _path(client, staff, scope="all")
    client.cookies.clear()
    before = events((await client.get(path)).text)

    # Take Bharat away from Ravi (in a firm where staff see only their own clients).
    await client.patch("/org", headers=auth(owner), json={"staff_client_scope": "assigned"})
    await client.patch(
        f"/clients/{names['Bharat']}", headers=auth(owner), json={"assigned_to": None}
    )
    client.cookies.clear()
    after = events((await client.get(path)).text)
    assert "Bharat return (Bharat)" in before
    assert "Bharat return (Bharat)" not in after and "Acme return (Acme)" in after
