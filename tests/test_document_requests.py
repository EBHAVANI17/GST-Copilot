"""Document requests: secure upload links for clients (ADR 0067)."""

from datetime import UTC, datetime, timedelta

from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select
from test_workspace import GSTIN_A, GSTIN_B, add_member, app, auth, client, signup  # noqa: F401

from gst_copilot.api.document_requests import token_hash
from gst_copilot.db.models import ClientDocument, DocumentRequest
from gst_copilot.db.session import get_session

PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
WEBP = b"RIFF\x24\x00\x00\x00WEBPVP8 " + b"\x00" * 32


async def _setup(client: AsyncClient) -> tuple[str, int, int, str]:  # noqa: F811
    owner = await signup(client)
    staff_id, staff = await add_member(client, owner, "ravi@sharma.in")
    c = (
        await client.post(
            "/clients",
            headers=auth(owner),
            json={"name": "Acme Traders", "gstin": GSTIN_A, "assigned_to": staff_id},
        )
    ).json()
    return owner, c["id"], staff_id, staff


async def _ask(client: AsyncClient, token: str, client_id: int, **kw: object) -> dict:  # noqa: F811
    body = {"title": "Purchase invoices, Dec 2026", "note": "Both branches please"} | kw
    r = await client.post(f"/clients/{client_id}/document-requests", headers=auth(token), json=body)
    assert r.status_code == 201, r.text
    return r.json()


def _tok(made: dict) -> str:
    url = made["url"]
    assert "/ui/upload.html#gdr_" in url
    return url.split("#", 1)[1]


async def test_request_upload_and_download(client: AsyncClient, app: FastAPI) -> None:  # noqa: F811
    owner, cid, staff_id, staff = await _setup(client)
    made = await _ask(client, owner, cid)
    tok = _tok(made)
    client.cookies.clear()  # the client has no account

    info = await client.get("/public/document-request", headers={"X-Upload-Token": tok})
    assert info.status_code == 200
    assert info.json() | {"expires_at": None} == {
        "firm": "Sharma & Co",
        "client": "Acme Traders",
        "title": "Purchase invoices, Dec 2026",
        "note": "Both branches please",
        "expires_at": None,
        "files_received": 0,
        "items": [],
        "max_file_mb": 10,
        "max_files_per_upload": 10,
    }

    files = [
        ("files", ("bill 1.pdf", PDF, "application/pdf")),
        ("files", ("photo.png", PNG, "image/png")),
        ("files", ("../../etc/x.webp", WEBP, "image/webp")),
    ]
    r = await client.post(
        "/public/document-request/files",
        headers={"X-Upload-Token": tok},
        files=files,
        data={"sender_name": "  Mr.  Gupta ", "note": "Rest next week"},
    )
    assert r.status_code == 201, r.text
    assert r.json() == {
        "received": ["bill 1.pdf", "photo.png", "x.webp"],  # path stripped
        "already_had": [],
        "files_received": 3,
    }
    # The same file again is not stored twice.
    r = await client.post(
        "/public/document-request/files",
        headers={"X-Upload-Token": tok},
        files=[("files", ("again.pdf", PDF, "application/pdf"))],
    )
    assert r.json() == {"received": [], "already_had": ["again.pdf"], "files_received": 3}

    # The firm sees them; the lead (staff) and the owner can download.
    docs = (await client.get(f"/clients/{cid}/documents", headers=auth(staff))).json()
    assert [d["filename"] for d in docs] == ["x.webp", "photo.png", "bill 1.pdf"] or len(docs) == 3
    pdf = next(d for d in docs if d["filename"] == "bill 1.pdf")
    assert pdf["sender_name"] == "Mr. Gupta" and pdf["sender_note"] == "Rest next week"
    assert pdf["request_title"] == "Purchase invoices, Dec 2026"
    dl = await client.get(f"/client-documents/{pdf['id']}/download", headers=auth(staff))
    assert dl.status_code == 200 and dl.content == PDF
    assert dl.headers["content-disposition"].startswith("attachment")
    assert dl.headers["x-content-type-options"] == "nosniff"

    reqs = (await client.get(f"/clients/{cid}/document-requests", headers=auth(owner))).json()
    assert reqs[0]["files"] == 3 and reqs[0]["state"] == "open" and reqs[0]["url"] is None

    # The lead was told (the owner made the request, so is not told about their own).
    bell = (await client.get("/notifications", headers=auth(staff))).json()
    items = bell["items"] if isinstance(bell, dict) else bell
    assert any(
        n["link"] == f"client:{cid}" and "Acme Traders sent 3 files" in n["title"] for n in items
    )

    # Only the hash is stored.
    async for s in app.dependency_overrides[get_session]():
        stored = (await s.execute(select(DocumentRequest.token_hash))).scalars().all()
        assert stored == [token_hash(tok)]

    # Staff cannot delete; managers and up can.
    assert (
        await client.delete(f"/client-documents/{pdf['id']}", headers=auth(staff))
    ).status_code == 403
    assert (
        await client.delete(f"/client-documents/{pdf['id']}", headers=auth(owner))
    ).status_code == 204


