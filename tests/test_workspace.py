"""Multi-user firm workspace (M7, ADR 0030): accounts, roles, seats, clients, tasks, audit.

Runs on SQLite (aiosqlite) with only the workspace tables, so no Postgres is needed.
"""

import io
import os
from collections.abc import AsyncIterator
from datetime import date, timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from gst_copilot.api.main import create_app
from gst_copilot.config import get_settings
from gst_copilot.db.models import WORKSPACE_TABLES, Base
from gst_copilot.db.session import get_session
from gst_copilot.recon.gstin import check_char
from gst_copilot.workspace import mailer, security
from gst_copilot.workspace.duedates import annual_item, monthly_items, qrmp_3b_day, quarter_of

PASSWORD = "correct-horse-42"


def gstin(state: str, pan: str) -> str:
    first14 = f"{state}{pan}1Z"
    return first14 + check_char(first14)


GSTIN_A = gstin("27", "AAPFU0939F")
GSTIN_B = gstin("29", "ABCCE1234F")
GSTIN_C = gstin("07", "AAACR5055K")


@pytest.fixture
async def app(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> AsyncIterator[FastAPI]:
    monkeypatch.setattr(get_settings(), "auth_required", True)
    monkeypatch.setattr(get_settings(), "allow_signup", True)
    # Set WORKSPACE_TEST_DATABASE_URL to an empty Postgres database to run these on Postgres.
    url = os.environ.get("WORKSPACE_TEST_DATABASE_URL") or f"sqlite+aiosqlite:///{tmp_path}/ws.db"
    engine = create_async_engine(url)

    if url.startswith("sqlite"):

        @event.listens_for(engine.sync_engine, "connect")
        def _fk(dbapi_conn: Any, _: Any) -> None:
            dbapi_conn.execute("PRAGMA foreign_keys=ON")

    async with engine.begin() as conn:
        await conn.run_sync(lambda c: Base.metadata.drop_all(c, tables=WORKSPACE_TABLES))
        await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=WORKSPACE_TABLES))
    maker = async_sessionmaker(engine, expire_on_commit=False)

    async def session() -> AsyncIterator[AsyncSession]:
        async with maker() as s:
            yield s

    application = create_app()
    application.dependency_overrides[get_session] = session
    yield application
    await engine.dispose()


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        yield c


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def signup(
    client: AsyncClient, firm: str = "Sharma & Co", email: str = "owner@sharma.in"
) -> str:
    r = await client.post(
        "/auth/signup",
        json={"firm_name": firm, "full_name": "Priya Sharma", "email": email, "password": PASSWORD},
    )
    assert r.status_code == 201, r.text
    return str(r.json()["token"])


async def add_member(
    client: AsyncClient, token: str, email: str, role: str = "staff"
) -> tuple[int, str]:
    r = await client.post(
        "/org/users",
        headers=auth(token),
        json={"email": email, "full_name": email.split("@")[0], "role": role},
    )
    assert r.status_code == 201, r.text
    body = r.json()
    login = await client.post(
        "/auth/login", json={"email": email, "password": body["temporary_password"]}
    )
    assert login.status_code == 200
    return body["user"]["id"], login.json()["token"]


# --- security units ---------------------------------------------------------


def test_password_hash_round_trip() -> None:
    h = security.hash_password(PASSWORD)
    assert h.startswith("scrypt$") and PASSWORD not in h
    assert security.verify_password(PASSWORD, h)
    assert not security.verify_password("wrong-password-1", h)
    assert not security.verify_password(PASSWORD, "garbage")


def test_weak_passwords_rejected() -> None:
    assert security.password_problem("short1") is not None
    assert security.password_problem("onlyletterslong") is not None
    assert security.password_problem(PASSWORD) is None


def test_token_tamper_and_expiry() -> None:
    t = security.create_token(5, 2, 0, ttl_seconds=60)
    claims = security.decode_token(t)
    assert claims is not None and (claims.user_id, claims.org_id) == (5, 2)
    body, sig = t.split(".")
    forged = security._b64(b'{"sub":1,"org":2,"ver":0,"exp":9999999999}')
    assert security.decode_token(f"{forged}.{sig}") is None
    assert security.decode_token(security.create_token(5, 2, 0, ttl_seconds=-1)) is None
    assert security.decode_token("not-a-token") is None


def test_due_dates() -> None:
    items = {i.kind: i for i in monthly_items(2026, 11, "monthly")}
    assert items["gstr1"].due_date == date(2026, 12, 11)
    assert items["gstr3b"].due_date == date(2026, 12, 20)
    dec = {i.kind: i for i in monthly_items(2026, 12, "monthly")}
    assert dec["gstr3b"].due_date == date(2027, 1, 20)
    assert monthly_items(2026, 11, "quarterly") == []
    q = {i.kind: i for i in monthly_items(2026, 12, "quarterly")}
    assert q["gstr1"].period == "FY2026-27-Q3" and q["gstr3b"].due_date == date(2027, 1, 22)
    assert (quarter_of(4), quarter_of(3), quarter_of(12)) == (1, 4, 3)
    assert annual_item(2025).due_date == date(2026, 12, 31)


# --- accounts -----------------------------------------------------------------


async def test_signup_login_me(client: AsyncClient) -> None:
    token = await signup(client)
    me = (await client.get("/auth/me", headers=auth(token))).json()
    assert me["user"]["role"] == "owner"
    assert me["org"]["name"] == "Sharma & Co" and me["org"]["slug"] == "sharma-co"
    assert me["org"]["seats_used"] == 1
    assert me["permissions"]["manage_team"] is True

    r = await client.post("/auth/login", json={"email": "OWNER@sharma.in ", "password": PASSWORD})
    assert r.status_code == 200
    bad = await client.post(
        "/auth/login", json={"email": "owner@sharma.in", "password": "nope-nope-1"}
    )
    assert bad.status_code == 401
    unknown = await client.post("/auth/login", json={"email": "x@y.in", "password": "nope-nope-1"})
    assert unknown.status_code == 401 and unknown.json() == bad.json()

    dup = await client.post(
        "/auth/signup",
        json={
            "firm_name": "Other",
            "full_name": "X Y",
            "email": "owner@sharma.in",
            "password": PASSWORD,
        },
    )
    assert dup.status_code == 409


async def test_tools_need_sign_in_when_auth_required(client: AsyncClient) -> None:
    assert (await client.get("/auth/me")).status_code == 401
    assert (await client.get("/clients")).status_code == 401
    r = await client.post("/check-invoice", json={})
    assert r.status_code in (401, 422)
    assert (await client.get("/clients", headers=auth("bad.token"))).status_code == 401


async def test_signup_can_be_closed(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "allow_signup", False)
    r = await client.post(
        "/auth/signup",
        json={"firm_name": "XY Firm", "full_name": "X Y", "email": "a@b.in", "password": PASSWORD},
    )
    assert r.status_code == 403


async def test_lockout_after_repeated_failures(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "login_max_failures", 3)
    await signup(client)
    for _ in range(3):
        r = await client.post(
            "/auth/login", json={"email": "owner@sharma.in", "password": "bad-pass-1"}
        )
        assert r.status_code == 401
    r = await client.post("/auth/login", json={"email": "owner@sharma.in", "password": PASSWORD})
    assert r.status_code == 429


