# ruff: noqa: F811  (pytest fixtures imported from test_workspace)
"""ADR 0057: in-app notifications. Who hears about what, and only within the firm."""

from typing import Any

from httpx import AsyncClient
from test_filings import _prepare, _setup
from test_workspace import GSTIN_A, add_member, app, auth, client, signup  # noqa: F401


async def inbox(client: AsyncClient, token: str, **params: Any) -> dict[str, Any]:
    r = await client.get("/notifications", headers=auth(token), params=params)
    assert r.status_code == 200, r.text
    return dict(r.json())


async def test_task_assignment_review_and_comments(client: AsyncClient) -> None:
    owner = await signup(client)
    ravi_id, ravi = await add_member(client, owner, "ravi@sharma.in")
    _, meena = await add_member(client, owner, "meena@sharma.in", "manager")
    c = (
        await client.post("/clients", headers=auth(owner), json={"name": "Acme", "gstin": GSTIN_A})
    ).json()
    t = (
        await client.post(
            "/tasks",
            headers=auth(owner),
            json={"client_id": c["id"], "title": "Reconcile 2B", "assignee_id": ravi_id},
        )
    ).json()
    box = await inbox(client, ravi)
    assert box["unread"] == 1
    (n,) = box["items"]
    assert n["kind"] == "task.assigned" and n["link"] == f"task:{t['id']}"
    assert n["title"] == 'Priya Sharma assigned you "Reconcile 2B"' and n["body"] == "Acme"
    assert n["actor_name"] == "Priya Sharma" and n["read"] is False
    # Nobody hears about their own action.
    assert (await inbox(client, owner))["unread"] == 0

    # Ravi sends it for review: the managers, admins and owners hear, not Ravi.
    r = await client.patch(f"/tasks/{t['id']}", headers=auth(ravi), json={"status": "review"})
    assert r.status_code == 200, r.text
    assert (await inbox(client, meena))["items"][0]["kind"] == "task.review"
    assert (await inbox(client, owner))["items"][0]["kind"] == "task.review"
    assert (await inbox(client, ravi))["unread"] == 1

    # A comment reaches the assignee and the creator; a reply reaches the commenter.
    await client.post(f"/tasks/{t['id']}/comments", headers=auth(meena), json={"body": "Check B2B"})
    ravi_box = await inbox(client, ravi)
    assert ravi_box["items"][0]["kind"] == "task.comment"
    assert ravi_box["items"][0]["body"] == "Check B2B"
    await client.post(f"/tasks/{t['id']}/comments", headers=auth(ravi), json={"body": "Done"})
    assert (await inbox(client, meena))["items"][0]["body"] == "Done"

    # Marked done by a manager: the assignee hears.
    await client.patch(f"/tasks/{t['id']}", headers=auth(owner), json={"status": "done"})
    assert (await inbox(client, ravi))["items"][0]["kind"] == "task.done"

    # Reading: one, then all.
    box = await inbox(client, ravi)
    first = box["items"][0]["id"]
    r = await client.post("/notifications/read", headers=auth(ravi), json={"ids": [first]})
    assert r.status_code == 204
    after = await inbox(client, ravi)
    assert after["unread"] == box["unread"] - 1
    assert next(i for i in after["items"] if i["id"] == first)["read"] is True
    assert (await inbox(client, ravi, unread_only=True))["items"][0]["id"] != first
    await client.post("/notifications/read", headers=auth(ravi), json={})
    assert (await inbox(client, ravi))["unread"] == 0


async def test_notifications_are_private(client: AsyncClient) -> None:
    owner = await signup(client)
    ravi_id, ravi = await add_member(client, owner, "ravi@sharma.in")
    c = (
        await client.post("/clients", headers=auth(owner), json={"name": "Acme", "gstin": GSTIN_A})
    ).json()
    await client.post(
        "/tasks",
        headers=auth(owner),
        json={"client_id": c["id"], "title": "File 3B", "assignee_id": ravi_id},
    )
    rao = await signup(client, firm="Rao Associates", email="owner@rao.in")
    assert (await inbox(client, rao))["items"] == []
    # Marking someone else's notification read does nothing to it.
    nid = (await inbox(client, ravi))["items"][0]["id"]
    await client.post("/notifications/read", headers=auth(rao), json={"ids": [nid]})
    await client.post("/notifications/read", headers=auth(owner), json={"ids": [nid]})
    assert (await inbox(client, ravi))["unread"] == 1
    client.cookies.clear()  # the test client keeps the last sign-in's cookie
    assert (await client.get("/notifications")).status_code == 401


async def test_filing_review_flow(client: AsyncClient) -> None:
    owner, manager, cid = await _setup(client)
    f = await _prepare(client, manager, cid)
    box = await inbox(client, owner)
    assert box["items"][0]["kind"] == "filing.review"
    assert box["items"][0]["link"] == f"filing:{f['id']}"
    assert "ready for review" in box["items"][0]["title"]
    r = await client.post(
        f"/filings/{f['id']}/notes", headers=auth(owner), json={"text": "Check B2CS rate"}
    )
    assert r.status_code == 201, r.text
    m = await inbox(client, manager)
    assert m["items"][0]["kind"] == "filing.note" and m["items"][0]["body"] == "Check B2CS rate"


# --- quick search (Ctrl+K) -------------------------------------------------------


async def test_quick_search_respects_access(client: AsyncClient) -> None:
    from test_workspace import GSTIN_B, GSTIN_C

    owner = await signup(client)
    ravi_id, ravi = await add_member(client, owner, "ravi@sharma.in")

    async def new_client(name: str, gstin: str, **extra: Any) -> int:
        r = await client.post(
            "/clients", headers=auth(owner), json={"name": name, "gstin": gstin, **extra}
        )
        assert r.status_code == 201, r.text
        return int(r.json()["id"])

    acme = await new_client("Acme Textiles", GSTIN_A, assigned_to=ravi_id)
    await new_client("Acme Foods", GSTIN_B)
    await new_client("Bharat 100% Steel", GSTIN_C)
    await client.post(
        "/tasks",
        headers=auth(owner),
        json={"client_id": acme, "title": "Acme GSTR-1 November"},
    )

    async def find(token: str, q: str) -> list[dict[str, Any]]:
        r = await client.get("/search", headers=auth(token), params={"q": q})
        assert r.status_code == 200, r.text
        return list(r.json())

    hits = await find(owner, "acme")
    assert {(h["kind"], h["title"]) for h in hits} == {
        ("client", "Acme Foods"),
        ("client", "Acme Textiles"),
        ("task", "Acme GSTR-1 November"),
    }
    assert (await find(owner, GSTIN_A.lower()))[0]["title"] == "Acme Textiles"
    # % and _ are searched for, not treated as wildcards.
    assert [h["title"] for h in await find(owner, "100%")] == ["Bharat 100% Steel"]
    assert await find(owner, "a_m") == []

    # With "assigned clients only", staff find just their own.
    await client.patch("/org", headers=auth(owner), json={"staff_client_scope": "assigned"})
    titles = {h["title"] for h in await find(ravi, "acme")}
    assert titles == {"Acme Textiles", "Acme GSTR-1 November"}
    assert await find(ravi, "bharat") == []
    # Another firm finds nothing of ours; a one-letter query is refused.
    rao = await signup(client, firm="Rao Associates", email="owner@rao.in")
    assert await find(rao, "acme") == []
    r = await client.get("/search", headers=auth(owner), params={"q": "a"})
    assert r.status_code == 422