async def test_files_are_checked(client: AsyncClient) -> None:  # noqa: F811
    owner, cid, _, _ = await _setup(client)
    tok = _tok(await _ask(client, owner, cid))
    client.cookies.clear()
    h = {"X-Upload-Token": tok}

    async def send(name: str, data: bytes) -> int:
        r = await client.post(
            "/public/document-request/files", headers=h, files=[("files", (name, data, "x/y"))]
        )
        return r.status_code

    assert await send("evil.html", b"<html><script>alert(1)</script>") == 415
    assert await send("fake.pdf", b"<svg onload=alert(1)>") == 415  # judged by contents
    assert await send("rates.csv", b"<script>x</script>") == 415
    assert await send("empty.pdf", b"") == 422
    assert await send("big.pdf", b"%PDF-" + b"0" * (10 * 1024 * 1024)) == 413
    # One bad file stops the whole upload: nothing half-stored.
    r = await client.post(
        "/public/document-request/files",
        headers=h,
        files=[("files", ("ok.pdf", PDF, "application/pdf")), ("files", ("bad.exe", b"MZ", "x"))],
    )
    assert r.status_code == 415
    info = (await client.get("/public/document-request", headers=h)).json()
    assert info["files_received"] == 0
    too_many = [("files", (f"f{i}.csv", f"a,{i}\n".encode(), "text/csv")) for i in range(11)]
    r = await client.post("/public/document-request/files", headers=h, files=too_many)
    assert r.status_code == 422


async def test_link_endings(client: AsyncClient, app: FastAPI) -> None:  # noqa: F811
    owner, cid, _, staff = await _setup(client)
    gone = {"X-Upload-Token": "gdr_" + "A" * 43}
    client.cookies.clear()
    assert (await client.get("/public/document-request", headers=gone)).status_code == 404
    assert (
        await client.get("/public/document-request", headers={"X-Upload-Token": "x"})
    ).status_code == 404
    assert (await client.get("/public/document-request")).status_code == 422  # no token

    # Closed: ends at once.
    made = await _ask(client, owner, cid)
    tok = _tok(made)
    r = await client.post(f"/document-requests/{made['id']}/close", headers=auth(staff))
    assert r.json()["state"] == "closed"
    client.cookies.clear()
    assert (
        await client.get("/public/document-request", headers={"X-Upload-Token": tok})
    ).status_code == 404

    # A new link reopens the request; the old link stays dead.
    renewed = (
        await client.post(f"/document-requests/{made['id']}/new-link", headers=auth(owner))
    ).json()
    new_tok = _tok(renewed)
    assert renewed["state"] == "open" and new_tok != tok
    client.cookies.clear()
    assert (
        await client.get("/public/document-request", headers={"X-Upload-Token": tok})
    ).status_code == 404
    assert (
        await client.get("/public/document-request", headers={"X-Upload-Token": new_tok})
    ).status_code == 200

    # Expired: ends.
    async for s in app.dependency_overrides[get_session]():
        r_ = await s.get(DocumentRequest, made["id"])
        assert r_ is not None
        r_.expires_at = datetime.now(UTC) - timedelta(minutes=1)
        await s.commit()
    assert (
        await client.get("/public/document-request", headers={"X-Upload-Token": new_tok})
    ).status_code == 404
    reqs = (await client.get(f"/clients/{cid}/document-requests", headers=auth(owner))).json()
    assert reqs[0]["state"] == "expired"

    # Archived client: its links end, and no new request can be made.
    fresh = _tok(await _ask(client, owner, cid, title="Bank statement"))
    assert (
        await client.patch(f"/clients/{cid}", headers=auth(owner), json={"is_active": False})
    ).status_code == 200
    client.cookies.clear()
    assert (
        await client.get("/public/document-request", headers={"X-Upload-Token": fresh})
    ).status_code == 404
    r = await client.post(
        f"/clients/{cid}/document-requests", headers=auth(owner), json={"title": "More bills"}
    )
    assert r.status_code == 409


