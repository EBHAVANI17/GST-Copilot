"""Tests for the frontend UI endpoints and static assets."""

import re
from collections.abc import AsyncIterator

import pytest
from httpx import ASGITransport, AsyncClient

from gst_copilot.api.main import UI_DIR, create_app


@pytest.fixture
async def client() -> AsyncIterator[AsyncClient]:
    async with AsyncClient(
        transport=ASGITransport(app=create_app()),
        base_url="http://testserver",
        follow_redirects=False,
    ) as c:
        yield c


async def test_root_serves_landing(client: AsyncClient) -> None:
    response = await client.get("/")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "GST Compliance Co-Pilot" in response.text
    assert "Open GST Copilot" in response.text


async def test_ui_index_served(client: AsyncClient) -> None:
    response = await client.get("/ui/")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    text = response.text
    assert "GST Copilot" in text
    assert "Ask Law" in text
    assert "Reconcile ITC" in text
    assert "Check Invoice" in text
    assert "In-Memory Processing, With a Spooling Boundary" in text
    assert "Exit demo" in text
    assert 'class="app-sidebar"' in text
    assert 'id="sidebar-back"' in text
    assert "Mismatch labels and Table 4" in text
    assert 'id="onboarding-card"' in text
    assert "from zero to your first reconciliation" in text
    assert 'data-goto-module="tab-reconcile"' in text
    assert 'data-goto-module="tab-invoice"' in text
    assert "no invoice rows are saved between sessions" in text
    assert "spool to the server's temp directory" in text
    assert 'id="onboarding-hide"' in text
    assert 'id="sidebar-guide"' in text


async def test_ui_discloses_storage_and_unimplemented_capabilities(client: AsyncClient) -> None:
    """The workspace must not claim persistence, gating or routing it does not have."""
    text = (await client.get("/ui/")).text

    # Reconciliation spooling boundary, and the separate Ask Law persistence path.
    assert "In-Memory Processing, With a Spooling Boundary" in text
    assert "spool to the server's temp directory" in text
    assert "Questions Are Stored" in text
    assert "ask_logs" in text
    assert "ASK_LOG_ENABLED" in text
    assert "No Raw Invoice Field Logging" in text

    # Capabilities that are proposed or absent must say so.
    assert "Proposed Design, Not Implemented" in text
    assert "no confidence score is computed anywhere in the backend" in text
    assert "no approval workflow" in text
    assert "NOT IMPLEMENTED: there is no reviewer account" in text
    assert "OpenTelemetry is NOT integrated" in text
    assert "There is NO server-side intent classifier" in text
    assert "no dual-engine orchestration" in text
    assert "Reported, Not a Gate" in text
    assert "not a filed or certified return" in text
    assert "semantic entailment is not implemented" in text

    # The superseded overclaims must not come back.
    for stale in [
        "Strict In-Memory Processing",
        "processed in-memory only",
        "Zero-PII Logs",
        "Zero Raw Field Logging",
        "Parent-Child Chunking",
        "BGE-large-en",
        "Top-20 candidates",
        "Query Intent Classifier",
        "Intent Router",
        "2-Layer Citation Gate",
        "Guardrails Gate",
        "state-code range not enforced",
        "not reachable from the current CSV input contract",
        "financial reconciliation balance validation",
    ]:
        assert stale not in text, f"superseded claim is back in the UI: {stale}"


async def test_ui_retrieval_claims_match_production_settings(client: AsyncClient) -> None:
    """Model names, dimensions and candidate counts in the blueprint must match config."""
    from gst_copilot.config import get_settings

    s = get_settings()
    text = (await client.get("/ui/")).text
    assert s.embedding_model in text
    assert f"{s.embedding_dim}-dim" in text
    assert s.reranker_model in text
    assert f"rerank_candidates={s.rerank_candidates}" in text
    assert f"rrf_k={s.rrf_k}" in text
    # The default mode is vector-only, so hybrid must be labelled opt-in.
    assert s.retrieval_mode == "vector"
    assert "RETRIEVAL_MODE=hybrid" in text
    assert "the default is vector-only" in text


async def test_login_page_served(client: AsyncClient) -> None:
    response = await client.get("/login")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "Continue with Google" in response.text
    assert "Continue with Microsoft" in response.text
    assert "Sign in" in response.text
    assert "Enter demo workspace" in response.text
    assert "Passwords are never checked or sent" in response.text


async def test_register_page_served(client: AsyncClient) -> None:
    response = await client.get("/register")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "Create your account" in response.text
    assert "Sign up with Google" in response.text
    assert "Enter demo workspace" in response.text
    assert "No account is created" in response.text
    assert "nothing is sent to a server" in response.text


async def test_ui_static_assets_served(client: AsyncClient) -> None:
    for filename, expected_mime in [
        ("favicon.svg", "image/svg+xml"),
        ("app.css", "text/css"),
        ("auth.css", "text/css"),
        ("app.js", "javascript"),
    ]:
        res = await client.get(f"/ui/{filename}")
        assert res.status_code == 200, f"Failed to fetch {filename}"
        assert expected_mime in res.headers["content-type"]


def test_no_emojis_in_frontend_assets() -> None:
    """Strict adherence to the professional UI guideline: SVGs only, zero emojis."""
    # Common Unicode emoji ranges
    emoji_pattern = re.compile(
        r"[\U0001F600-\U0001F64F"  # emoticons
        r"\U0001F300-\U0001F5FF"  # symbols & pictographs
        r"\U0001F680-\U0001F6FF"  # transport & map
        r"\U0001F1E0-\U0001F1FF"  # flags
        r"\U00002702-\U000027B0"  # dingbats
        r"\U0001F900-\U0001F9FF"  # supplemental symbols
        r"\U0001FA70-\U0001FAFF]"  # symbols extended
    )

    for asset in [
        "index.html",
        "landing.html",
        "login.html",
        "register.html",
        "app.css",
        "auth.css",
        "app.js",
        "favicon.svg",
    ]:
        path = UI_DIR / asset
        assert path.exists(), f"{asset} does not exist"
        content = path.read_text(encoding="utf-8")
        matches = emoji_pattern.findall(content)
        assert not matches, f"Found emoji(s) {matches} in {asset}!"
