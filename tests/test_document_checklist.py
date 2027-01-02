"""Checklists inside document requests (ADR 0072)."""
# ruff: noqa: F811

from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import update
from test_document_bulk import _mail_on
from test_document_requests import PDF, PNG, _setup, _tok
from test_workspace import GSTIN_B, app, auth, client, signup  # noqa: F401

from gst_copilot.api.document_requests import clean_items
from gst_copilot.db.models import DocumentRequest, DocumentSchedule
from gst_copilot.db.session import get_session
from gst_copilot.workspace.docreminders import send_document_reminders
from gst_copilot.workspace.docschedule import run_schedules

ITEMS = ["Sales invoices", "Purchase invoices", "Bank statement"]


async def _upload(client: AsyncClient, tok: str, item: str, *files: tuple[str, bytes, str]) -> Any:
    saved = dict(client.cookies)
    client.cookies.clear()
    r = await client.post(
        "/public/document-request/files",
        headers={"X-Upload-Token": tok},
        files=[("files", f) for f in files],
        data={"item": item},
    )
    client.cookies.update(saved)
    return r


def test_clean_items() -> None:
    assert clean_items(["  Sales   invoices ", "", "sales invoices", "Bank", "x" * 150]) == [
        "Sales invoices",
        "Bank",
        "x" * 120,
    ]


async def test_checklist_request_and_uploads(client: AsyncClient) -> None:
    owner, cid, *_ = await _setup(client)
    made = await client.post(
        f"/clients/{cid}/document-requests",
        headers=auth(owner),
        json={"title": "December papers", "items": ITEMS + ["  bank STATEMENT ", " "]},
    )
    assert made.status_code == 201, made.text
    body = made.json()
    assert [i["name"] for i in body["items"]] == ITEMS  # tidied, repeat dropped
    assert body["missing"] == ITEMS
    tok = _tok(body)

    info = (await client.get("/public/document-request", headers={"X-Upload-Token": tok})).json()
    assert info["items"] == [{"name": i, "files": 0} for i in ITEMS]

    r = await _upload(
        client,
        tok,
        "Sales invoices",
        ("s1.pdf", PDF, "application/pdf"),
        ("s2.png", PNG, "image/png"),
    )
    assert r.status_code == 201, r.text
    r = await _upload(
        client, tok, "", ("other.pdf", PDF + b"x", "application/pdf")
    )  # something else
    assert r.status_code == 201
    r = await _upload(client, tok, "Salary slips", ("z.pdf", PDF + b"z", "application/pdf"))
    assert r.status_code == 422 and "from the list" in r.json()["detail"]

    info = (await client.get("/public/document-request", headers={"X-Upload-Token": tok})).json()
    assert info["items"][0] == {"name": "Sales invoices", "files": 2}
    assert info["files_received"] == 3

    reqs = (await client.get(f"/clients/{cid}/document-requests", headers=auth(owner))).json()
    assert reqs[0]["files"] == 3
    assert reqs[0]["missing"] == ["Purchase invoices", "Bank statement"]
    docs = (await client.get(f"/clients/{cid}/documents", headers=auth(owner))).json()
    assert sorted((d["filename"], d["item"]) for d in docs) == [
        ("other.pdf", None),
        ("s1.pdf", "Sales invoices"),
        ("s2.png", "Sales invoices"),
    ]
    inbox = (await client.get("/client-documents", headers=auth(owner))).json()
    assert {d["item"] for d in inbox} == {"Sales invoices", None}
    waiting = (await client.get("/document-requests", headers=auth(owner))).json()
    assert waiting[0]["missing"] == ["Purchase invoices", "Bank statement"]

    # Too many items, or an item too long, is refused.
    r = await client.post(
        f"/clients/{cid}/document-requests",
        headers=auth(owner),
        json={"title": "Too much", "items": [f"Item {n}" for n in range(21)]},
    )
    assert r.status_code == 422