async def test_password_change_revokes_old_tokens(client: AsyncClient) -> None:
    token = await signup(client)
    r = await client.post(
        "/auth/password",
        headers=auth(token),
        json={"current_password": PASSWORD, "new_password": "brand-new-pass-7"},
    )
    assert r.status_code == 200
    assert (await client.get("/auth/me", headers=auth(token))).status_code == 401
    assert (await client.get("/auth/me", headers=auth(r.json()["token"]))).status_code == 200


# --- team and seats -----------------------------------------------------------


async def test_add_employees_temp_password_and_seat_limit(
    client: AsyncClient, app: FastAPI
) -> None:
    token = await signup(client)
    uid, staff_token = await add_member(client, token, "ravi@sharma.in")
    me = (await client.get("/auth/me", headers=auth(staff_token))).json()
    assert me["user"]["must_change_password"] is True
    assert me["permissions"]["manage_team"] is False

    # Staff cannot add people
    r = await client.post(
        "/org/users", headers=auth(staff_token), json={"email": "z@sharma.in", "full_name": "Z Z"}
    )
    assert r.status_code == 403

    # Bulk add, then hit the seat limit
    bulk = await client.post(
        "/org/users/bulk",
        headers=auth(token),
        json=[{"email": f"emp{i}@sharma.in", "full_name": f"Employee {i}"} for i in range(5)]
        + [{"email": "ravi@sharma.in", "full_name": "Duplicate"}],
    )
    assert bulk.status_code == 200
    assert len(bulk.json()["created"]) == 5 and len(bulk.json()["errors"]) == 1
    users = (await client.get("/org/users", headers=auth(token))).json()
    assert len(users) == 7

    org = (await client.get("/org", headers=auth(token))).json()
    assert org["seats_used"] == 7
    from gst_copilot.db.models import Organization

    session_dep = app.dependency_overrides[get_session]
    async for s in session_dep():
        o = await s.get(Organization, org["id"])
        assert o is not None
        o.seat_limit = 7
        await s.commit()
    r = await client.post(
        "/org/users", headers=auth(token), json={"email": "full@sharma.in", "full_name": "No Seat"}
    )
    assert r.status_code == 402
    # Deactivating frees a seat and signs the user out
    r = await client.patch(f"/org/users/{uid}", headers=auth(token), json={"is_active": False})
    assert r.status_code == 200
    assert (await client.get("/auth/me", headers=auth(staff_token))).status_code == 401
    r = await client.post(
        "/org/users", headers=auth(token), json={"email": "full@sharma.in", "full_name": "Now Fits"}
    )
    assert r.status_code == 201


async def test_role_rules(client: AsyncClient) -> None:
    owner = await signup(client)
    admin_id, admin = await add_member(client, owner, "admin@sharma.in", "admin")
    other_admin_id, _ = await add_member(client, owner, "admin2@sharma.in", "admin")
    staff_id, _ = await add_member(client, owner, "staff@sharma.in")
    # Admin cannot create admins, nor change an equal-rank admin
    r = await client.post(
        "/org/users",
        headers=auth(admin),
        json={"email": "a3@sharma.in", "full_name": "A Three", "role": "admin"},
    )
    assert r.status_code == 403
    r = await client.patch(
        f"/org/users/{other_admin_id}", headers=auth(admin), json={"is_active": False}
    )
    assert r.status_code == 403
    # ...but can promote staff to manager, and reset their password
    r = await client.patch(f"/org/users/{staff_id}", headers=auth(admin), json={"role": "manager"})
    assert r.status_code == 200 and r.json()["role"] == "manager"
    r = await client.post(f"/org/users/{staff_id}/reset-password", headers=auth(admin))
    assert r.status_code == 200 and r.json()["temporary_password"]
    # Nobody changes their own role; the last owner cannot be removed
    me = (await client.get("/auth/me", headers=auth(owner))).json()["user"]["id"]
    r = await client.patch(f"/org/users/{me}", headers=auth(owner), json={"role": "staff"})
    assert r.status_code == 400
    assert admin_id


async def test_firms_are_isolated(client: AsyncClient) -> None:
    a = await signup(client, "Firm A", "a@a.in")
    b = await signup(client, "Firm B", "b@b.in")
    r = await client.post(
        "/clients", headers=auth(a), json={"name": "Acme Traders", "gstin": GSTIN_A}
    )
    cid = r.json()["id"]
    assert (await client.get(f"/clients/{cid}", headers=auth(b))).status_code == 404
    assert (await client.get("/clients", headers=auth(b))).json() == []
    r = await client.patch(f"/clients/{cid}", headers=auth(b), json={"notes": "x"})
    assert r.status_code == 404
    r = await client.post("/tasks", headers=auth(b), json={"client_id": cid, "title": "Sneaky"})
    assert r.status_code == 404
    # Firm B may hold the same GSTIN as its own client
    r = await client.post(
        "/clients", headers=auth(b), json={"name": "Acme Traders", "gstin": GSTIN_A}
    )
    assert r.status_code == 201
    users_b = (await client.get("/org/users", headers=auth(b))).json()
    assert [u["email"] for u in users_b] == ["b@b.in"]


# --- clients ------------------------------------------------------------------


async def test_clients_crud_and_import(client: AsyncClient) -> None:
    owner = await signup(client)
    staff_id, staff = await add_member(client, owner, "ravi@sharma.in")
    r = await client.post(
        "/clients", headers=auth(owner), json={"name": "Bad", "gstin": "27AAPFU0939F1ZX"}
    )
    assert r.status_code == 422
    r = await client.post(
        "/clients",
        headers=auth(owner),
        json={"name": "Acme Traders", "gstin": GSTIN_A.lower(), "assigned_to": staff_id},
    )
    assert r.status_code == 201
    acme = r.json()
    assert acme["gstin"] == GSTIN_A and acme["state_code"] == "27"
    assert (
        await client.post("/clients", headers=auth(owner), json={"name": "Again", "gstin": GSTIN_A})
    ).status_code == 409
    # Staff cannot create clients, but the assignee can update notes
    assert (
        await client.post("/clients", headers=auth(staff), json={"name": "S", "gstin": GSTIN_B})
    ).status_code == 403
    r = await client.patch(
        f"/clients/{acme['id']}", headers=auth(staff), json={"notes": "Calls after 5pm"}
    )
    assert r.status_code == 200 and r.json()["notes"] == "Calls after 5pm"
    r = await client.patch(f"/clients/{acme['id']}", headers=auth(staff), json={"name": "Renamed"})
    assert r.status_code == 403

    csv_text = (
        "name,gstin,filing_frequency,assigned_email,contact_email\n"
        f"Bharat Steel,{GSTIN_B},quarterly,ravi@sharma.in,ac@bharat.in\n"
        f"Delhi Foods,{GSTIN_C},,,\n"
        "Broken,123,,,\n"
        f"Dup,{GSTIN_A},,,\n"
        f"Unknown Person,{gstin('33', 'AAACT2727Q')},,ghost@sharma.in,\n"
    )
    r = await client.post(
        "/clients/import",
        headers=auth(owner),
        files={"file": ("c.csv", io.BytesIO(csv_text.encode()), "text/csv")},
    )
    assert r.status_code == 200, r.text
    assert r.json()["created"] == 2
    assert [e["line"] for e in r.json()["errors"]] == ["4", "5", "6"]
    mine = (await client.get("/clients?assigned=me", headers=auth(staff))).json()
    assert {c["name"] for c in mine} == {"Acme Traders", "Bharat Steel"}
    found = (await client.get("/clients?q=delhi", headers=auth(staff))).json()
    assert [c["name"] for c in found] == ["Delhi Foods"]


