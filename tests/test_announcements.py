# ruff: noqa: F811  (pytest fixtures imported from test_workspace)
"""Announcements and system status (ADR 0050)."""

from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from test_workspace import app, auth, client, signup  # noqa: F401

from gst_copilot.config import get_settings


@pytest.fixture
async def setup(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> dict[str, object]:
    admin = await signup(client)  # owner@sharma.in runs the platform
    rao = await signup(client, firm="Rao Associates", email="owner@rao.in")
    mehta = await signup(client, firm="Mehta Tax", email="owner@mehta.in")
    monkeypatch.setattr(get_settings(), "platform_admin_emails", "owner@sharma.in")
    return {"admin": admin, "rao": rao, "mehta": mehta}


async def test_announcements_reach_the_right_firms(client: AsyncClient, setup: dict) -> None:
    admin, rao, mehta = setup["admin"], setup["rao"], setup["mehta"]
    assert (
        await client.post("/platform/announcements", headers=auth(rao), json={"title": "Hi"})
    ).status_code == 404
    everyone = await client.post(
        "/platform/announcements",
        headers=auth(admin),
        json={
            "title": "Maintenance on Sunday",
            "body": "10 pm to 11 pm IST",
            "level": "maintenance",
        },
    )
    assert everyone.status_code == 201 and everyone.json()["state"] == "live"
    firms = (await client.get("/platform/firms", headers=auth(admin))).json()
    rao_id = next(f["id"] for f in firms if f["name"] == "Rao Associates")
    only_rao = await client.post(
        "/platform/announcements",
        headers=auth(admin),
        json={"title": "Your seats were raised", "firm_id": rao_id},
    )
    assert only_rao.json()["firm_name"] == "Rao Associates"
    later = datetime.now(UTC) + timedelta(days=2)
    scheduled = await client.post(
        "/platform/announcements",
        headers=auth(admin),
        json={"title": "New feature next week", "starts_at": later.isoformat()},
    )
    assert scheduled.json()["state"] == "scheduled"

    titles = lambda r: [a["title"] for a in r.json()]  # noqa: E731
    assert set(titles(await client.get("/announcements/current", headers=auth(rao)))) == {
        "Maintenance on Sunday",
        "Your seats were raised",
    }
    assert titles(await client.get("/announcements/current", headers=auth(mehta))) == [
        "Maintenance on Sunday"
    ]

    # End one now; edit another; times must make sense.
    r = await client.post(
        f"/platform/announcements/{everyone.json()['id']}/end", headers=auth(admin)
    )
    assert r.json()["state"] == "ended"
    assert (await client.get("/announcements/current", headers=auth(mehta))).json() == []
    r = await client.put(
        f"/platform/announcements/{only_rao.json()['id']}",
        headers=auth(admin),
        json={"title": "Your seats were raised to 40", "firm_id": rao_id, "level": "info"},
    )
    assert r.json()["title"] == "Your seats were raised to 40"
    bad = await client.post(
        "/platform/announcements",
        headers=auth(admin),
        json={
            "title": "Backwards",
            "ends_at": (datetime.now(UTC) - timedelta(hours=1)).isoformat(),
        },
    )
    assert bad.status_code == 422
    assert (
        await client.post(
            "/platform/announcements", headers=auth(admin), json={"title": "x y", "firm_id": 99999}
        )
    ).status_code == 422
    assert len((await client.get("/platform/announcements", headers=auth(admin))).json()) == 3
    r = await client.delete(
        f"/platform/announcements/{scheduled.json()['id']}", headers=auth(admin)
    )
    assert r.status_code == 204


async def test_system_status(
    client: AsyncClient, setup: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    admin, rao = setup["admin"], setup["rao"]
    assert (await client.get("/platform/system", headers=auth(rao))).status_code == 404
    s = get_settings()
    monkeypatch.setattr(s, "email_backend", "none")
    monkeypatch.setattr(s, "google_client_id", "id-only")
    monkeypatch.setattr(s, "google_client_secret", "")
    monkeypatch.setattr(s, "jobs_token", "")
    monkeypatch.setattr(s, "smtp_password", "never-shown")
    r = await client.get("/platform/system", headers=auth(admin))
    assert r.status_code == 200 and "never-shown" not in r.text and "id-only" not in r.text
    body = r.json()
    checks = {c["key"]: c for c in body["checks"]}
    assert checks["email"]["status"] == "warn" and "EMAIL_BACKEND" in checks["email"]["fix"]
    assert checks["sso_google"]["status"] == "bad"
    assert checks["sso_microsoft"]["status"] == "info"
    assert checks["jobs"]["status"] == "warn"
    assert body["checks"][0]["status"] == "bad"  # worst first
    assert body["admins"] == [
        {
            "email": "owner@sharma.in",
            "name": "Priya Sharma",
            "has_account": True,
            "two_factor": False,
        }
    ]
