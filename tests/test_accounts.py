# ruff: noqa: F811  (pytest fixtures imported from test_workspace)
"""ADR 0054: email verification and signed-in devices."""

from typing import Any

from httpx import AsyncClient
from test_workspace import PASSWORD, app, auth, client, outbox, signup  # noqa: F401

from gst_copilot.workspace.devices import describe, ip_hint
from gst_copilot.workspace.security import create_token


def _verify_token(body: str) -> str:
    return body.split("#verify=")[1].split()[0]


def test_device_description_and_ip_hint() -> None:
    chrome_win = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0 Safari/537.36"
    )
    assert describe(chrome_win) == "Chrome on Windows"
    assert describe("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0) Version/18.0 Safari/604.1") == (
        "Safari on iPhone"
    )
    assert describe("python-httpx/0.28") == "App or script"
    assert describe("") == "Unknown device"
    assert ip_hint("203.0.113.57") == "203.0.113.x"
    assert ip_hint("2001:db8:85a3::8a2e:370:7334") == "2001:0db8:85a3::x"
    assert ip_hint("not-an-ip") == ""


async def test_signup_asks_to_verify_email(client: AsyncClient, outbox: list[Any]) -> None:
    owner = await signup(client)
    me = (await client.get("/auth/me", headers=auth(owner))).json()
    assert me["user"]["email_verified"] is False
    (mail,) = outbox
    assert mail.subject == "Confirm your email for GST Copilot"
    token = _verify_token(mail.body)
    # A new link on request; then either link works, once or more.
    r = await client.post("/auth/verify-email/resend", headers=auth(owner))
    assert r.status_code == 202 and len(outbox) == 2
    assert (await client.post("/auth/verify-email", json={"token": "nope"})).status_code == 400
    assert (await client.post("/auth/verify-email", json={"token": token})).status_code == 204
    assert (await client.post("/auth/verify-email", json={"token": token})).status_code == 204
    me = (await client.get("/auth/me", headers=auth(owner))).json()
    assert me["user"]["email_verified"] is True
    r = await client.post("/auth/verify-email/resend", headers=auth(owner))
    assert r.status_code == 409


async def test_without_email_signup_is_verified(client: AsyncClient) -> None:
    owner = await signup(client)
    me = (await client.get("/auth/me", headers=auth(owner))).json()
    assert me["user"]["email_verified"] is True


async def test_invite_link_verifies(client: AsyncClient, outbox: list[Any]) -> None:
    owner = await signup(client)
    outbox.clear()
    r = await client.post(
        "/org/users",
        headers=auth(owner),
        json={"email": "ravi@sharma.in", "full_name": "Ravi Kumar"},
    )
    assert r.json()["invite_sent"] is True
    token = outbox[-1].body.split("#setpw=")[1].split()[0]
    r = await client.post(
        "/auth/set-password", json={"token": token, "new_password": "fresh-pass-77"}
    )
    assert r.json()["user"]["email_verified"] is True


async def _login(client: AsyncClient, ua: str) -> str:
    r = await client.post(
        "/auth/login",
        json={"email": "owner@sharma.in", "password": PASSWORD},
        headers={"user-agent": ua},
    )
    assert r.status_code == 200
    return str(r.json()["token"])


async def test_signed_in_devices(client: AsyncClient) -> None:
    await signup(client)
    laptop = await _login(client, "Mozilla/5.0 (Windows NT 10.0) Chrome/131.0 Safari/537.36")
    phone = await _login(client, "Mozilla/5.0 (Linux; Android 15) Chrome/131.0 Mobile Safari")
    devices = (await client.get("/auth/sessions", headers=auth(laptop))).json()
    assert len(devices) == 3  # sign-up, laptop, phone
    current = [d for d in devices if d["current"]]
    assert len(current) == 1 and current[0]["device"] == "Chrome on Windows"
    other = next(d for d in devices if d["device"] == "Chrome on Android")
    # Sign the phone out from the laptop: its token stops working at once.
    r = await client.delete(f"/auth/sessions/{other['id']}", headers=auth(laptop))
    assert r.status_code == 204
    assert (await client.get("/auth/me", headers=auth(phone))).status_code == 401
    assert (await client.get("/auth/me", headers=auth(laptop))).status_code == 200
    # Signing out ends the session on the server too, not only the cookie.
    assert (await client.post("/auth/logout", headers=auth(laptop))).status_code == 204
    assert (await client.get("/auth/me", headers=auth(laptop))).status_code == 401


async def test_sessions_are_private_and_old_tokens_still_work(client: AsyncClient) -> None:
    owner = await signup(client)
    rao = await signup(client, firm="Rao Associates", email="owner@rao.in")
    mine = (await client.get("/auth/sessions", headers=auth(owner))).json()
    r = await client.delete(f"/auth/sessions/{mine[0]['id']}", headers=auth(rao))
    assert r.status_code == 404
    # A token from before devices were recorded (no sid) works until it expires.
    me = (await client.get("/auth/me", headers=auth(owner))).json()
    legacy = create_token(me["user"]["id"], me["org"]["id"], 0)
    assert (await client.get("/auth/me", headers=auth(legacy))).status_code == 200
    # Sign out everywhere ends every device.
    assert (await client.post("/auth/logout-all", headers=auth(owner))).status_code == 204
    assert (await client.get("/auth/me", headers=auth(owner))).status_code == 401
    assert (await client.get("/auth/me", headers=auth(legacy))).status_code == 401
