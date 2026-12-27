# ruff: noqa: F811  (pytest fixtures imported from test_workspace)
"""Support tickets: firms ask, platform admins answer (ADR 0049)."""

import pytest
from httpx import AsyncClient
from test_workspace import add_member, app, auth, client, signup  # noqa: F401

from gst_copilot.config import get_settings
from gst_copilot.workspace import mailer


@pytest.fixture
async def setup(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> dict[str, object]:
    s = get_settings()
    admin = await signup(client)  # owner@sharma.in runs the platform
    owner = await signup(client, firm="Rao Associates", email="owner@rao.in")
    _, staff = await add_member(client, owner, "ravi@rao.in", "staff")
    _, staff2 = await add_member(client, owner, "meena@rao.in", "staff")
    monkeypatch.setattr(s, "platform_admin_emails", "owner@sharma.in")
    monkeypatch.setattr(s, "email_backend", "memory")
    mailer.OUTBOX.clear()
    return {"admin": admin, "owner": owner, "staff": staff, "staff2": staff2}


async def test_ticket_conversation(client: AsyncClient, setup: dict) -> None:
    admin, owner, staff, staff2 = setup["admin"], setup["owner"], setup["staff"], setup["staff2"]
    r = await client.post(
        "/support/tickets",
        headers=auth(staff),
        json={
            "subject": "GSTR-1 export rejected",
            "category": "filing",
            "priority": "high",
            "body": "The portal says the JSON is invalid.",
        },
    )
    assert r.status_code == 201
    t = r.json()
    tid = t["id"]
    assert t["status"] == "open" and t["waiting_on"] == "platform"
    assert t["firm_name"] == "Rao Associates" and t["requester_email"] == "ravi@rao.in"
    assert [m["body"] for m in t["thread"]] == ["The portal says the JSON is invalid."]
    # The platform admin is emailed.
    assert mailer.OUTBOX[-1].to == "owner@sharma.in"
    assert f"#{tid}" in mailer.OUTBOX[-1].subject

    # Who sees it in the firm: the requester and admins, not other staff.
    assert len((await client.get("/support/tickets", headers=auth(staff))).json()) == 1
    assert len((await client.get("/support/tickets", headers=auth(owner))).json()) == 1
    assert (await client.get("/support/tickets", headers=auth(staff2))).json() == []
    assert (await client.get(f"/support/tickets/{tid}", headers=auth(staff2))).status_code == 404
    # Platform endpoints are hidden from everyone else.
    assert (await client.get("/platform/tickets", headers=auth(owner))).status_code == 404

    # The queue.
    counts = (await client.get("/platform/tickets/counts", headers=auth(admin))).json()
    assert counts["open"] == 1 and counts["unassigned"] == 1 and counts["urgent"] == 1
    queue = (await client.get("/platform/tickets", headers=auth(admin))).json()
    assert [q["id"] for q in queue] == [tid]
    assert (
        await client.get("/platform/tickets", headers=auth(admin), params={"q": f"#{tid}"})
    ).json()[0]["id"] == tid

    # An internal note: not shown to the firm, not emailed.
    sent = len(mailer.OUTBOX)
    r = await client.post(
        f"/platform/tickets/{tid}/messages",
        headers=auth(admin),
        json={"body": "Probably the HSN summary rounding.", "internal": True},
    )
    assert r.json()["status"] == "open" and r.json()["assignee_name"] == "Priya Sharma"
    assert len(mailer.OUTBOX) == sent
    # A reply: waits on the customer, emails the requester.
    r = await client.post(
        f"/platform/tickets/{tid}/messages",
        headers=auth(admin),
        json={"body": "Please re-export after updating."},
    )
    body = r.json()
    assert body["status"] == "waiting" and body["first_response_at"]
    assert [m["internal"] for m in body["thread"]] == [False, True, False]
    assert mailer.OUTBOX[-1].to == "ravi@rao.in"

    seen = (await client.get(f"/support/tickets/{tid}", headers=auth(staff))).json()
    assert len(seen["thread"]) == 2
    assert seen["thread"][1]["author_name"] == "Priya, GST Copilot support"
    assert seen["waiting_on"] == "customer"

    # The customer answers: back in the queue, the assignee is emailed.
    r = await client.post(
        f"/support/tickets/{tid}/messages", headers=auth(staff), json={"body": "That worked."}
    )
    assert r.json()["status"] == "open"
    assert mailer.OUTBOX[-1].to == "owner@sharma.in"
    r = await client.post(f"/support/tickets/{tid}/resolve", headers=auth(staff))
    assert r.json()["status"] == "resolved"

    # Platform side: close it; the firm's trail shows the support events.
    r = await client.patch(
        f"/platform/tickets/{tid}", headers=auth(admin), json={"status": "closed"}
    )
    assert r.json()["status"] == "closed"
    r = await client.post(
        f"/support/tickets/{tid}/messages", headers=auth(staff), json={"body": "One more"}
    )
    assert r.status_code == 409
    feed = [a["summary"] for a in (await client.get("/activity", headers=auth(owner))).json()]
    assert any("asked support: GSTR-1 export rejected" in f for f in feed)
    assert any("support replied to ticket" in f for f in feed)
    assert not any("HSN summary" in f for f in feed)

    # The firm's export includes the ticket but not the platform's internal note.
    data = (await client.get("/org/export", headers=auth(owner))).json()
    assert len(data["support_tickets"]) == 1
    assert all(not m["internal"] for m in data["support_messages"])


async def test_assign_and_validation(client: AsyncClient, setup: dict) -> None:
    admin, owner = setup["admin"], setup["owner"]
    r = await client.post(
        "/support/tickets", headers=auth(owner), json={"subject": "  ", "body": "x"}
    )
    assert r.status_code == 422
    t = (
        await client.post(
            "/support/tickets",
            headers=auth(owner),
            json={"subject": "Add more seats", "category": "billing", "body": "We need 5 more."},
        )
    ).json()
    admins = (await client.get("/platform/tickets/admins", headers=auth(admin))).json()
    assert [a["email"] for a in admins] == ["owner@sharma.in"]
    # Only a platform admin can be the assignee.
    me = (await client.get("/auth/me", headers=auth(owner))).json()["user"]["id"]
    r = await client.patch(
        f"/platform/tickets/{t['id']}", headers=auth(admin), json={"assignee_id": me}
    )
    assert r.status_code == 422
    r = await client.patch(
        f"/platform/tickets/{t['id']}",
        headers=auth(admin),
        json={"assignee_id": admins[0]["id"], "priority": "urgent"},
    )
    assert r.json()["assignee_id"] == admins[0]["id"] and r.json()["priority"] == "urgent"
    mine = await client.get("/platform/tickets", headers=auth(admin), params={"view": "mine"})
    assert [x["id"] for x in mine.json()] == [t["id"]]
    ov = (await client.get("/platform/overview", headers=auth(admin))).json()
    assert ov["kpis"]["open_tickets"] == 1
    assert ov["attention"][0]["kind"] == "tickets"
    assert (await client.get("/platform/tickets/99999", headers=auth(admin))).status_code == 404


PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


async def _ticket(client: AsyncClient, token: str) -> int:
    r = await client.post(
        "/support/tickets",
        headers=auth(token),
        json={"subject": "Upload fails", "category": "bug", "body": "See the screenshot."},
    )
    return int(r.json()["id"])


async def test_ticket_attachments(client: AsyncClient, setup: dict) -> None:
    """ADR 0055: files on tickets, checked by content, private to the ticket."""
    admin, owner, staff, staff2 = setup["admin"], setup["owner"], setup["staff"], setup["staff2"]
    tid = await _ticket(client, staff)
    r = await client.post(
        f"/support/tickets/{tid}/attachments",
        headers=auth(staff),
        files={"file": ("../../error screen.png", PNG, "image/png")},
        data={"note": "The red error"},
    )
    assert r.status_code == 201, r.text
    last = r.json()["thread"][-1]
    assert last["body"] == "The red error"
    (f,) = last["attachments"]
    assert f["filename"] == "error screen.png" and f["content_type"] == "image/png"
    assert f["size"] == len(PNG)
    assert "attached error screen.png" in mailer.OUTBOX[-1].body
    # The requester, the firm's owner and the platform can download it, always as a file.
    for who, url in (
        (staff, f"/support/tickets/{tid}/attachments/{f['id']}"),
        (owner, f"/support/tickets/{tid}/attachments/{f['id']}"),
        (admin, f"/platform/tickets/{tid}/attachments/{f['id']}"),
    ):
        d = await client.get(url, headers=auth(who))
        assert d.status_code == 200 and d.content == PNG
        assert d.headers["content-disposition"].startswith("attachment;")
        assert d.headers["x-content-type-options"] == "nosniff"
    # Another staff member of the same firm, or another firm, cannot.
    url = f"/support/tickets/{tid}/attachments/{f['id']}"
    assert (await client.get(url, headers=auth(staff2))).status_code == 404
    other = await signup(client, firm="Third Firm", email="owner@third.in")
    assert (await client.get(url, headers=auth(other))).status_code == 404
    # A file id from another ticket is not served through this one.
    tid2 = await _ticket(client, staff2)
    url2 = f"/support/tickets/{tid2}/attachments/{f['id']}"
    assert (await client.get(url2, headers=auth(staff2))).status_code == 404
    # The platform can attach too; the firm sees it.
    r = await client.post(
        f"/platform/tickets/{tid}/attachments",
        headers=auth(admin),
        files={"file": ("steps.pdf", b"%PDF-1.7\n...", "application/pdf")},
    )
    assert r.status_code == 201
    t = (await client.get(f"/support/tickets/{tid}", headers=auth(staff))).json()
    assert t["thread"][-1]["body"] == "Attached steps.pdf"
    assert t["thread"][-1]["from_platform"] is True


@pytest.mark.parametrize(
    ("name", "data", "code"),
    [
        ("page.html", b"<html><script>alert(1)</script></html>", 415),
        ("fake.png", b"<svg onload=alert(1)>", 415),
        ("notes.csv", b"<script>alert(1)</script>", 415),
        ("tool.exe", b"MZ\x90\x00", 415),
        ("empty.txt", b"", 422),
        ("big.pdf", b"%PDF-" + b"0" * (5 * 1024 * 1024), 413),
    ],
)
async def test_attachment_types_and_sizes(
    client: AsyncClient, setup: dict, name: str, data: bytes, code: int
) -> None:
    tid = await _ticket(client, setup["staff"])
    r = await client.post(
        f"/support/tickets/{tid}/attachments",
        headers=auth(setup["staff"]),
        files={"file": (name, data, "image/png")},
    )
    assert r.status_code == code, r.text


async def test_attachment_limits(client: AsyncClient, setup: dict) -> None:
    from gst_copilot.api import support

    staff = setup["staff"]
    tid = await _ticket(client, staff)
    for i in range(support.MAX_FILES_PER_TICKET):
        r = await client.post(
            f"/support/tickets/{tid}/attachments",
            headers=auth(staff),
            files={"file": (f"rows-{i}.csv", b"gstin,amount\n29ABCDE1234F1Z5,100\n", "text/csv")},
        )
        assert r.status_code == 201
    r = await client.post(
        f"/support/tickets/{tid}/attachments",
        headers=auth(staff),
        files={"file": ("one-more.csv", b"a,b\n", "text/csv")},
    )
    assert r.status_code == 409
