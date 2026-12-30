"""Monthly document requests (ADR 0069)."""
# ruff: noqa: F811

from datetime import UTC, date, datetime
from typing import Any

from fastapi import FastAPI
from httpx import AsyncClient
from test_workspace import GSTIN_A, add_member, app, auth, client, signup  # noqa: F401

from gst_copilot.config import get_settings
from gst_copilot.db.session import get_session
from gst_copilot.workspace import mailer
from gst_copilot.workspace.docschedule import previous_month, run_schedules, title_for

TEMPLATE = "Purchase and sales invoices, {month}"


def test_month_title() -> None:
    assert previous_month(date(2027, 1, 5)) == date(2026, 12, 1)
    assert previous_month(date(2026, 12, 30)) == date(2026, 11, 1)
    assert title_for(TEMPLATE, date(2027, 1, 5)) == "Purchase and sales invoices, Dec 2026"
    assert title_for("Bank statement", date(2027, 1, 5)) == "Bank statement"


async def _setup(
    client: AsyncClient, email: str | None = "accounts@acme.in"
) -> tuple[str, int, str, int]:
    owner = await signup(client)
    staff_id, staff = await add_member(client, owner, "ravi@sharma.in")
    body: dict[str, Any] = {"name": "Acme Traders", "gstin": GSTIN_A, "assigned_to": staff_id}
    if email:
        body["contact_email"] = email
    c = (await client.post("/clients", headers=auth(owner), json=body)).json()
    return owner, c["id"], staff, staff_id


def _mail_on(monkeypatch: Any) -> list[Any]:
    monkeypatch.setattr(get_settings(), "email_backend", "memory")
    monkeypatch.setattr(get_settings(), "app_base_url", "https://gst.example.in")
    mailer.OUTBOX.clear()
    return mailer.OUTBOX


async def _run(app: FastAPI, when: datetime) -> dict[str, int]:
    async for s in app.dependency_overrides[get_session]():
        return await run_schedules(s, now=when)
    raise AssertionError


async def _put(client: AsyncClient, token: str, cid: int, **kw: Any) -> Any:
    body = {"title": TEMPLATE, "note": "Both branches", "day_of_month": 5} | kw
    return await client.put(f"/clients/{cid}/document-schedule", headers=auth(token), json=body)


async def test_monthly_request_is_made_and_emailed(
    client: AsyncClient, app: FastAPI, monkeypatch: Any
) -> None:
    owner, cid, staff, _ = await _setup(client)
    outbox = _mail_on(monkeypatch)
    assert (
        await client.get(f"/clients/{cid}/document-schedule", headers=auth(staff))
    ).json() is None
    r = await _put(client, staff, cid)
    assert r.status_code == 200, r.text
    sched = r.json()
    assert sched["day_of_month"] == 5 and sched["active"] is True and sched["next_run"]
    assert sched["next_title"].startswith("Purchase and sales invoices, ")

    # 10 January 2027: December's papers are asked for and emailed.
    out = await _run(app, datetime(2027, 1, 10, 5, tzinfo=UTC))
    assert out == {"created": 1, "emailed": 1, "skipped": 0}
    (mail,) = outbox
    assert mail.to == "accounts@acme.in"
    assert mail.subject == "Sharma & Co needs Purchase and sales invoices, Dec 2026"
    assert "ignore this email" not in mail.body and "Their note: Both branches" in mail.body
    reqs = (await client.get(f"/clients/{cid}/document-requests", headers=auth(staff))).json()
    assert [q["title"] for q in reqs] == ["Purchase and sales invoices, Dec 2026"]
    assert reqs[0]["auto_remind"] is True and reqs[0]["created_by"] is None

    # The link in the email is the one staff can show again, and it works.
    link = next(w for w in mail.body.split() if "/ui/upload.html#" in w)
    shown = (
        await client.get(f"/document-requests/{reqs[0]['id']}/link", headers=auth(staff))
    ).json()
    assert shown["url"] == link
    tok = link.split("#", 1)[1]
    client.cookies.clear()
    assert (
        await client.get("/public/document-request", headers={"X-Upload-Token": tok})
    ).status_code == 200

    # The lead is told in the bell.
    bell = (await client.get("/notifications", headers=auth(staff))).json()
    items = bell["items"] if isinstance(bell, dict) else bell
    assert any("Monthly request made: Acme Traders" in n["title"] for n in items)

    # Same month again: nothing. Next month: January's.
    assert (await _run(app, datetime(2027, 1, 20, tzinfo=UTC)))["created"] == 0
    assert (await _run(app, datetime(2027, 2, 4, tzinfo=UTC)))["created"] == 0  # before day 5
    assert (await _run(app, datetime(2027, 2, 5, tzinfo=UTC)))["created"] == 1
    assert outbox[-1].subject.endswith("Jan 2027")


