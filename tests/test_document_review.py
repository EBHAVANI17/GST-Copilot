"""New from clients: checking files clients sent (ADR 0071)."""
# ruff: noqa: F811

from httpx import AsyncClient
from test_document_requests import PDF, PNG, _ask, _setup, _tok
from test_workspace import GSTIN_B, app, auth, client, signup  # noqa: F401


async def _upload(client: AsyncClient, tok: str, *files: tuple[str, bytes, str]) -> None:
    saved = dict(client.cookies)
    client.cookies.clear()
    r = await client.post(
        "/public/document-request/files",
        headers={"X-Upload-Token": tok},
        files=[("files", f) for f in files],
        data={"sender_name": "Mr Gupta"},
    )
    assert r.status_code == 201, r.text
    client.cookies.update(saved)


async def test_inbox_and_checking(client: AsyncClient) -> None:
    owner, cid, staff_id, staff = await _setup(client)
    other = (
        await client.post(
            "/clients", headers=auth(owner), json={"name": "Bharat Foods", "gstin": GSTIN_B}
        )
    ).json()["id"]
    await _upload(
        client, _tok(await _ask(client, owner, cid)), ("bill.pdf", PDF, "application/pdf")
    )
    await _upload(
        client,
        _tok(await _ask(client, owner, other, title="Bank statement")),
        ("stmt.pdf", PDF, "application/pdf"),
        ("photo.png", PNG, "image/png"),
    )

    inbox = (await client.get("/client-documents", headers=auth(owner))).json()
    assert [(d["client_name"], d["filename"], d["request_title"]) for d in inbox] == [
        ("Acme Traders", "bill.pdf", "Purchase invoices, Dec 2026"),  # oldest first
        ("Bharat Foods", "stmt.pdf", "Bank statement"),
        ("Bharat Foods", "photo.png", "Bank statement"),
    ]
    assert all(d["reviewed_at"] is None for d in inbox)

    # Staff who see only their own clients get only Acme's file, and cannot check Bharat's.
    await client.patch("/org", headers=auth(owner), json={"staff_client_scope": "assigned"})
    mine = (await client.get("/client-documents", headers=auth(staff))).json()
    assert [d["filename"] for d in mine] == ["bill.pdf"]
    r = await client.post(
        "/client-documents/reviewed", headers=auth(staff), json={"ids": [d["id"] for d in inbox]}
    )
    assert r.json() == {"changed": 1}

    left = (await client.get("/client-documents", headers=auth(owner))).json()
    assert [d["filename"] for d in left] == ["stmt.pdf", "photo.png"]
    done = (await client.get("/client-documents?reviewed=true", headers=auth(owner))).json()
    assert [(d["filename"], d["reviewed_by"]) for d in done] == [("bill.pdf", staff_id)]
    # The client's own list shows who checked what.
    files = (await client.get(f"/clients/{cid}/documents", headers=auth(owner))).json()
    assert files[0]["reviewed_by"] == staff_id and files[0]["reviewed_at"]

    # Checking again changes nothing; marking as new again puts it back.
    r = await client.post(
        "/client-documents/reviewed", headers=auth(owner), json={"ids": [inbox[0]["id"]]}
    )
    assert r.json() == {"changed": 0}
    r = await client.post(
        "/client-documents/reviewed",
        headers=auth(owner),
        json={"ids": [inbox[0]["id"]], "reviewed": False},
    )
    assert r.json() == {"changed": 1}
    assert len((await client.get("/client-documents", headers=auth(owner))).json()) == 3

    # A new upload lands unchecked.
    await _upload(
        client,
        _tok(await _ask(client, owner, cid, title="Sales invoices")),
        ("sales.pdf", PDF, "application/pdf"),
    )
    assert len((await client.get("/client-documents", headers=auth(owner))).json()) == 4

    # Audit trail: one entry per client.
    acts = (await client.get(f"/activity?client_id={cid}", headers=auth(owner))).json()
    summaries = [a["summary"] for a in acts]
    assert "Checked bill.pdf, sent by the client" in summaries
    assert "Marked as new again: bill.pdf, sent by the client" in summaries

    # Another firm sees nothing and can change nothing.
    boss = await signup(client, firm="Other & Co", email="boss@other.in")
    assert (await client.get("/client-documents", headers=auth(boss))).json() == []
    r = await client.post(
        "/client-documents/reviewed", headers=auth(boss), json={"ids": [d["id"] for d in inbox]}
    )
    assert r.json() == {"changed": 0}


async def test_review_limits(client: AsyncClient) -> None:
    owner, *_ = await _setup(client)
    r = await client.post("/client-documents/reviewed", headers=auth(owner), json={"ids": []})
    assert r.status_code == 422
    r = await client.post(
        "/client-documents/reviewed", headers=auth(owner), json={"ids": list(range(501))}
    )
    assert r.status_code == 422
    client.cookies.clear()
    assert (await client.get("/client-documents")).status_code == 401
