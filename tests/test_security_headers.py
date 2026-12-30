"""ADR 0053: security headers, and endpoints closed by default where deployed."""

import pytest
from httpx import ASGITransport, AsyncClient

from gst_copilot.api.main import CSP, create_app
from gst_copilot.config import get_settings


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://t")


async def test_headers_on_ui_and_api() -> None:
    async with _client() as c:
        for path in ("/ui/", "/health", "/no/such/path"):
            r = await c.get(path)
            assert r.headers["content-security-policy"] == CSP, path
            assert "script-src 'self';" in CSP and "unsafe-eval" not in CSP
            assert r.headers["permissions-policy"].startswith("camera=()")
            assert r.headers["cross-origin-opener-policy"] == "same-origin"
            assert r.headers["x-frame-options"] == "DENY"
            assert "strict-transport-security" not in r.headers  # local
        # The interactive docs load their own scripts; they are local-only and exempt.
        r = await c.get("/docs")
        assert r.status_code == 200 and "content-security-policy" not in r.headers


async def test_deployed_closes_docs_and_metrics(monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "app_env", "production")
    monkeypatch.setattr(s, "secret_key", "x" * 48)
    monkeypatch.setattr(s, "metrics_token", "")
    async with _client() as c:
        for path in ("/docs", "/redoc", "/openapi.json", "/metrics"):
            assert (await c.get(path)).status_code == 404, path
        r = await c.get("/health")
        assert r.headers["strict-transport-security"].startswith("max-age=31536000")
    monkeypatch.setattr(s, "metrics_token", "t0ken")
    monkeypatch.setattr(s, "api_docs_enabled", True)
    async with _client() as c:
        assert (await c.get("/metrics")).status_code == 404
        r = await c.get("/metrics", headers={"Authorization": "Bearer t0ken"})
        assert r.status_code == 200
        assert (await c.get("/openapi.json")).status_code == 200


def test_ui_has_no_inline_scripts() -> None:
    from pathlib import Path

    ui = Path(__file__).parents[1] / "src" / "gst_copilot" / "ui"
    for html in ui.glob("*.html"):
        text = html.read_text()
        assert "<script>" not in text, html.name  # CSP blocks inline scripts
        assert " onclick=" not in text and " onload=" not in text, html.name