async def test_no_email_address_tells_the_team(
    client: AsyncClient, app: FastAPI, monkeypatch: Any
) -> None:
    owner, cid, staff, _ = await _setup(client, email=None)
    outbox = _mail_on(monkeypatch)
    await _put(client, owner, cid)
    out = await _run(app, datetime(2027, 1, 10, tzinfo=UTC))
    assert out == {"created": 1, "emailed": 0, "skipped": 0} and outbox == []
    bell = (await client.get("/notifications", headers=auth(staff))).json()
    items = bell["items"] if isinstance(bell, dict) else bell
    assert any("send the link from the client panel" in n["body"] for n in items)


async def test_skips_and_pauses(client: AsyncClient, app: FastAPI, monkeypatch: Any) -> None:
    owner, cid, staff, _ = await _setup(client)
    _mail_on(monkeypatch)
    await _put(client, owner, cid)
    # Already asked by hand under the same title: no duplicate.
    r = await client.post(
        f"/clients/{cid}/document-requests",
        headers=auth(owner),
        json={"title": "Purchase and sales invoices, Dec 2026", "days": 60},
    )
    assert r.status_code == 201
    out = await _run(app, datetime(2027, 1, 10, tzinfo=UTC))
    assert out == {"created": 0, "emailed": 0, "skipped": 1}

    # Paused: nothing.
    r = await _put(client, staff, cid, active=False)
    assert r.json()["next_run"] is None
    assert (await _run(app, datetime(2027, 2, 10, tzinfo=UTC)))["created"] == 0
    # Archived client: nothing.
    await _put(client, staff, cid, active=True)
    await client.patch(f"/clients/{cid}", headers=auth(owner), json={"is_active": False})
    assert (await _run(app, datetime(2027, 3, 10, tzinfo=UTC)))["created"] == 0
    # Archived clients cannot get a schedule; restored ones can.
    assert (await _put(client, owner, cid)).status_code == 409
    await client.patch(f"/clients/{cid}", headers=auth(owner), json={"is_active": True})
    # Stopped: gone.
    r = await client.delete(f"/clients/{cid}/document-schedule", headers=auth(staff))
    assert r.status_code == 204
    assert (
        await client.get(f"/clients/{cid}/document-schedule", headers=auth(staff))
    ).json() is None
    assert (await _run(app, datetime(2027, 4, 10, tzinfo=UTC)))["created"] == 0


async def test_set_up_after_the_day_starts_next_month(client: AsyncClient, app: FastAPI) -> None:
    owner, cid, _, _ = await _setup(client)
    today = datetime.now(UTC)
    if today.day == 1:  # nothing is "after the day" on the 1st
        return
    r = await _put(client, owner, cid, day_of_month=1)
    assert r.json()["last_run_month"] == today.strftime("%Y-%m")
    assert (await _run(app, today))["created"] == 0


async def test_link_and_schedule_access(client: AsyncClient) -> None:
    owner, cid, _, _ = await _setup(client)
    made = (
        await client.post(
            f"/clients/{cid}/document-requests",
            headers=auth(owner),
            json={"title": "Bank statement"},
        )
    ).json()
    assert (await client.get(f"/document-requests/{made['id']}/link", headers=auth(owner))).json()[
        "url"
    ] == made["url"]
    other = await signup(client, firm="Other & Co", email="boss@other.in")
    assert (
        await client.get(f"/document-requests/{made['id']}/link", headers=auth(other))
    ).status_code == 404
    assert (await _put(client, other, cid)).status_code == 404
    await client.post(f"/document-requests/{made['id']}/close", headers=auth(owner))
    assert (
        await client.get(f"/document-requests/{made['id']}/link", headers=auth(owner))
    ).status_code == 409
    # Validation: day 29 to 31 would skip short months.
    assert (await _put(client, owner, cid, day_of_month=31)).status_code == 422
