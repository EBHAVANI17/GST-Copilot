"""M12: Prometheus metrics (ADR 0036)."""

from collections.abc import AsyncIterator

import pytest
from httpx import ASGITransport, AsyncClient

from gst_copilot import metrics
from gst_copilot.api.main import create_app
from gst_copilot.config import get_settings


@pytest.fixture
async def client() -> AsyncIterator[AsyncClient]:
    metrics.reset()
    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://t") as c:
        yield c


async def test_metrics_count_requests_by_route_template(client: AsyncClient) -> None:
    await client.get("/health")
    await client.get("/health")
    await client.get("/auth/config")
    await client.get("/no/such/path")
    r = await client.get("/metrics")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/plain")
    text = r.text
    assert 'http_requests_total{method="GET",route="/health",status="200"} 2' in text
    assert 'route="/auth/config"' in text
    assert 'route="unmatched",status="404"' in text  # raw paths never become labels
    assert 'http_request_duration_seconds_bucket{route="/health",le="+Inf"} 2' in text
    assert "gst_build_info{version=" in text


async def test_metrics_token_and_switch(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "metrics_token", "s3cret")
    assert (await client.get("/metrics")).status_code == 404
    r = await client.get("/metrics", headers={"Authorization": "Bearer s3cret"})
    assert r.status_code == 200
    monkeypatch.setattr(get_settings(), "metrics_enabled", False)
    r = await client.get("/metrics", headers={"Authorization": "Bearer s3cret"})
    assert r.status_code == 404
