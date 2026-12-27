# ruff: noqa: F811  (pytest fixtures imported from test_workspace)
"""Super admin: every user on the platform, and what can be done to them (ADR 0048)."""

from typing import Any

import pytest
from httpx import AsyncClient
from test_workspace import PASSWORD, _code, _enable_2fa, add_member, app, auth, client, signup  # noqa: F401

from gst_copilot.config import get_settings


@pytest.fixture
async def setup(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> dict[str, object]:
    admin = await signup(client)  # owner@sharma.in runs the platform
    other_owner = await signup(client, firm="Rao Associates", email="owner@rao.in")
    staff_id, staff = await add_member(client, other_owner, "ravi@rao.in", "staff")
    monkeypatch.setattr(get_settings(), "platform_admin_emails", "owner@sharma.in")
    return {"admin": admin, "other_owner": other_owner, "staff_id": staff_id, "staff": staff}


async def test_lists_everyone_with_filters(client: AsyncClient, setup: dict) -> None:
    admin, other_owner = setup["admin"], setup["other_owner"]
    # Not for anyone else, not even a firm owner.
    assert (await client.get("/platform/users", headers=auth(other_owner))).status_code == 404
    users = (await client.get("/platform/users", headers=auth(admin))).json()
    assert {u["email"] for u in users} == {"owner@sharma.in", "owner@rao.in", "ravi@rao.in"}
    ravi = next(u for u in users if u["email"] == "ravi@rao.in")
    assert ravi["firm_name"] == "Rao Associates" and ravi["role"] == "staff"
    assert ravi["sign_in_with"] == [] and ravi["locked"] is False
    r = await client.get("/platform/users", headers=auth(admin), params={"q": "rao"})
    assert {u["email"] for u in r.json()} == {"owner@rao.in", "ravi@rao.in"}
    r = await client.get(
        "/platform/users", headers=auth(admin), params={"firm_id": ravi["firm_id"]}
    )
    assert len(r.json()) == 2
    stats = (await client.get("/platform/stats", headers=auth(admin))).json()
    assert stats["new_firms_30d"] == 2 and stats["signed_in_30d"] == 3


async def test_actions_are_logged_in_the_firm(client: AsyncClient, setup: dict) -> None:
    admin, other_owner = setup["admin"], setup["other_owner"]
    sid, staff = setup["staff_id"], setup["staff"]

    # Reset password: one-time password works, old sessions end.
    r = await client.post(f"/platform/users/{sid}/reset-password", headers=auth(admin))
    assert r.status_code == 200 and r.json()["user"]["must_change_password"] is True
    temp = r.json()["temporary_password"]
    assert (await client.get("/auth/me", headers=auth(staff))).status_code == 401
    login = await client.post("/auth/login", json={"email": "ravi@rao.in", "password": temp})
    assert login.status_code == 200
    staff = login.json()["token"]

    # Locked out after wrong passwords: unlock.
    for _ in range(get_settings().login_max_failures):
        await client.post("/auth/login", json={"email": "ravi@rao.in", "password": "wrong-pass-1"})
    users = (
        await client.get("/platform/users", headers=auth(admin), params={"status": "locked"})
    ).json()
    assert [u["id"] for u in users] == [sid]
    r = await client.post(f"/platform/users/{sid}/unlock", headers=auth(admin))
    assert r.json()["locked"] is False

    # Role change and sign-out end the current session.
    r = await client.patch(f"/platform/users/{sid}", headers=auth(admin), json={"role": "manager"})
    assert r.status_code == 200 and r.json()["role"] == "manager"
    assert (await client.get("/auth/me", headers=auth(staff))).status_code == 401

    # Deactivate, then reactivate.
    r = await client.patch(f"/platform/users/{sid}", headers=auth(admin), json={"is_active": False})
    assert r.json()["is_active"] is False
    login = await client.post("/auth/login", json={"email": "ravi@rao.in", "password": temp})
    assert login.status_code == 403
    deact = (
        await client.get("/platform/users", headers=auth(admin), params={"status": "deactivated"})
    ).json()
    assert [u["id"] for u in deact] == [sid]
    r = await client.patch(f"/platform/users/{sid}", headers=auth(admin), json={"is_active": True})
    assert r.json()["is_active"] is True

    # The firm sees each change in its own activity trail; the admin log lists them all.
    feed = [a["summary"] for a in (await client.get("/activity", headers=auth(other_owner))).json()]
    for what in (
        "reset the password",
        "unlocked sign-in",
        "role staff -> manager",
        "deactivated",
        "reactivated",
    ):
        assert any(f"Platform admin Priya Sharma: {what} for ravi" in x for x in feed), what
    audit = (await client.get("/platform/audit", headers=auth(admin))).json()
    assert len(audit) == 5 and audit[0]["firm_name"] == "Rao Associates"
    assert "reactivated" in audit[0]["summary"]


async def test_guards(client: AsyncClient, setup: dict) -> None:
    admin = setup["admin"]
    users = (await client.get("/platform/users", headers=auth(admin))).json()
    me = next(u for u in users if u["email"] == "owner@sharma.in")
    rao_owner = next(u for u in users if u["email"] == "owner@rao.in")
    # Not on yourself.
    r = await client.patch(
        f"/platform/users/{me['id']}", headers=auth(admin), json={"is_active": False}
    )
    assert r.status_code == 400
    # A firm keeps at least one owner.
    r = await client.patch(
        f"/platform/users/{rao_owner['id']}", headers=auth(admin), json={"is_active": False}
    )
    assert r.status_code == 400 and "only owner" in r.json()["detail"]
    r = await client.patch(
        f"/platform/users/{rao_owner['id']}", headers=auth(admin), json={"role": "staff"}
    )
    assert r.status_code == 400
    # Unknown user, unknown action.
    assert (
        await client.post("/platform/users/99999/sign-out", headers=auth(admin))
    ).status_code == 404
    r = await client.post(f"/platform/users/{rao_owner['id']}/impersonate", headers=auth(admin))
    assert r.status_code in (404, 405, 422)
    r = await client.post(f"/platform/users/{rao_owner['id']}/reset-2fa", headers=auth(admin))
    assert r.status_code == 400  # two-factor is not on


async def test_reset_two_factor_for_lost_phone(client: AsyncClient, setup: dict) -> None:
    admin, other_owner = setup["admin"], setup["other_owner"]
    await _enable_2fa(client, other_owner)
    users = (
        await client.get("/platform/users", headers=auth(admin), params={"status": "no_2fa"})
    ).json()
    assert "owner@rao.in" not in {u["email"] for u in users}
    rao_owner_id = (await client.get("/auth/me", headers=auth(other_owner))).json()["user"]["id"]
    r = await client.post(f"/platform/users/{rao_owner_id}/reset-2fa", headers=auth(admin))
    assert r.status_code == 200 and r.json()["totp_enabled"] is False
    login = await client.post("/auth/login", json={"email": "owner@rao.in", "password": PASSWORD})
    assert login.status_code == 200 and "token" in login.json()  # no code asked now


async def test_overview_and_firm_detail(client: AsyncClient, setup: dict) -> None:
    admin, other_owner = setup["admin"], setup["other_owner"]
    assert (await client.get("/platform/overview", headers=auth(other_owner))).status_code == 404
    ov = (await client.get("/platform/overview", headers=auth(admin))).json()
    k = ov["kpis"]
    assert k["firms"] == 2 and k["users"] == 3 and k["new_firms_30d"] == 2
    assert k["active_7d"] == 3 and k["with_2fa"] == 0
    assert len(ov["growth"]) == 12
    last = ov["growth"][-1]
    assert last["new_firms"] == 2 and last["new_users"] == 3 and last["active_users"] == 3
    kinds = {a["kind"] for a in ov["attention"]}
    assert "owner_2fa" in kinds and "locked" not in kinds

    firms = (await client.get("/platform/firms", headers=auth(admin))).json()
    rao = next(f for f in firms if f["name"] == "Rao Associates")
    d = (await client.get(f"/platform/firms/{rao['id']}", headers=auth(admin))).json()
    assert d["firm"]["members"] == 2
    assert d["owners"] == [{"name": "Priya Sharma", "email": "owner@rao.in"}]
    assert d["usage_30d"]["sign_ins"] == 1  # Ravi; the owner only signed up
    # People and settings activity only.
    assert all(a["kind"].split(".")[0] in ("user", "org", "platform") for a in d["activity"])
    assert (await client.get("/platform/firms/99999", headers=auth(admin))).status_code == 404


async def test_overview_counts_older_weeks_and_long_lists(
    client: AsyncClient, app: Any, setup: dict
) -> None:
    """Audit G8: the counts come from the database; check older weeks and the lists
    that show five names but count them all."""
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import update

    from gst_copilot.db.models import Activity, User
    from gst_copilot.db.session import get_session

    admin, other_owner = setup["admin"], setup["other_owner"]
    for i in range(7):  # invited three weeks ago, never signed in
        await add_member(client, other_owner, f"new{i}@rao.in", "staff")
    three_weeks = datetime.now(UTC) - timedelta(weeks=3)
    async for s in app.dependency_overrides[get_session]():
        await s.execute(
            update(User)
            .where(User.email.like("new%@rao.in"))
            .values(created_at=three_weeks, last_login_at=None)
        )
        ravi = (
            await s.execute(
                update(User)
                .where(User.email == "ravi@rao.in")
                .values(locked_until=datetime.now(UTC) + timedelta(minutes=10))
                .returning(User.id)
            )
        ).scalar_one()
        # Ravi was busy three weeks ago too: two events, counted once that week.
        for _ in range(2):
            s.add(
                Activity(
                    org_id=1, user_id=ravi, kind="user.login", summary="x", created_at=three_weeks
                )
            )
        await s.commit()
    ov = (await client.get("/platform/overview", headers=auth(admin))).json()
    assert ov["kpis"]["users"] == 10
    week = ov["growth"][-4]
    assert week["new_users"] == 7 and week["active_users"] == 1
    never = next(a for a in ov["attention"] if a["kind"] == "never")
    assert never["count"] == 7 and len(never["items"]) == 5
    locked = next(a for a in ov["attention"] if a["kind"] == "locked")
    assert locked["count"] == 1 and locked["items"] == ["ravi (Rao Associates)"]