# --- tasks --------------------------------------------------------------------


async def test_task_workflow_and_generation(client: AsyncClient) -> None:
    owner = await signup(client)
    staff_id, staff = await add_member(client, owner, "ravi@sharma.in")
    other_id, other = await add_member(client, owner, "meena@sharma.in")
    acme = (
        await client.post(
            "/clients",
            headers=auth(owner),
            json={"name": "Acme", "gstin": GSTIN_A, "assigned_to": staff_id},
        )
    ).json()
    q = (
        await client.post(
            "/clients",
            headers=auth(owner),
            json={"name": "Q Ltd", "gstin": GSTIN_B, "filing_frequency": "quarterly"},
        )
    ).json()

    r = await client.post("/tasks/generate", headers=auth(owner), json={"year": 2026, "month": 12})
    assert r.status_code == 200
    assert r.json()["created"] == 3 + 2  # monthly: 1, 3B, recon; quarterly: 1, 3B
    again = await client.post(
        "/tasks/generate", headers=auth(owner), json={"year": 2026, "month": 12}
    )
    assert again.json() == {**again.json(), "created": 0, "skipped_existing": 5}

    my_tasks = (await client.get("/tasks?assignee=me", headers=auth(staff))).json()
    assert len(my_tasks) == 3 and all(t["client_id"] == acme["id"] for t in my_tasks)
    g3b = next(t for t in my_tasks if t["kind"] == "gstr3b")
    assert g3b["due_date"] == "2027-01-20"

    # Staff move their own task along, but cannot mark a return done without review
    r = await client.patch(
        f"/tasks/{g3b['id']}", headers=auth(staff), json={"status": "in_progress"}
    )
    assert r.status_code == 200
    r = await client.patch(f"/tasks/{g3b['id']}", headers=auth(staff), json={"status": "done"})
    assert r.status_code == 403
    r = await client.patch(f"/tasks/{g3b['id']}", headers=auth(staff), json={"status": "review"})
    assert r.status_code == 200
    r = await client.patch(f"/tasks/{g3b['id']}", headers=auth(owner), json={"status": "done"})
    assert r.status_code == 200 and r.json()["completed_at"] is not None
    # Someone else's task is off limits to staff
    r = await client.patch(f"/tasks/{g3b['id']}", headers=auth(other), json={"notes": "x"})
    assert r.status_code == 403
    # An unassigned task can be picked up
    q_task = (await client.get(f"/tasks?client_id={q['id']}", headers=auth(other))).json()[0]
    r = await client.patch(
        f"/tasks/{q_task['id']}", headers=auth(other), json={"assignee_id": other_id}
    )
    assert r.status_code == 200 and r.json()["assignee_id"] == other_id

    # Staff-created tasks are their own; overdue detection
    r = await client.post(
        "/tasks",
        headers=auth(staff),
        json={
            "client_id": acme["id"],
            "title": "Reply to notice",
            "kind": "notice",
            "due_date": str(date.today() - timedelta(days=1)),
            "assignee_id": other_id,
        },
    )
    assert r.status_code == 403
    r = await client.post(
        "/tasks",
        headers=auth(staff),
        json={
            "client_id": acme["id"],
            "title": "Reply to notice",
            "kind": "notice",
            "due_date": str(date.today() - timedelta(days=1)),
        },
    )
    assert r.status_code == 201 and r.json()["assignee_id"] == staff_id and r.json()["overdue"]
    notice = r.json()["id"]
    overdue = (await client.get("/tasks?overdue=true", headers=auth(owner))).json()
    assert [t["id"] for t in overdue] == [notice]

    # Comments
    r = await client.post(
        f"/tasks/{notice}/comments", headers=auth(owner), json={"body": "Draft by Friday"}
    )
    assert r.status_code == 201
    comments = (await client.get(f"/tasks/{notice}/comments", headers=auth(staff))).json()
    assert comments[0]["body"] == "Draft by Friday" and comments[0]["user_name"] == "Priya Sharma"

    # Only managers delete
    assert (await client.delete(f"/tasks/{notice}", headers=auth(staff))).status_code == 403
    assert (await client.delete(f"/tasks/{notice}", headers=auth(owner))).status_code == 204


# --- dashboard, activity, tools -------------------------------------------------


async def test_dashboard_activity_and_tool_audit(client: AsyncClient) -> None:
    owner = await signup(client)
    staff_id, staff = await add_member(client, owner, "ravi@sharma.in")
    acme = (
        await client.post(
            "/clients",
            headers=auth(owner),
            json={"name": "Acme", "gstin": GSTIN_A, "assigned_to": staff_id},
        )
    ).json()
    await client.post("/tasks/generate", headers=auth(owner), json={"year": 2026, "month": 12})

    inv = {
        "invoice_no": "INV-9",
        "invoice_date": "2026-10-15",
        "supplier_gstin": GSTIN_A,
        "recipient_gstin": GSTIN_B,
        "place_of_supply": "29",
        "taxable_value": "100.00",
        "igst": "18.00",
        "invoice_total": "118.00",
    }
    r = await client.post(f"/check-invoice?client_id={acme['id']}", headers=auth(staff), json=inv)
    assert r.status_code == 200 and r.json()["ok"] is True
    r = await client.post("/check-invoice?client_id=99999", headers=auth(staff), json=inv)
    assert r.status_code == 404

    dash = (await client.get("/dashboard", headers=auth(owner))).json()
    assert dash["clients"] == 1 and dash["seats_used"] == 2
    assert dash["tasks_by_status"]["todo"] == 3
    assert {w["full_name"] for w in dash["team"]} == {"Priya Sharma", "ravi"}
    ravi = next(w for w in dash["team"] if w["user_id"] == staff_id)
    assert ravi["open_tasks"] == 3 and ravi["clients"] == 1

    staff_dash = (await client.get("/dashboard", headers=auth(staff))).json()
    assert staff_dash["team"] == [] and len(staff_dash["my_open_tasks"]) == 3
    # Staff see only their own activity; the owner sees the firm's
    kinds_staff = {a["kind"] for a in staff_dash["recent_activity"]}
    assert "invoice_check" in kinds_staff and "client.created" not in kinds_staff
    detail = (await client.get(f"/clients/{acme['id']}", headers=auth(owner))).json()
    assert any(a["kind"] == "invoice_check" for a in detail["activity"])
    assert len(detail["tasks"]) == 3
    checks = (await client.get("/activity?kind=invoice", headers=auth(owner))).json()
    assert len(checks) == 1 and "INV-9" in checks[0]["summary"]


# --- M7.1: state due dates, rate list, email ---------------------------------------