async def test_other_firms_and_hidden_clients_cannot_see(client: AsyncClient) -> None:  # noqa: F811
    owner, cid, _, staff = await _setup(client)
    tok = _tok(await _ask(client, owner, cid))
    client.cookies.clear()
    await client.post(
        "/public/document-request/files",
        headers={"X-Upload-Token": tok},
        files=[("files", ("bill.pdf", PDF, "application/pdf"))],
    )
    docs = (await client.get(f"/clients/{cid}/documents", headers=auth(owner))).json()
    doc_id = docs[0]["id"]

    other = await signup(client, firm="Other & Co", email="boss@other.in")
    assert (await client.get(f"/clients/{cid}/documents", headers=auth(other))).status_code == 404
    assert (
        await client.get(f"/client-documents/{doc_id}/download", headers=auth(other))
    ).status_code == 404

    # A firm that limits staff to their own clients: another staff member sees nothing.
    await client.patch("/org", headers=auth(owner), json={"staff_client_scope": "assigned"})
    _, meena = await add_member(client, owner, "meena@sharma.in")
    assert (
        await client.get(f"/client-documents/{doc_id}/download", headers=auth(meena))
    ).status_code == 404
    assert (
        await client.get(f"/client-documents/{doc_id}/download", headers=auth(staff))
    ).status_code == 200


async def test_storage_cap(client: AsyncClient, monkeypatch) -> None:  # noqa: F811, ANN001
    from gst_copilot.config import get_settings

    owner, cid, _, _ = await _setup(client)
    tok = _tok(await _ask(client, owner, cid))
    monkeypatch.setattr(get_settings(), "client_documents_max_mb", 0)
    client.cookies.clear()
    r = await client.post(
        "/public/document-request/files",
        headers={"X-Upload-Token": tok},
        files=[("files", ("bill.pdf", PDF, "application/pdf"))],
    )
    assert r.status_code == 409 and "no more room" in r.json()["detail"]


def test_models_registered() -> None:
    from gst_copilot.db.models import WORKSPACE_TABLES

    names = {t.name for t in WORKSPACE_TABLES}
    assert {"document_requests", "client_documents"} <= names
    assert ClientDocument.__table__.c.data.type.__class__.__name__ == "LargeBinary"


async def test_export_and_retention(client: AsyncClient, app: FastAPI) -> None:  # noqa: F811
    from gst_copilot.workspace.retention import purge_expired

    owner, cid, _, _ = await _setup(client)
    tok = _tok(await _ask(client, owner, cid))
    client.cookies.clear()
    await client.post(
        "/public/document-request/files",
        headers={"X-Upload-Token": tok},
        files=[("files", ("bill.pdf", PDF, "application/pdf"))],
    )
    data = (await client.get("/org/export", headers=auth(owner))).json()
    assert len(data["document_requests"]) == 1
    assert "token_hash" not in data["document_requests"][0]
    assert "link_sealed" not in data["document_requests"][0]
    assert data["document_schedules"] == []
    assert data["client_documents"][0]["filename"] == "bill.pdf"
    assert "data" not in data["client_documents"][0]  # listed, not included

    # No firm retention: files stay, however old (another firm's setting is irrelevant).
    async for s in app.dependency_overrides[get_session]():
        counts = await purge_expired(s, now=datetime.now(UTC) + timedelta(days=3000))
        assert counts["client_documents"] == 0
        assert counts["document_requests"] == 1  # the request ended long before
        assert len((await s.execute(select(ClientDocument))).scalars().all()) == 1
    # A firm that keeps data 365 days: older files go.
    from gst_copilot.db.models import Organization

    async for s in app.dependency_overrides[get_session]():
        org = (await s.execute(select(Organization))).scalars().first()
        assert org is not None
        org.retention_days = 365
        await s.commit()
        counts = await purge_expired(s, now=datetime.now(UTC) + timedelta(days=400))
        assert counts["client_documents"] == 1
