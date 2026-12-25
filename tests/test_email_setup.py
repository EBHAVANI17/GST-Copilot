"""The admin's test email: it reports which email setting is wrong (ADR 0046)."""

import smtplib
from typing import Any

import pytest
from httpx import AsyncClient
from test_workspace import add_member, app, auth, client, signup  # noqa: F401

from gst_copilot.config import get_settings
from gst_copilot.workspace import mailer


async def test_test_email(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    s = get_settings()
    owner = await signup(client)
    _, staff = await add_member(client, owner, "ravi@sharma.in", "staff")
    assert (await client.post("/org/test-email", headers=auth(staff))).status_code == 403

    monkeypatch.setattr(s, "email_backend", "none")
    r = (await client.post("/org/test-email", headers=auth(owner))).json()
    assert r["sent"] is False and "EMAIL_BACKEND=smtp" in r["detail"]

    monkeypatch.setattr(s, "email_backend", "memory")
    mailer.OUTBOX.clear()
    r = (await client.post("/org/test-email", headers=auth(owner))).json()
    assert r["sent"] is True and r["to"] == "owner@sharma.in" and "localhost" in r["detail"]
    assert mailer.OUTBOX[-1].to == "owner@sharma.in" and "works" in mailer.OUTBOX[-1].body

    monkeypatch.setattr(s, "email_backend", "smtp")
    monkeypatch.setattr(s, "smtp_host", "smtp.example.test")
    monkeypatch.setattr(s, "smtp_password", "secret-value-xyz")

    def refuse(_: Any) -> None:
        raise smtplib.SMTPAuthenticationError(535, b"bad credentials")

    monkeypatch.setattr(mailer, "_smtp_send", refuse)
    r = (await client.post("/org/test-email", headers=auth(owner))).json()
    assert r["sent"] is False and "username or password" in r["detail"]
    assert "secret-value-xyz" not in r["detail"]

    def unreachable(_: Any) -> None:
        raise ConnectionRefusedError("no route")

    monkeypatch.setattr(mailer, "_smtp_send", unreachable)
    r = (await client.post("/org/test-email", headers=auth(owner))).json()
    assert r["sent"] is False and "smtp.example.test:587" in r["detail"]

    monkeypatch.setattr(mailer, "_smtp_send", lambda _: None)
    monkeypatch.setattr(s, "app_base_url", "https://gst.example.in")
    r = (await client.post("/org/test-email", headers=auth(owner))).json()
    assert r["sent"] is True and "localhost" not in r["detail"]