def test_qrmp_3b_day_depends_on_state() -> None:
    assert qrmp_3b_day("27") == 22  # Maharashtra
    assert qrmp_3b_day("07") == 24  # Delhi
    assert qrmp_3b_day("09") == 24  # Uttar Pradesh
    assert qrmp_3b_day(None) == 22 and qrmp_3b_day("99") == 22  # unknown: earlier date
    delhi = {i.kind: i for i in monthly_items(2026, 12, "quarterly", "07")}
    assert delhi["gstr3b"].due_date == date(2027, 1, 24)


def test_purpose_tokens_are_not_interchangeable() -> None:
    setpw = security.create_token(1, 1, 0, 60, "setpw")
    assert security.decode_token(setpw) is None  # cannot sign in with an email link
    assert security.decode_token(setpw, purpose="setpw") is not None
    assert security.decode_token(security.create_token(1, 1, 0, 60), purpose="setpw") is None


async def test_rate_list_and_invoice_rate_check(client: AsyncClient) -> None:
    owner = await signup(client)
    _, staff = await add_member(client, owner, "ravi@sharma.in")
    r = await client.post("/rates", headers=auth(staff), json={"code": "8471", "rate": "18"})
    assert r.status_code == 403
    r = await client.post("/rates", headers=auth(owner), json={"code": "84", "rate": "12"})
    assert r.status_code == 201
    r = await client.post(
        "/rates",
        headers=auth(owner),
        json={"code": "8471", "rate": "18", "effective_to": "2025-09-21", "source": "Old"},
    )
    assert r.status_code == 201
    csv_text = "code,rate,effective_from,source\n8471,5,2025-09-22,New\n12ab,5,,\n9983,150,,\n"
    r = await client.post(
        "/rates/import",
        headers=auth(owner),
        files={"file": ("r.csv", io.BytesIO(csv_text.encode()), "text/csv")},
    )
    assert r.status_code == 200 and r.json()["created"] == 1
    assert [e["line"] for e in r.json()["errors"]] == ["3", "4"]

    async def found(code: str, on: str) -> Any:
        res = await client.get(f"/rates/lookup?code={code}&on={on}", headers=auth(staff))
        return res.json()

    assert (await found("84713010", "2024-01-01"))["rate"] == "18.00"  # longest prefix
    assert (await found("84713010", "2026-01-01"))["rate"] == "5.00"  # newer entry
    assert (await found("8414", "2026-01-01"))["rate"] == "12.00"
    assert await found("9983", "2026-01-01") is None

    inv = {
        "invoice_no": "INV-1",
        "invoice_date": "2026-10-15",
        "supplier_gstin": GSTIN_A,
        "recipient_gstin": GSTIN_B,
        "place_of_supply": "29",
        "taxable_value": "1000.00",
        "igst": "180.00",
        "invoice_total": "1180.00",
        "hsn": "8471 30 10",
    }
    body = (await client.post("/check-invoice", headers=auth(staff), json=inv)).json()
    rule = {c["rule"]: c for c in body["checks"]}["rate_hsn"]
    assert not rule["ok"] and "5%" in rule["message"] and "New" in rule["message"]
    assert body["ok"] is False
    # Another firm's list is never used
    other = await signup(client, "Other Firm", "x@other.in")
    body = (await client.post("/check-invoice", headers=auth(other), json=inv)).json()
    assert "rate_hsn" not in {c["rule"] for c in body["checks"]}
    rid = (await client.get("/rates?q=8471", headers=auth(owner))).json()[0]["id"]
    assert (await client.delete(f"/rates/{rid}", headers=auth(other))).status_code == 404
    assert (await client.delete(f"/rates/{rid}", headers=auth(owner))).status_code == 204


@pytest.fixture
def outbox(monkeypatch: pytest.MonkeyPatch) -> list[mailer.Mail]:
    monkeypatch.setattr(get_settings(), "email_backend", "memory")
    monkeypatch.setattr(get_settings(), "app_base_url", "https://gst.example.in")
    mailer.OUTBOX.clear()
    return mailer.OUTBOX


def _link_token(body: str) -> str:
    return body.split("#setpw=")[1].split()[0]


async def test_email_invite_sets_password_once(client: AsyncClient, outbox: list[Any]) -> None:
    owner = await signup(client)
    assert (await client.get("/auth/config")).json()["email_enabled"] is True
    r = await client.post(
        "/org/users",
        headers=auth(owner),
        json={"email": "ravi@sharma.in", "full_name": "Ravi Kumar"},
    )
    assert r.status_code == 201
    assert r.json()["invite_sent"] is True and r.json()["temporary_password"] is None
    mail = outbox[-1]
    assert mail.to == "ravi@sharma.in" and "Sharma & Co" in mail.subject
    assert "https://gst.example.in/ui/#setpw=" in mail.body
    tok = _link_token(mail.body)
    assert (await client.get("/auth/me", headers=auth(tok))).status_code == 401
    r = await client.post(
        "/auth/set-password", json={"token": tok, "new_password": "ravi-pass-123"}
    )
    assert r.status_code == 200 and r.json()["user"]["must_change_password"] is False
    again = await client.post(
        "/auth/set-password", json={"token": tok, "new_password": "other-pass-1"}
    )
    assert again.status_code == 400  # each link works once
    login = await client.post(
        "/auth/login", json={"email": "ravi@sharma.in", "password": "ravi-pass-123"}
    )
    assert login.status_code == 200
    # Bulk invites, and re-sending one
    r = await client.post(
        "/org/users/bulk",
        headers=auth(owner),
        json=[
            {"email": "a1@sharma.in", "full_name": "A One"},
            {"email": "a2@sharma.in", "full_name": "A Two", "send_invite": False},
        ],
    )
    created = r.json()["created"]
    assert [c["invite_sent"] for c in created] == [True, False]
    assert created[1]["temporary_password"]
    uid = created[0]["user"]["id"]
    r = await client.post(f"/org/users/{uid}/send-invite", headers=auth(owner))
    assert r.status_code == 200 and outbox[-1].to == "a1@sharma.in"


async def test_forgot_password(client: AsyncClient, outbox: list[Any]) -> None:
    await signup(client)
    # With email on, sign-up asks the owner to confirm the address (ADR 0054).
    assert [m.subject for m in outbox] == ["Confirm your email for GST Copilot"]
    outbox.clear()
    r = await client.post("/auth/forgot", json={"email": "nobody@sharma.in"})
    assert r.status_code == 202 and outbox == []  # same answer, no email
    r = await client.post("/auth/forgot", json={"email": "Owner@Sharma.in"})
    assert r.status_code == 202 and len(outbox) == 1
    tok = _link_token(outbox[0].body)
    r = await client.post(
        "/auth/set-password", json={"token": tok, "new_password": "fresh-pass-77"}
    )
    assert r.status_code == 200
    old = await client.post("/auth/login", json={"email": "owner@sharma.in", "password": PASSWORD})
    assert old.status_code == 401


async def test_without_email_setup_admins_share_passwords(client: AsyncClient) -> None:
    owner = await signup(client)
    r = await client.post("/auth/forgot", json={"email": "owner@sharma.in"})
    assert r.status_code == 503
    r = await client.post(
        "/org/users",
        headers=auth(owner),
        json={"email": "ravi@sharma.in", "full_name": "Ravi Kumar"},
    )
    assert r.json()["invite_sent"] is False and r.json()["temporary_password"]


