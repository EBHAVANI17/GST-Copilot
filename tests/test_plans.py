# ruff: noqa: F811  (pytest fixtures imported from test_workspace)
"""Plans catalog and trials (ADR 0052)."""

from datetime import date, timedelta

import pytest
from httpx import AsyncClient
from test_workspace import add_member, app, auth, client, signup  # noqa: F401

from gst_copilot.api.plans import trial_state
from gst_copilot.config import get_settings


@pytest.fixture
async def admin(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    a = await signup(client)  # owner@sharma.in runs the platform
    monkeypatch.setattr(get_settings(), "platform_admin_emails", "owner@sharma.in")
    return a


def test_trial_state() -> None:
    today = date(2027, 1, 10)
    assert trial_state(None, today) is None
    assert trial_state(date(2027, 1, 30), today) == "active"
    assert trial_state(date(2027, 1, 17), today) == "ending"
    assert trial_state(date(2027, 1, 10), today) == "ending"
    assert trial_state(date(2027, 1, 9), today) == "ended"


async def test_plan_catalog_and_signup(client: AsyncClient, admin: dict) -> None:
    starter = {"key": "starter", "name": "Starter", "seat_limit": 5, "price_month": 999}
    r = await client.post("/platform/plans", headers=auth(admin), json=starter)
    assert r.status_code == 201 and r.json()["is_default"] is False
    assert (
        await client.post("/platform/plans", headers=auth(admin), json=starter)
    ).status_code == 409
    bad = {**starter, "key": "Pro Plan!"}
    assert (await client.post("/platform/plans", headers=auth(admin), json=bad)).status_code == 422
    pro = {
        "key": "pro",
        "name": "Pro",
        "seat_limit": 0,
        "trial_days": 14,
        "is_default": True,
        "description": "Unlimited seats",
    }
    pro_id = (await client.post("/platform/plans", headers=auth(admin), json=pro)).json()["id"]
    plans = (await client.get("/platform/plans", headers=auth(admin))).json()
    assert [p["key"] for p in plans if p["is_default"]] == ["pro"]

    # A new sign-up starts on the default plan, with its seats and trial.
    rao = await signup(client, firm="Rao Associates", email="owner@rao.in")
    mine = (await client.get("/org/plan", headers=auth(rao))).json()
    assert mine["key"] == "pro" and mine["name"] == "Pro" and mine["seat_limit"] == 0
    assert mine["trial_days_left"] == 14 and mine["trial_state"] == "active"
    assert mine["seats_used"] == 1
    # Staff see it too; only the platform manages plans.
    await add_member(client, rao, "meena@rao.in", "staff")
    assert (await client.get("/platform/plans", headers=auth(rao))).status_code == 404

    # Firms on a plan cannot lose it; the default must move before it can be unset.
    pro_put = {k: v for k, v in pro.items() if k != "key"}
    r = await client.put(
        f"/platform/plans/{pro_id}", headers=auth(admin), json={**pro_put, "is_default": False}
    )
    assert r.status_code == 409
    assert (
        await client.delete(f"/platform/plans/{pro_id}", headers=auth(admin))
    ).status_code == 409
    starter_id = next(p["id"] for p in plans if p["key"] == "starter")
    r = await client.put(
        f"/platform/plans/{starter_id}", headers=auth(admin), json={**starter, "is_default": True}
    )
    assert r.status_code == 200 and r.json()["is_default"] is True
    r = await client.delete(f"/platform/plans/{pro_id}", headers=auth(admin))
    assert r.status_code == 409 and "Firms are on this plan" in r.json()["detail"]


async def test_firm_trial_changes(client: AsyncClient, admin: dict) -> None:
    rao = await signup(client, firm="Rao Associates", email="owner@rao.in")
    fid = next(
        f["id"]
        for f in (await client.get("/platform/firms", headers=auth(admin))).json()
        if f["name"] == "Rao Associates"
    )
    ends = date.today() + timedelta(days=3)
    r = await client.patch(
        f"/platform/firms/{fid}", headers=auth(admin), json={"trial_ends_at": ends.isoformat()}
    )
    assert r.json()["trial_ends_at"] == ends.isoformat()
    assert (await client.get("/org/plan", headers=auth(rao))).json()["trial_state"] == "ending"
    ov = (await client.get("/platform/overview", headers=auth(admin))).json()
    trials = next(a for a in ov["attention"] if a["kind"] == "trials")
    assert trials["items"] == ["Rao Associates: 3 day(s) left"]
    # Other changes keep the trial; null ends it. The firm's activity shows both.
    r = await client.patch(f"/platform/firms/{fid}", headers=auth(admin), json={"seat_limit": 9})
    assert r.json()["trial_ends_at"] == ends.isoformat()
    r = await client.patch(
        f"/platform/firms/{fid}", headers=auth(admin), json={"trial_ends_at": None}
    )
    assert r.json()["trial_ends_at"] is None
    detail = (await client.get(f"/platform/firms/{fid}", headers=auth(admin))).json()
    summaries = " ".join(e["summary"] for e in detail["activity"])
    assert f"trial until {ends.isoformat()}" in summaries and "trial ended" in summaries
    mine = (await client.get("/org/plan", headers=auth(rao))).json()
    assert (
        mine["trial_state"] is None and mine["in_catalog"] is False and mine["name"] == "Standard"
    )
