# ruff: noqa: F811  (pytest fixtures imported from test_workspace)
"""ADR 0063: the daily quality-report job; aggregates only, admins told of breaches."""

from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from test_quality import FakeSession, _row
from test_workspace import app, auth, client, signup  # noqa: F401

from gst_copilot.config import get_settings
from gst_copilot.db.models import AskLog
from gst_copilot.evals import online

JOBS = {"Authorization": "Bearer jobs-token-value"}


async def test_quality_report_job(
    app: FastAPI, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "jobs_token", "jobs-token-value")
    monkeypatch.setattr(s, "platform_admin_emails", "owner@sharma.in")
    monkeypatch.setattr(s, "quality_min_answers", 3)
    token = await signup(client)
    assert (await client.post("/internal/jobs/quality-report")).status_code == 401

    # ask_logs is Postgres-only (JSONB), so feed the report its rows here; the SQL is
    # run against Postgres by the CLI check. Everything else is the real job.
    rows: list[AskLog] = []
    real_build = online.build

    async def build(session: Any, since: Any, until: Any = None) -> Any:
        return await real_build(FakeSession(rows), since, until)

    monkeypatch.setattr(online, "build", build)
    r = await client.post("/internal/jobs/quality-report", headers=JOBS)
    assert r.status_code == 200, r.text
    assert r.json()["ok"] is True and r.json()["overall"]["answers"] == 0

    rows += [
        _row(i, question=f"secret client question {i}", refused=i < 3, cited=[]) for i in range(4)
    ]
    r = await client.post("/internal/jobs/quality-report?hours=2", headers=JOBS)
    out = r.json()
    assert out["ok"] is False and out["overall"]["refusal_rate"] == 0.75
    assert "refusal_rate" in [b["metric"] for b in out["breaches"]]
    assert "secret client question" not in r.text  # aggregates only
    assert out["admins_notified"] == 1

    bell = (await client.get("/notifications", headers=auth(token))).json()
    items = bell["items"] if isinstance(bell, dict) else bell
    assert any(n["title"].startswith("Answer quality:") for n in items)
