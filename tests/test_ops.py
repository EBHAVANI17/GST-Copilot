# ruff: noqa: F811  (pytest fixtures imported from test_workspace)
"""ADR 0053: email outbox, job runs and error events."""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import update
from test_workspace import app, auth, client, signup  # noqa: F401

from gst_copilot.config import get_settings
from gst_copilot.db.models import EmailOutbox
from gst_copilot.db.session import get_session
from gst_copilot.workspace import mailer

JOBS = {"Authorization": "Bearer jobs-token-value"}


@pytest.fixture
async def admin(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> str:
    s = get_settings()
    monkeypatch.setattr(s, "jobs_token", "jobs-token-value")
    token = await signup(client)  # owner@sharma.in runs the platform; email off: verified
    monkeypatch.setattr(s, "email_backend", "memory")
    mailer.OUTBOX.clear()
    monkeypatch.setattr(s, "platform_admin_emails", "owner@sharma.in")
    return token


REAL_DELIVER = mailer.deliver


def _failing(
    monkeypatch: pytest.MonkeyPatch, error: str | None = "SMTPServerDisconnected: x"
) -> None:
    """Make delivery fail with error, or (None) work again through the memory backend."""

    async def deliver(to: str, subject: str, body: str) -> str | None:
        return error

    monkeypatch.setattr(mailer, "deliver", deliver if error else REAL_DELIVER)


async def _emails(client: AsyncClient, token: str, **params: Any) -> dict[str, Any]:
    r = await client.get("/platform/emails", headers=auth(token), params=params)
    assert r.status_code == 200, r.text
    return r.json()


async def _age(app: FastAPI, **values: Any) -> None:
    async for s in app.dependency_overrides[get_session]():
        await s.execute(update(EmailOutbox).values(**values))
        await s.commit()


async def test_sent_email_is_logged_without_its_body(
    client: AsyncClient, app: FastAPI, admin: str
) -> None:
    assert (await client.post("/auth/forgot", json={"email": "owner@sharma.in"})).status_code == 202
    log = await _emails(client, admin)
    (row,) = log["items"]
    assert row["kind"] == "reset" and row["status"] == "sent" and row["attempts"] == 1
    assert row["firm_name"] == "Sharma & Co" and row["can_retry"] is False
    assert log["counts"]["sent"] == 1
    async for s in app.dependency_overrides[get_session]():
        stored = await s.get(EmailOutbox, row["id"])
        assert stored is not None and stored.body == ""  # the reset link is not kept


async def test_failed_email_is_retried_then_given_up(
    client: AsyncClient, app: FastAPI, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _failing(monkeypatch)
    await client.post("/auth/forgot", json={"email": "owner@sharma.in"})
    (row,) = (await _emails(client, admin, state="failed"))["items"]
    assert row["last_error"].startswith("SMTPServerDisconnected") and row["can_retry"]
    # Not due yet: the job leaves it.
    r = await client.post("/internal/jobs/email-retry", headers=JOBS)
    assert r.json()["retried"] == 0
    # The console retries at once; still failing counts an attempt.
    r = await client.post(f"/platform/emails/{row['id']}/retry", headers=auth(admin))
    assert r.json()["attempts"] == 2 and r.json()["status"] == "failed"
    # Due now, and the server works again: the job sends it.
    _failing(monkeypatch, None)
    await _age(app, next_attempt_at=datetime.now(UTC) - timedelta(minutes=1))
    r = await client.post("/internal/jobs/email-retry", headers=JOBS)
    assert r.json() | {"job": None} == {
        "job": None,
        "retried": 1,
        "sent": 1,
        "failed": 0,
        "expired": 0,
    }
    assert (await _emails(client, admin))["items"][0]["status"] == "sent"
    assert len(mailer.OUTBOX) == 1
    # Sent: nothing to retry.
    r = await client.post(f"/platform/emails/{row['id']}/retry", headers=auth(admin))
    assert r.status_code == 409

    # A second email that never gets through is given up after 5 attempts.
    _failing(monkeypatch)
    await client.post("/auth/forgot", json={"email": "owner@sharma.in"})
    new = (await _emails(client, admin, state="failed"))["items"][0]["id"]
    for _ in range(4):
        r = await client.post(f"/platform/emails/{new}/retry", headers=auth(admin))
    assert r.json()["status"] == "gave_up" and r.json()["attempts"] == 5
    assert r.json()["can_retry"] is False


async def test_unsent_email_expires_after_a_day(
    client: AsyncClient, app: FastAPI, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _failing(monkeypatch)
    await client.post("/auth/forgot", json={"email": "owner@sharma.in"})
    await _age(app, created_at=datetime.now(UTC) - timedelta(days=2))
    r = await client.post("/platform/emails/retry-due", headers=auth(admin))
    assert r.json()["expired"] == 1
    (row,) = (await _emails(client, admin))["items"]
    assert row["status"] == "gave_up" and row["can_retry"] is False


async def test_email_log_is_platform_only(client: AsyncClient, admin: str) -> None:
    firm = await signup(client, firm="Rao Associates", email="owner@rao.in")
    assert (await client.get("/platform/emails", headers=auth(firm))).status_code == 404
    assert (await client.post("/platform/emails/retry-due", headers=auth(firm))).status_code == 404


async def test_reminders_run_once_a_day(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    r = await client.post("/internal/jobs/due-reminders", headers=JOBS)
    assert r.status_code == 200 and "skipped" not in r.json()
    r = await client.post("/internal/jobs/due-reminders", headers=JOBS)
    assert r.json()["skipped"] is True and "already ran" in r.json()["reason"]
    r = await client.post("/internal/jobs/due-reminders?force=true", headers=JOBS)
    assert "skipped" not in r.json()
    system = (await client.get("/platform/system", headers=auth(admin))).json()
    jobs = {j["job"]: j for j in system["ops"]["jobs"]}
    assert jobs["due-reminders"]["status"] == "ok"
    assert jobs["retention-purge"]["status"] == "never"
    check = next(c for c in system["checks"] if c["key"] == "jobs")
    assert check["status"] == "ok"

    # A failing job is recorded as failed and shows on System status.
    async def boom(session: Any) -> int:
        raise RuntimeError("SMTP pool exhausted")

    monkeypatch.setattr("gst_copilot.workspace.reminders.send_due_reminders", boom)
    with pytest.raises(RuntimeError):
        await client.post("/internal/jobs/due-reminders?force=true", headers=JOBS)
    system = (await client.get("/platform/system", headers=auth(admin))).json()
    jobs = {j["job"]: j for j in system["ops"]["jobs"]}
    assert jobs["due-reminders"]["status"] == "failed"
    assert jobs["due-reminders"]["error"] == "RuntimeError: SMTP pool exhausted"
    check = next(c for c in system["checks"] if c["key"] == "jobs")
    assert check["status"] == "bad" and "SMTP pool exhausted" in check["detail"]


async def test_unhandled_errors_are_recorded(app: FastAPI, admin: str) -> None:
    async def explode(order_id: int) -> None:
        raise ValueError(f"bad total for order {order_id}\nsecond line with details")

    app.add_api_route("/test-boom/{order_id}", explode)
    from httpx import ASGITransport

    async with AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://t"
    ) as c:
        r = await c.get("/test-boom/42", headers={**auth(admin), "x-request-id": "req-abc"})
        assert r.status_code == 500 and r.json()["request_id"] == "req-abc"
        await c.get("/test-boom/43", headers=auth(admin))
        system = (await c.get("/platform/system", headers=auth(admin))).json()
    assert system["ops"]["errors_24h"] == 2
    (group,) = system["ops"]["error_groups"]
    assert group["route"] == "/test-boom/{order_id}"  # the template, not the raw path
    assert group["error_type"] == "ValueError" and group["count"] == 2
    assert group["last_message"] == "bad total for order 43"  # first line only
    check = next(c for c in system["checks"] if c["key"] == "errors")
    assert check["status"] == "warn"


async def test_retention_purge_removes_old_operations_records(
    client: AsyncClient, app: FastAPI, admin: str
) -> None:
    from gst_copilot.db.models import ErrorEvent, JobRun

    old = datetime.now(UTC) - timedelta(days=100)
    async for s in app.dependency_overrides[get_session]():
        s.add(ErrorEvent(method="GET", route="/x", error_type="E", message="", created_at=old))
        s.add(ErrorEvent(method="GET", route="/y", error_type="E", message=""))
        s.add(JobRun(job="email-retry", run_key="k", status="ok", started_at=old))
        s.add(
            EmailOutbox(
                to_addr="a@b.in",
                subject="s",
                body="",
                kind="other",
                status="sent",
                attempts=1,
                created_at=old,
            )
        )
        await s.commit()
    r = await client.post("/internal/jobs/retention-purge", headers=JOBS)
    removed = r.json()["removed"]
    assert removed["error_events"] == 1 and removed["job_runs"] == 1
    assert removed["email_outbox"] == 1
