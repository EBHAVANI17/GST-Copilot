"""Reminders to clients about requested documents (ADR 0068)."""
# ruff: noqa: F811

from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import FastAPI
from httpx import AsyncClient
from test_workspace import GSTIN_A, GSTIN_B, add_member, app, auth, client, signup  # noqa: F401

from gst_copilot.config import get_settings
from gst_copilot.db.models import DocumentRequest
from gst_copilot.db.session import get_session
from gst_copilot.workspace import mailer
from gst_copilot.workspace.docreminders import MAX_AUTO, send_document_reminders

PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"


async def _setup(
    client: AsyncClient, email: str | None = "accounts@acme.in"
) -> tuple[str, int, str]:
    owner = await signup(client)
    staff_id, staff = await add_member(client, owner, "ravi@sharma.in")
    body: dict[str, Any] = {
        "name": "Acme Traders",
        "gstin": GSTIN_A,
        "assigned_to": staff_id,
        "contact_name": "Mr. Gupta",
    }
    if email:
        body["contact_email"] = email
    c = (await client.post("/clients", headers=auth(owner), json=body)).json()
    return owner, c["id"], staff


def _mail_on(monkeypatch: Any) -> list[Any]:
    """Email on (memory backend). After _setup: with email on, new members get an
    invite link rather than a temporary password."""
    monkeypatch.setattr(get_settings(), "email_backend", "memory")
    monkeypatch.setattr(get_settings(), "app_base_url", "https://gst.example.in")
    mailer.OUTBOX.clear()
    return mailer.OUTBOX


async def _ask(client: AsyncClient, token: str, cid: int, **kw: Any) -> dict[str, Any]:
    body = {"title": "Purchase invoices, Nov 2026", "note": "Both branches"} | kw
    r = await client.post(f"/clients/{cid}/document-requests", headers=auth(token), json=body)
    assert r.status_code == 201, r.text
    return r.json()


async def _shift(app: FastAPI, rid: int, **fields: datetime | None) -> None:
    async for s in app.dependency_overrides[get_session]():
        r = await s.get(DocumentRequest, rid)
        assert r is not None
        for k, v in fields.items():
            setattr(r, k, v)
        await s.commit()


async def _run(app: FastAPI, now: datetime) -> int:
    async for s in app.dependency_overrides[get_session]():
        return await send_document_reminders(s, now=now)
    raise AssertionError


async def test_remind_now(client: AsyncClient, monkeypatch: Any) -> None:
    owner, cid, staff = await _setup(client)
    outbox = _mail_on(monkeypatch)
    made = await _ask(client, owner, cid)
    assert made["auto_remind"] is True and made["can_remind"] is True
    outbox.clear()

    r = await client.post(f"/document-requests/{made['id']}/remind", headers=auth(staff))
    assert r.status_code == 200, r.text
    assert r.json()["reminders_sent"] == 1 and r.json()["last_reminder_at"]
    (mail,) = outbox
    assert mail.to == "accounts@acme.in"
    assert mail.subject == "Reminder: Sharma & Co needs Purchase invoices, Nov 2026"
    assert "Hello Mr. Gupta" in mail.body and "Their note: Both branches" in mail.body
    # The link in the email is the request's own, and it works.
    link = next(w for w in mail.body.split() if "/ui/upload.html#" in w)
    assert link == made["url"]
    tok = link.split("#", 1)[1]
    client.cookies.clear()
    assert (
        await client.get("/public/document-request", headers={"X-Upload-Token": tok})
    ).status_code == 200

    # Not twice in 12 hours.
    r = await client.post(f"/document-requests/{made['id']}/remind", headers=auth(staff))
    assert r.status_code == 429
    # Activity records who sent it.
    acts = (await client.get(f"/clients/{cid}", headers=auth(owner))).json()
    text = str(acts)
    assert "Reminded Acme Traders by email" in text


async def test_remind_refusals(client: AsyncClient, monkeypatch: Any) -> None:
    owner, cid, _ = await _setup(client, email=None)
    outbox = _mail_on(monkeypatch)
    made = await _ask(client, owner, cid)
    assert made["can_remind"] is False
    r = await client.post(f"/document-requests/{made['id']}/remind", headers=auth(owner))
    assert r.status_code == 409 and "email address" in r.json()["detail"]

    await client.patch(f"/clients/{cid}", headers=auth(owner), json={"contact_email": "a@acme.in"})
    await client.post(f"/document-requests/{made['id']}/close", headers=auth(owner))
    r = await client.post(f"/document-requests/{made['id']}/remind", headers=auth(owner))
    assert r.status_code == 409 and "ended" in r.json()["detail"]

    made2 = await _ask(client, owner, cid, title="Bank statement")
    monkeypatch.setattr(get_settings(), "email_backend", "none")
    r = await client.post(f"/document-requests/{made2['id']}/remind", headers=auth(owner))
    assert r.status_code == 409 and "Email is not set up" in r.json()["detail"]
    assert outbox == []