async def test_due_reminders(client: AsyncClient, app: FastAPI, outbox: list[Any]) -> None:
    from gst_copilot.workspace.reminders import send_due_reminders

    owner = await signup(client)
    r = await client.post(
        "/org/users",
        headers=auth(owner),
        json={"email": "ravi@sharma.in", "full_name": "Ravi Kumar", "send_invite": False},
    )
    ravi_id = r.json()["user"]["id"]
    acme = (
        await client.post(
            "/clients",
            headers=auth(owner),
            json={"name": "Acme", "gstin": GSTIN_A, "assigned_to": ravi_id},
        )
    ).json()
    today = date.today()
    for title, days in (("Late one", -2), ("Due soon", 2), ("Far away", 30)):
        await client.post(
            "/tasks",
            headers=auth(owner),
            json={
                "client_id": acme["id"],
                "title": title,
                "assignee_id": ravi_id,
                "due_date": str(today + timedelta(days=days)),
            },
        )
    outbox.clear()
    async for s in app.dependency_overrides[get_session]():
        assert await send_due_reminders(s, today) == 1
    mail = outbox[0]
    assert (
        mail.to == "ravi@sharma.in"
        and "2 GST tasks" in mail.subject
        and "1 overdue" in mail.subject
    )
    assert "Late one" in mail.body and "OVERDUE by 2 days" in mail.body and "Due soon" in mail.body
    assert "Far away" not in mail.body
    # Opting out stops them
    login = await client.post(
        "/auth/login", json={"email": "ravi@sharma.in", "password": r.json()["temporary_password"]}
    )
    me = await client.patch(
        "/auth/me", headers=auth(login.json()["token"]), json={"email_reminders": False}
    )
    assert me.json()["email_reminders"] is False
    outbox.clear()
    async for s in app.dependency_overrides[get_session]():
        assert await send_due_reminders(s, today) == 0


# --- M8: client-level access ----------------------------------------------------------


async def test_staff_restricted_to_their_clients(client: AsyncClient) -> None:
    owner = await signup(client)
    ravi_id, ravi = await add_member(client, owner, "ravi@sharma.in")
    meena_id, meena = await add_member(client, owner, "meena@sharma.in")
    mgr_id, mgr = await add_member(client, owner, "mgr@sharma.in", "manager")
    acme = (
        await client.post(
            "/clients",
            headers=auth(owner),
            json={"name": "Acme", "gstin": GSTIN_A, "assigned_to": ravi_id},
        )
    ).json()
    bharat = (
        await client.post(
            "/clients",
            headers=auth(owner),
            json={"name": "Bharat", "gstin": GSTIN_B, "assigned_to": meena_id},
        )
    ).json()
    delhi = (
        await client.post("/clients", headers=auth(owner), json={"name": "Delhi", "gstin": GSTIN_C})
    ).json()
    await client.post("/tasks/generate", headers=auth(owner), json={"year": 2026, "month": 11})
    # A task for Ravi on a client he is not on stays visible to him
    lone = (
        await client.post(
            "/tasks",
            headers=auth(owner),
            json={
                "client_id": delhi["id"],
                "title": "Notice reply",
                "kind": "notice",
                "assignee_id": ravi_id,
            },
        )
    ).json()

    # Default "all": staff see every client
    assert len((await client.get("/clients", headers=auth(ravi))).json()) == 3

    # Only owners switch the setting
    assert (
        await client.patch("/org", headers=auth(mgr), json={"staff_client_scope": "assigned"})
    ).status_code == 403
    r = await client.patch("/org", headers=auth(owner), json={"staff_client_scope": "assigned"})
    assert r.status_code == 200 and r.json()["staff_client_scope"] == "assigned"

    names = {c["name"] for c in (await client.get("/clients", headers=auth(ravi))).json()}
    assert names == {"Acme"}
    assert (await client.get(f"/clients/{bharat['id']}", headers=auth(ravi))).status_code == 404
    assert (await client.get(f"/clients/{delhi['id']}", headers=auth(ravi))).status_code == 404
    # Managers still see everything
    assert len((await client.get("/clients", headers=auth(mgr))).json()) == 3

    tasks = (await client.get("/tasks?assignee=", headers=auth(ravi))).json()
    assert {t["client_name"] for t in tasks} == {"Acme", "Delhi"}
    assert all(t["client_name"] == "Acme" or t["id"] == lone["id"] for t in tasks)
    bharat_task = (
        await client.get(f"/tasks?client_id={bharat['id']}", headers=auth(owner))
    ).json()[0]
    assert (await client.get(f"/tasks/{bharat_task['id']}", headers=auth(ravi))).status_code == 404
    assert (await client.get(f"/tasks/{lone['id']}", headers=auth(ravi))).status_code == 200
    r = await client.post(
        "/tasks", headers=auth(ravi), json={"client_id": bharat["id"], "title": "Sneak"}
    )
    assert r.status_code == 404

    # Tools cannot be filed under a hidden client
    inv = {
        "invoice_no": "INV-9",
        "invoice_date": "2026-10-15",
        "supplier_gstin": GSTIN_A,
        "place_of_supply": "29",
        "taxable_value": "100.00",
        "igst": "18.00",
        "invoice_total": "118.00",
    }
    assert (
        await client.post(f"/check-invoice?client_id={bharat['id']}", headers=auth(ravi), json=inv)
    ).status_code == 404
    assert (
        await client.post(f"/check-invoice?client_id={acme['id']}", headers=auth(ravi), json=inv)
    ).status_code == 200

    dash = (await client.get("/dashboard", headers=auth(ravi))).json()
    assert dash["clients"] == 1
    assert sum(dash["tasks_by_status"].values()) == 4  # Acme's 3 + the notice

    # Adding Ravi as a member opens Bharat to him; removing closes it again
    assert (
        await client.post(
            f"/clients/{bharat['id']}/members", headers=auth(ravi), json={"user_id": ravi_id}
        )
    ).status_code == 403
    r = await client.post(
        f"/clients/{bharat['id']}/members", headers=auth(mgr), json={"user_id": ravi_id}
    )
    assert r.status_code == 201 and r.json() == [ravi_id]
    detail = await client.get(f"/clients/{bharat['id']}", headers=auth(ravi))
    assert detail.status_code == 200 and detail.json()["members"] == [ravi_id]
    r = await client.delete(f"/clients/{bharat['id']}/members/{ravi_id}", headers=auth(mgr))
    assert r.status_code == 200 and r.json() == []
    assert (await client.get(f"/clients/{bharat['id']}", headers=auth(ravi))).status_code == 404
    assert meena and mgr_id


# --- M9: outward returns under a client ---------------------------------------------