async def test_reminders_list_missing_and_stop_when_complete(
    client: AsyncClient, app: FastAPI, monkeypatch: Any
) -> None:
    owner, cid, *_ = await _setup(client)
    await client.patch(f"/clients/{cid}", headers=auth(owner), json={"contact_email": "a@acme.in"})
    outbox = _mail_on(monkeypatch)
    made = (
        await client.post(
            f"/clients/{cid}/document-requests",
            headers=auth(owner),
            json={"title": "December papers", "items": ITEMS},
        )
    ).json()
    tok = _tok(made)
    await _upload(client, tok, "Sales invoices", ("s1.pdf", PDF, "application/pdf"))

    async def age(days: int) -> None:
        past = datetime.now(UTC) - timedelta(days=days)
        async for s in app.dependency_overrides[get_session]():
            await s.execute(
                update(DocumentRequest)
                .where(DocumentRequest.id == made["id"])
                .values(created_at=past, last_upload_at=past, last_reminder_at=None)
            )
            await s.commit()
            assert await send_document_reminders(s) in (0, 1)

    outbox.clear()
    await age(4)
    (mail,) = outbox
    assert "Still needed:\n  - Purchase invoices\n  - Bank statement\n" in mail.body
    assert "Already received, thank you:\n  - Sales invoices\n" in mail.body

    # Once every item has something, automatic reminders stop.
    await _upload(client, tok, "Purchase invoices", ("p.pdf", PDF + b"p", "application/pdf"))
    await _upload(client, tok, "Bank statement", ("b.pdf", PDF + b"b", "application/pdf"))
    outbox.clear()
    await age(8)
    assert outbox == []
    req = (await client.get(f"/clients/{cid}/document-requests", headers=auth(owner))).json()[0]
    assert req["missing"] == []


async def test_checklists_in_bulk_and_monthly(client: AsyncClient, app: FastAPI) -> None:
    owner, cid, *_ = await _setup(client)
    other = (
        await client.post(
            "/clients", headers=auth(owner), json={"name": "Bharat Foods", "gstin": GSTIN_B}
        )
    ).json()["id"]
    r = await client.post(
        "/document-requests/bulk",
        headers=auth(owner),
        json={
            "client_ids": [cid, other],
            "title": "Annual return papers",
            "items": ["Trial balance", "Fixed assets list"],
        },
    )
    assert all(i["ok"] for i in r.json())
    for c in (cid, other):
        req = (await client.get(f"/clients/{c}/document-requests", headers=auth(owner))).json()[0]
        assert req["missing"] == ["Trial balance", "Fixed assets list"]

    sc = await client.put(
        f"/clients/{cid}/document-schedule",
        headers=auth(owner),
        json={"title": "Papers for {month}", "items": ["Sales register", "Purchase register"]},
    )
    assert sc.json()["items"] == ["Sales register", "Purchase register"]
    r = await client.put(
        "/document-schedules/bulk",
        headers=auth(owner),
        json={"client_ids": [other], "title": "Papers for {month}", "items": ["Bank statement"]},
    )
    assert r.json()[0]["ok"]
    got = (await client.get(f"/clients/{other}/document-schedule", headers=auth(owner))).json()
    assert got["items"] == ["Bank statement"]
    # The monthly run copies the checklist onto the new request.
    async for s in app.dependency_overrides[get_session]():
        await s.execute(update(DocumentSchedule).values(day_of_month=1, last_run_month=None))
        await s.commit()
        await run_schedules(s)
    reqs = (await client.get(f"/clients/{other}/document-requests", headers=auth(owner))).json()
    assert any(r["missing"] == ["Bank statement"] for r in reqs)

    boss = await signup(client, firm="Other & Co", email="boss@other.in")
    assert (
        await client.get(f"/clients/{cid}/document-schedule", headers=auth(boss))
    ).status_code == 404