async def test_daily_reminders(client: AsyncClient, app: FastAPI, monkeypatch: Any) -> None:
    owner, cid, _ = await _setup(client)
    outbox = _mail_on(monkeypatch)
    made = await _ask(client, owner, cid)
    quiet = await _ask(client, owner, cid, title="Bank statement", auto_remind=False)
    assert quiet["auto_remind"] is False
    outbox.clear()
    now = datetime.now(UTC)

    # Too new: nothing yet.
    assert await _run(app, now) == 0
    # Three days on: one reminder, for the request with reminders on only.
    day = timedelta(days=1)
    assert await _run(app, now + 3 * day + timedelta(minutes=1)) == 1
    assert len(outbox) == 1 and "Purchase invoices" in outbox[0].subject
    # The same day again, or a day later: still quiet.
    assert await _run(app, now + 4 * day) == 0
    # An upload resets the quiet time.
    tok = made["url"].split("#", 1)[1]
    client.cookies.clear()
    await client.post(
        "/public/document-request/files",
        headers={"X-Upload-Token": tok},
        files=[("files", ("bill.pdf", PDF, "application/pdf"))],
    )
    await _shift(app, made["id"], last_upload_at=now + 5 * day)
    assert await _run(app, now + 7 * day) == 0
    assert await _run(app, now + 8 * day + timedelta(minutes=1)) == 1
    assert "Thank you for the 1 file sent so far" in outbox[-1].body
    # Up to MAX_AUTO in all, then no more.
    assert await _run(app, now + 11 * day + timedelta(minutes=2)) == 1
    assert await _run(app, now + 13 * day) == 0  # link expires at 14 days anyway
    assert len(outbox) == MAX_AUTO

    # A new link starts a fresh round, and the old link in earlier emails stops working.
    renewed = (
        await client.post(f"/document-requests/{made['id']}/new-link", headers=auth(owner))
    ).json()
    assert renewed["reminders_sent"] == 0
    client.cookies.clear()
    assert (
        await client.get("/public/document-request", headers={"X-Upload-Token": tok})
    ).status_code == 404


async def test_reminders_stop_when_they_should(
    client: AsyncClient, app: FastAPI, monkeypatch: Any
) -> None:
    owner, cid, staff = await _setup(client)
    outbox = _mail_on(monkeypatch)
    made = await _ask(client, owner, cid)
    later = datetime.now(UTC) + timedelta(days=4)

    # Turned off by staff.
    r = await client.patch(
        f"/document-requests/{made['id']}", headers=auth(staff), json={"auto_remind": False}
    )
    assert r.json()["auto_remind"] is False
    assert await _run(app, later) == 0
    await client.patch(
        f"/document-requests/{made['id']}", headers=auth(staff), json={"auto_remind": True}
    )
    # Expired.
    await _shift(app, made["id"], expires_at=later - timedelta(hours=1))
    assert await _run(app, later) == 0
    await _shift(app, made["id"], expires_at=later + timedelta(days=5))
    # Client archived.
    await client.patch(f"/clients/{cid}", headers=auth(owner), json={"is_active": False})
    assert await _run(app, later) == 0
    await client.patch(f"/clients/{cid}", headers=auth(owner), json={"is_active": True})
    # A link made before reminders existed (no sealed copy).
    await _shift(app, made["id"], link_sealed=None)
    assert await _run(app, later) == 0
    assert outbox == [] or all("Reminder" not in m.subject for m in outbox)


async def test_waiting_on_clients(client: AsyncClient) -> None:
    owner, cid, staff = await _setup(client)
    await _ask(client, owner, cid)
    closed = await _ask(client, owner, cid, title="Bank statement")
    await client.post(f"/document-requests/{closed['id']}/close", headers=auth(owner))
    other = (
        await client.post(
            "/clients", headers=auth(owner), json={"name": "Bharat Foods", "gstin": GSTIN_B}
        )
    ).json()
    await _ask(client, owner, other["id"], title="Sales invoices")

    rows = (await client.get("/document-requests", headers=auth(owner))).json()
    assert [(r["client_name"], r["title"]) for r in rows] == [
        ("Acme Traders", "Purchase invoices, Nov 2026"),
        ("Bharat Foods", "Sales invoices"),
    ]
    # Staff limited to their own clients see only Acme.
    await client.patch("/org", headers=auth(owner), json={"staff_client_scope": "assigned"})
    rows = (await client.get("/document-requests", headers=auth(staff))).json()
    assert [r["client_name"] for r in rows] == ["Acme Traders"]
    # Another firm sees nothing.
    boss = await signup(client, firm="Other & Co", email="boss@other.in")
    assert (await client.get("/document-requests", headers=auth(boss))).json() == []


async def test_job_route(client: AsyncClient, monkeypatch: Any) -> None:
    monkeypatch.setattr(get_settings(), "jobs_token", "t" * 32)
    r = await client.post(
        "/internal/jobs/document-reminders", headers={"Authorization": "Bearer " + "t" * 32}
    )
    assert r.status_code == 200 and "sent" in str(r.json())
    r = await client.post(
        "/internal/jobs/document-reminders", headers={"Authorization": "Bearer nope"}
    )
    assert r.status_code == 401