async def test_outward_returns_use_client_state(client: AsyncClient) -> None:
    owner = await signup(client)
    acme = (
        await client.post("/clients", headers=auth(owner), json={"name": "Acme", "gstin": GSTIN_A})
    ).json()
    csv = (
        "doc_no,doc_date,place_of_supply,taxable_value,igst,cgst,sgst,hsn\n"
        f"S1,2026-11-01,{acme['state_code']},1000,0,90,90,1001\n"
    )
    files = {"sales_register": ("s.csv", csv.encode(), "text/csv")}
    r = await client.post(
        f"/returns/outward?client_id={acme['id']}", headers=auth(owner), files=files
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["supplier_state"] == acme["state_code"]
    assert body["gstr1"]["b2cs"][0]["supply"] == "Intra-state"
    r = await client.post("/returns/outward?client_id=99999", headers=auth(owner), files=files)
    assert r.status_code == 404
    acts = (await client.get("/activity?kind=returns", headers=auth(owner))).json()
    assert len(acts) == 1 and "1 sales rows" in acts[0]["summary"]


# --- M10: two-factor sign-in, cookie sessions, rate limits (ADR 0034) ---------------


def test_totp_matches_rfc6238_vectors() -> None:
    from gst_copilot.workspace import twofactor

    secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"  # "12345678901234567890"
    assert twofactor.code_at(secret, 59 // 30) == "287082"
    assert twofactor.code_at(secret, 1111111109 // 30) == "081804"
    assert twofactor.verify_code(secret, "287082", None, now=59) == 1
    assert twofactor.verify_code(secret, "287082", 1, now=59) is None  # never twice
    assert twofactor.verify_code(secret, "28708", None, now=59) is None


def test_totp_secret_sealed_at_rest(monkeypatch: pytest.MonkeyPatch) -> None:
    from gst_copilot.workspace import twofactor

    secret = twofactor.new_secret()
    sealed = twofactor.seal(secret)
    assert secret not in sealed and twofactor.unseal(sealed) == secret
    assert twofactor.seal(secret) != sealed  # fresh nonce each time
    tampered = sealed[:-2] + ("A" if sealed[-2] != "A" else "B") + sealed[-1]
    assert twofactor.unseal(tampered) is None
    monkeypatch.setattr(get_settings(), "secret_key", "another-key")
    assert twofactor.unseal(sealed) is None


def _code(secret: str, ahead: int = 0) -> str:
    from gst_copilot.workspace import twofactor

    return twofactor.code_at(secret, twofactor.current_step() + ahead)


async def _enable_2fa(client: AsyncClient, token: str) -> tuple[str, list[str]]:
    r = await client.post("/auth/2fa/setup", headers=auth(token), json={"password": "nope-12345"})
    assert r.status_code == 400
    r = await client.post("/auth/2fa/setup", headers=auth(token), json={"password": PASSWORD})
    assert r.status_code == 200
    secret = r.json()["secret"]
    assert r.json()["otpauth_uri"].startswith("otpauth://totp/GST%20Copilot")
    r = await client.post("/auth/2fa/enable", headers=auth(token), json={"code": "000000"})
    assert r.status_code == 400
    r = await client.post("/auth/2fa/enable", headers=auth(token), json={"code": _code(secret)})
    assert r.status_code == 200, r.text
    codes = r.json()["recovery_codes"]
    assert len(codes) == 10
    return secret, codes


async def test_two_factor_sign_in(client: AsyncClient) -> None:
    owner = await signup(client)
    secret, codes = await _enable_2fa(client, owner)
    me = (await client.get("/auth/me", headers=auth(owner))).json()
    assert me["user"]["totp_enabled"] is True

    login = {"email": "owner@sharma.in", "password": PASSWORD}
    r = await client.post("/auth/login", json=login)
    assert r.status_code == 200 and r.json()["mfa_required"] is True and "token" not in r.json()
    mfa = r.json()["mfa_token"]
    # The challenge token is not a session.
    assert (await client.get("/auth/me", headers=auth(mfa))).status_code == 401
    r = await client.post("/auth/login/2fa", json={"mfa_token": mfa, "code": "123456"})
    assert r.status_code == 401
    code = _code(secret, 1)
    r = await client.post("/auth/login/2fa", json={"mfa_token": mfa, "code": code})
    assert r.status_code == 200 and r.json()["token"]
    # The same code cannot be replayed.
    r = await client.post("/auth/login/2fa", json={"mfa_token": mfa, "code": code})
    assert r.status_code == 401
    # A recovery code works once.
    r = await client.post("/auth/login/2fa", json={"mfa_token": mfa, "code": codes[0].upper()})
    assert r.status_code == 200
    r = await client.post("/auth/login/2fa", json={"mfa_token": mfa, "code": codes[0]})
    assert r.status_code == 401

    r = await client.post(
        "/auth/2fa/disable", headers=auth(owner), json={"password": PASSWORD, "code": codes[1]}
    )
    assert r.status_code == 204
    r = await client.post("/auth/login", json=login)
    assert "token" in r.json()


async def test_firm_can_require_two_factor(client: AsyncClient) -> None:
    owner = await signup(client)
    staff_id, staff = await add_member(client, owner, "ravi@sharma.in")
    r = await client.patch("/org", headers=auth(owner), json={"require_2fa": True})
    assert r.status_code == 409  # the owner turns it on for themselves first
    await _enable_2fa(client, owner)
    r = await client.patch("/org", headers=auth(owner), json={"require_2fa": True})
    assert r.status_code == 200 and r.json()["require_2fa"] is True

    # Staff without 2FA: only /auth answers until they enrol.
    assert (await client.get("/clients", headers=auth(staff))).status_code == 403
    me = (await client.get("/auth/me", headers=auth(staff))).json()
    assert me["must_enroll_2fa"] is True
    temp = (await client.post(f"/org/users/{staff_id}/reset-password", headers=auth(owner))).json()
    r = await client.post(
        "/auth/password",
        headers=auth(
            (
                await client.post(
                    "/auth/login",
                    json={"email": "ravi@sharma.in", "password": temp["temporary_password"]},
                )
            ).json()["token"]
        ),
        json={"current_password": temp["temporary_password"], "new_password": PASSWORD},
    )
    assert r.status_code == 200, r.text
    staff = r.json()["token"]
    secret, codes = await _enable_2fa(client, staff)
    assert (await client.get("/clients", headers=auth(staff))).status_code == 200
    r = await client.post(
        "/auth/2fa/disable", headers=auth(staff), json={"password": PASSWORD, "code": codes[0]}
    )
    assert r.status_code == 409

    # Lost phone: an admin resets it, which also signs them out.
    r = await client.post(f"/org/users/{staff_id}/reset-2fa", headers=auth(owner))
    assert r.status_code == 200 and r.json()["totp_enabled"] is False
    assert (await client.get("/auth/me", headers=auth(staff))).status_code == 401


async def test_cookie_session_needs_csrf_for_changes(client: AsyncClient) -> None:
    r = await client.post(
        "/auth/signup",
        json={
            "firm_name": "Cookie & Co",
            "full_name": "Asha",
            "email": "a@c.in",
            "password": PASSWORD,
        },
    )
    set_cookie = r.headers.get_list("set-cookie")
    session_cookie = next(c for c in set_cookie if c.startswith("gstc_session="))
    assert "HttpOnly" in session_cookie and "SameSite=lax" in session_cookie
    csrf = client.cookies.get("gstc_csrf")
    assert csrf

    # No Authorization header: the cookie signs the request.
    assert (await client.get("/auth/me")).status_code == 200
    body = {"name": "Acme", "gstin": GSTIN_A}
    r = await client.post("/clients", json=body)
    assert r.status_code == 403 and "CSRF" in r.json()["detail"]
    r = await client.post("/clients", json=body, headers={"X-CSRF-Token": "wrong"})
    assert r.status_code == 403
    r = await client.post("/clients", json=body, headers={"X-CSRF-Token": csrf})
    assert r.status_code == 201

    r = await client.post("/auth/logout")
    assert r.status_code == 204
    assert client.cookies.get("gstc_session") is None
    assert (await client.get("/auth/me")).status_code == 401


async def test_rate_limits(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from gst_copilot.workspace.ratelimit import counter

    s = get_settings()
    monkeypatch.setattr(s, "rate_limit_enabled", True)
    monkeypatch.setattr(s, "rate_limit_auth_per_minute", 3)
    monkeypatch.setattr(s, "rate_limit_api_per_minute", 5)
    monkeypatch.setattr(counter, "_redis_down_until", float("inf"))  # count in memory
    counter.reset()
    try:
        bad = {"email": "x@y.in", "password": "wrong-pass-1"}
        codes = [(await client.post("/auth/login", json=bad)).status_code for _ in range(4)]
        assert codes == [401, 401, 401, 429]
        r = await client.post("/auth/login", json=bad)
        assert r.status_code == 429 and int(r.headers["retry-after"]) <= 60
        # Health checks are never limited.
        for _ in range(10):
            assert (await client.get("/health")).status_code == 200
        codes = [(await client.get("/auth/config")).status_code for _ in range(6)]
        assert codes[-1] == 429 and codes[:5] == [200] * 5
    finally:
        counter.reset()


# --- M11: data governance and the platform console (ADR 0035) -----------------------


async def test_firm_export_leaves_out_secrets(client: AsyncClient) -> None:
    owner = await signup(client)
    _, staff = await add_member(client, owner, "ravi@sharma.in")
    await client.post("/clients", headers=auth(owner), json={"name": "Acme", "gstin": GSTIN_A})
    assert (await client.get("/org/export", headers=auth(staff))).status_code == 403
    r = await client.get("/org/export", headers=auth(owner))
    assert r.status_code == 200
    assert "attachment" in r.headers["content-disposition"]
    data = r.json()
    assert {u["email"] for u in data["users"]} == {"owner@sharma.in", "ravi@sharma.in"}
    assert data["clients"][0]["gstin"] == GSTIN_A
    text = r.text
    for secret in ("password_hash", "totp_secret", "recovery_codes", "scrypt$"):
        assert secret not in text
    acts = (await client.get("/activity?kind=org.exported", headers=auth(owner))).json()
    assert len(acts) == 1


async def test_retention_purge(
    client: AsyncClient, app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    from datetime import UTC, datetime

    from sqlalchemy import func, select

    from gst_copilot.db.models import Activity
    from gst_copilot.workspace.retention import purge_expired

    owner = await signup(client)
    await signup(client, firm="Other Firm", email="o@other.in")
    r = await client.put("/org/retention", headers=auth(owner), json={"retention_days": 10})
    assert r.status_code == 422  # at least 30 days
    r = await client.put("/org/retention", headers=auth(owner), json={"retention_days": 60})
    assert r.status_code == 204
    assert (await client.get("/org", headers=auth(owner))).json()["retention_days"] == 60

    maker = app.dependency_overrides[get_session]
    monkeypatch.setattr(get_settings(), "retention_activity_days", 365)
    async for session in maker():
        before = (await session.execute(select(func.count()).select_from(Activity))).scalar_one()
        # 90 days on: past Sharma & Co's 60 days, inside the platform's 365.
        counts = await purge_expired(session, now=datetime.now(UTC) + timedelta(days=90))
        after = (await session.execute(select(func.count()).select_from(Activity))).scalar_one()
        assert counts["activities"] == before - after > 0
        orgs = (await session.execute(select(Activity.summary))).scalars().all()
        assert orgs and all("Other Firm" in s for s in orgs)
        counts = await purge_expired(session, now=datetime.now(UTC) + timedelta(days=400))
        assert (await session.execute(select(func.count()).select_from(Activity))).scalar_one() == 0


async def test_erase_member(client: AsyncClient) -> None:
    owner = await signup(client)
    staff_id, staff = await add_member(client, owner, "ravi@sharma.in")
    acme = (
        await client.post(
            "/clients",
            headers=auth(owner),
            json={"name": "Acme", "gstin": GSTIN_A, "assigned_to": staff_id},
        )
    ).json()
    r = await client.post(f"/org/users/{staff_id}/erase", headers=auth(staff))
    assert r.status_code == 403
    r = await client.post(f"/org/users/{staff_id}/erase", headers=auth(owner))
    assert r.status_code == 200
    gone = r.json()
    assert gone["full_name"] == f"Former member #{staff_id}" and gone["is_active"] is False
    assert "ravi" not in gone["email"]
    assert (await client.get("/auth/me", headers=auth(staff))).status_code == 401
    r = await client.post("/auth/login", json={"email": "ravi@sharma.in", "password": PASSWORD})
    assert r.status_code == 401
    # The firm keeps its work: the client is still there.
    assert (await client.get(f"/clients/{acme['id']}", headers=auth(owner))).status_code == 200
    me = (await client.get("/auth/me", headers=auth(owner))).json()
    r = await client.post(f"/org/users/{me['user']['id']}/erase", headers=auth(owner))
    assert r.status_code == 400


async def test_delete_firm(client: AsyncClient) -> None:
    owner = await signup(client)
    other = await signup(client, firm="Other Firm", email="o@other.in")
    _, staff = await add_member(client, owner, "ravi@sharma.in")
    await client.post("/clients", headers=auth(owner), json={"name": "Acme", "gstin": GSTIN_A})
    body = {"confirm_name": "Wrong", "password": PASSWORD}
    assert (await client.post("/org/delete", headers=auth(staff), json=body)).status_code == 403
    assert (await client.post("/org/delete", headers=auth(owner), json=body)).status_code == 400
    body = {"confirm_name": "sharma & co", "password": "nope-nope-1"}
    assert (await client.post("/org/delete", headers=auth(owner), json=body)).status_code == 400
    body["password"] = PASSWORD
    assert (await client.post("/org/delete", headers=auth(owner), json=body)).status_code == 204
    assert (await client.get("/auth/me", headers=auth(owner))).status_code == 401
    assert (await client.get("/auth/me", headers=auth(staff))).status_code == 401
    r = await client.post("/auth/login", json={"email": "ravi@sharma.in", "password": PASSWORD})
    assert r.status_code == 401
    # Other firms are untouched.
    assert (await client.get("/auth/me", headers=auth(other))).status_code == 200


async def test_platform_console(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    owner = await signup(client)
    other = await signup(client, firm="Other Firm", email="o@other.in")
    assert (await client.get("/platform/firms", headers=auth(owner))).status_code == 404
    monkeypatch.setattr(get_settings(), "platform_admin_emails", "Owner@Sharma.in, x@y.in")
    me = (await client.get("/auth/me", headers=auth(owner))).json()
    assert me["platform_admin"] is True
    firms = (await client.get("/platform/firms", headers=auth(owner))).json()
    assert {f["name"] for f in firms} == {"Sharma & Co", "Other Firm"}
    oid = next(f["id"] for f in firms if f["name"] == "Other Firm")
    r = await client.patch(
        f"/platform/firms/{oid}", headers=auth(owner), json={"plan": "pro", "seat_limit": 50}
    )
    assert r.status_code == 200 and r.json()["plan"] == "pro" and r.json()["seat_limit"] == 50
    stats = (await client.get("/platform/stats", headers=auth(owner))).json()
    assert stats["firms"] == 2 and stats["members"] == 2
    # The other firm sees what the platform changed.
    acts = (await client.get("/activity?kind=platform", headers=auth(other))).json()
    assert "plan standard -> pro" in acts[0]["summary"]
    r = await client.patch(f"/platform/firms/{oid}", headers=auth(owner), json={"is_active": False})
    assert r.status_code == 200
    assert (await client.get("/auth/me", headers=auth(other))).status_code == 401
    # Outside local/ci a platform admin needs 2FA.
    monkeypatch.setattr(get_settings(), "app_env", "production")
    assert (await client.get("/platform/firms", headers=auth(owner))).status_code == 404
    assert (await client.get("/platform/firms", headers=auth(other))).status_code == 401


async def test_notice_desk(client: AsyncClient) -> None:
    """M13: read a notice, save it with a reply task, sync status, draft, and isolation."""
    from pathlib import Path

    owner = await signup(client)
    ravi_id, ravi = await add_member(client, owner, "ravi@sharma.in")
    acme = (
        await client.post(
            "/clients",
            headers=auth(owner),
            json={"name": "Acme Traders", "gstin": GSTIN_B, "assigned_to": ravi_id},
        )
    ).json()
    other = (
        await client.post("/clients", headers=auth(owner), json={"name": "Delhi", "gstin": GSTIN_C})
    ).json()
    sample = (Path(__file__).parent / "fixtures" / "notice_asmt10_sample.txt").read_bytes()

    # Read: nothing stored, client matched by GSTIN.
    r = await client.post(
        "/notices/read", headers=auth(ravi), files={"file": ("n.txt", sample, "text/plain")}
    )
    assert r.status_code == 200, r.text
    facts = r.json()
    assert facts["form"] == "ASMT-10" and facts["client_id"] == acme["id"]
    assert facts["reply_due"] == "2026-12-12" and facts["form_info"]["verified"] is False
    assert (await client.get("/notices", headers=auth(owner))).json() == []
    r = await client.post("/notices/read", headers=auth(ravi), data={"text": "  "})
    assert r.status_code == 422

    # Save: a high-priority reply task goes to the client lead.
    r = await client.post(
        "/notices",
        headers=auth(ravi),
        json={
            "client_id": acme["id"],
            "form": "asmt 10",
            "reference_no": facts["reference_no"],
            "issued_on": facts["issued_on"],
            "reply_due": facts["reply_due"],
            "period": facts["period"],
            "amount": facts["amount"],
            "sections": facts["sections"],
            "rules": facts["rules"],
            "summary": "ITC in 3B above 2B",
        },
    )
    assert r.status_code == 201, r.text
    n = r.json()
    assert n["form"] == "ASMT-10" and n["assignee_id"] == ravi_id and n["status"] == "open"
    task = (await client.get(f"/tasks/{n['task_id']}", headers=auth(ravi))).json()
    assert task["kind"] == "notice" and task["due_date"] == "2026-12-12"
    assert task["priority"] == "high" and task["title"].startswith("Reply to ASMT-10")
    # Staff cannot hand the reply to someone else.
    r = await client.post(
        "/notices",
        headers=auth(ravi),
        json={"client_id": acme["id"], "assignee_id": 1},
    )
    assert r.status_code == 403

    # Moving the date moves the task; replying closes it; reopening reopens it.
    r = await client.patch(
        f"/notices/{n['id']}", headers=auth(ravi), json={"reply_due": "2026-12-20"}
    )
    assert r.status_code == 200
    task = (await client.get(f"/tasks/{n['task_id']}", headers=auth(ravi))).json()
    assert task["due_date"] == "2026-12-20"
    await client.patch(f"/notices/{n['id']}", headers=auth(ravi), json={"status": "replied"})
    task = (await client.get(f"/tasks/{n['task_id']}", headers=auth(ravi))).json()
    assert task["status"] == "done"
    assert (await client.get("/notices?open_only=true", headers=auth(ravi))).json() == []
    await client.patch(f"/notices/{n['id']}", headers=auth(ravi), json={"status": "hearing"})
    task = (await client.get(f"/tasks/{n['task_id']}", headers=auth(ravi))).json()
    assert task["status"] == "in_progress"

    dash = (await client.get("/dashboard", headers=auth(owner))).json()
    assert dash["open_notices"] == 1
    # Draft: saved on the notice; with no law index the sections are listed as missing.
    r = await client.post(f"/notices/{n['id']}/draft", headers=auth(ravi))
    assert r.status_code == 200, r.text
    d = r.json()
    assert "Acme Traders" in d["reply_draft"] and "ZD291126012345A" in d["reply_draft"]
    assert "Section 61" in d["law_missing"] and "Rule 99" in d["law_missing"]
    got = (await client.get(f"/notices/{n['id']}", headers=auth(ravi))).json()
    assert got["reply_draft"] == d["reply_draft"]

    # Staff limited to their clients cannot see another client's notice.
    other_n = (
        await client.post("/notices", headers=auth(owner), json={"client_id": other["id"]})
    ).json()
    await client.patch("/org", headers=auth(owner), json={"staff_client_scope": "assigned"})
    assert (await client.get(f"/notices/{other_n['id']}", headers=auth(ravi))).status_code == 404
    ids = [x["id"] for x in (await client.get("/notices", headers=auth(ravi))).json()]
    assert ids == [n["id"]]

    # Another firm sees nothing; staff cannot delete; a manager's delete removes the task.
    stranger = await signup(client, "Other LLP", "boss@other.in")
    assert (await client.get(f"/notices/{n['id']}", headers=auth(stranger))).status_code == 404
    assert (await client.get("/notices", headers=auth(stranger))).json() == []
    assert (await client.delete(f"/notices/{n['id']}", headers=auth(ravi))).status_code == 403
    assert (await client.delete(f"/notices/{n['id']}", headers=auth(owner))).status_code == 204
    assert (await client.get(f"/tasks/{n['task_id']}", headers=auth(owner))).status_code == 404
    kinds = [a["kind"] for a in (await client.get("/activity", headers=auth(owner))).json()]
    assert {"notice.created", "notice.status", "notice.draft", "notice.deleted"} <= set(kinds)


async def test_scheduled_jobs_endpoint(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cloud Run: Cloud Scheduler runs the daily jobs over HTTP with a token."""
    await signup(client)
    assert (await client.post("/internal/jobs/retention-purge")).status_code == 404  # off
    monkeypatch.setattr(get_settings(), "jobs_token", "s3cret-token-value")
    r = await client.post("/internal/jobs/retention-purge", headers=auth("wrong"))
    assert r.status_code == 401
    assert (await client.post("/internal/jobs/retention-purge")).status_code == 401
    r = await client.post("/internal/jobs/retention-purge", headers=auth("s3cret-token-value"))
    assert r.status_code == 200 and r.json()["job"] == "retention-purge"
    r = await client.post("/internal/jobs/due-reminders", headers=auth("s3cret-token-value"))
    assert r.status_code == 200 and r.json()["sent"] >= 0
