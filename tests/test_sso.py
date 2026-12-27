# ruff: noqa: F811  (pytest fixtures imported from test_workspace)
"""Sign in with Google / Microsoft (ADR 0047). The provider's token endpoint is faked."""

import base64
import json
import time
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest
from httpx import AsyncClient
from test_workspace import (  # noqa: F401
    PASSWORD,
    _code,
    _enable_2fa,
    add_member,
    app,
    auth,
    client,
    signup,
)

from gst_copilot.config import get_settings
from gst_copilot.workspace import sso

MS_WORK_TENANT = "72f988bf-0000-0000-0000-000000000000"


def _b64(d: dict[str, Any]) -> str:
    return base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()


def id_token(**claims: Any) -> str:
    return f"{_b64({'alg': 'RS256'})}.{_b64(claims)}.sig"


@pytest.fixture(autouse=True)
def providers(monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "google_client_id", "g-client")
    monkeypatch.setattr(s, "google_client_secret", "g-secret")
    monkeypatch.setattr(s, "microsoft_client_id", "m-client")
    monkeypatch.setattr(s, "microsoft_client_secret", "m-secret")
    monkeypatch.setattr(s, "microsoft_tenant", "common")
    monkeypatch.setattr(s, "app_base_url", "https://gst.example.in")


class Fake:
    """Stands in for the provider: answers the code exchange with these claims."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.claims: dict[str, Any] = {}
        self.calls: list[tuple[str, str]] = []

        async def exchange(p: sso.Provider, code: str, verifier: str) -> dict[str, Any]:
            self.calls.append((code, verifier))
            return {"id_token": id_token(**self.claims)}

        monkeypatch.setattr(sso, "exchange_code", exchange)


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> Fake:
    return Fake(monkeypatch)


async def sign_in(
    client: AsyncClient,
    fake: Fake,
    provider: str = "google",
    nonce: str | None = None,
    **claims: Any,
) -> str:
    """Start, then come back from the provider; the fragment /ui/ is sent to."""
    r = await client.get(f"/auth/sso/{provider}/start")
    assert r.status_code == 303
    q = parse_qs(urlparse(r.headers["location"]).query)
    assert q["redirect_uri"] == [f"https://gst.example.in/auth/sso/{provider}/callback"]
    assert q["code_challenge_method"] == ["S256"] and q["scope"] == ["openid email profile"]
    if provider == "google":
        base = {"iss": "https://accounts.google.com", "aud": "g-client", "email_verified": True}
    else:
        tid = claims.pop("tid", MS_WORK_TENANT)
        base = {"iss": f"https://login.microsoftonline.com/{tid}/v2.0", "aud": "m-client"}
        base["tid"] = tid
    fake.claims = {
        **base,
        "sub": "subject-1",
        "exp": int(time.time()) + 300,
        "nonce": nonce if nonce is not None else q["nonce"][0],
        "name": "Ravi",
        **claims,
    }
    r = await client.get(
        f"/auth/sso/{provider}/callback", params={"code": "the-code", "state": q["state"][0]}
    )
    assert r.status_code == 303
    loc = r.headers["location"]
    assert loc.startswith("/ui/#")
    return loc.removeprefix("/ui/#")


async def test_config_lists_providers(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    assert (await client.get("/auth/config")).json()["sso_providers"] == ["google", "microsoft"]
    monkeypatch.setattr(get_settings(), "microsoft_client_secret", "")
    assert (await client.get("/auth/config")).json()["sso_providers"] == ["google"]
    assert (await client.get("/auth/sso/microsoft/start")).status_code == 404
    assert (await client.get("/auth/sso/github/start")).status_code == 404


async def test_google_sign_in_links_then_matches_by_subject(
    client: AsyncClient, fake: Fake
) -> None:
    owner = await signup(client)
    await add_member(client, owner, "ravi@sharma.in", "staff")
    client.cookies.clear()

    assert await sign_in(client, fake, email="Ravi@Sharma.in") == "signedin"
    assert fake.calls[-1][0] == "the-code" and len(fake.calls[-1][1]) > 40
    me = await client.get("/auth/me")  # the session cookie was set
    assert me.status_code == 200 and me.json()["user"]["email"] == "ravi@sharma.in"
    feed = (await client.get("/activity", headers=auth(owner))).json()
    summaries = [a["summary"] for a in feed]
    assert any("linked their Google account" in x for x in summaries)
    assert any("signed in with Google" in x for x in summaries)

    # Later sign-ins match the linked subject, even if the Google email has changed.
    client.cookies.clear()
    assert await sign_in(client, fake, email="ravi.new@gmail.com") == "signedin"
    assert (await client.get("/auth/me")).json()["user"]["email"] == "ravi@sharma.in"

    # A different Google account that claims the same email is refused.
    client.cookies.clear()
    assert (
        await sign_in(client, fake, sub="someone-else", email="ravi@sharma.in")
        == "sso-error=other-account"
    )
    assert (await client.get("/auth/me")).status_code == 401


async def test_refusals(client: AsyncClient, fake: Fake) -> None:
    owner = await signup(client)
    uid, _ = await add_member(client, owner, "ravi@sharma.in", "staff")
    client.cookies.clear()
    assert await sign_in(client, fake, email="stranger@x.in") == "sso-error=no-account"
    assert (
        await sign_in(client, fake, email="ravi@sharma.in", email_verified=False)
        == "sso-error=unverified"
    )
    assert (
        await sign_in(client, fake, email="ravi@sharma.in", nonce="replayed") == "sso-error=failed"
    )
    assert (
        await sign_in(client, fake, email="ravi@sharma.in", aud="other-app") == "sso-error=failed"
    )
    assert (
        await sign_in(client, fake, email="ravi@sharma.in", iss="https://evil.example")
        == "sso-error=failed"
    )
    assert (
        await sign_in(client, fake, email="ravi@sharma.in", exp=int(time.time()) - 3600)
        == "sso-error=failed"
    )
    assert (await client.get("/auth/me")).status_code == 401

    # No state cookie (another browser, or the 10 minutes ran out), or a wrong state.
    r = await client.get("/auth/sso/google/start")
    state = parse_qs(urlparse(r.headers["location"]).query)["state"][0]
    r = await client.get("/auth/sso/google/callback", params={"code": "c", "state": state + "x"})
    assert r.headers["location"] == "/ui/#sso-error=expired"
    client.cookies.clear()
    r = await client.get("/auth/sso/google/callback", params={"code": "c", "state": state})
    assert r.headers["location"] == "/ui/#sso-error=expired"
    r = await client.get("/auth/sso/google/callback", params={"error": "access_denied"})
    assert r.headers["location"] == "/ui/#sso-error=cancelled"

    # Deactivated users cannot sign in this way either.
    r = await client.patch(f"/org/users/{uid}", headers=auth(owner), json={"is_active": False})
    assert r.status_code == 200, r.text
    client.cookies.clear()
    assert await sign_in(client, fake, email="ravi@sharma.in") == "sso-error=deactivated"


async def test_two_factor_still_asked(client: AsyncClient, fake: Fake) -> None:
    owner = await signup(client)
    secret, _ = await _enable_2fa(client, owner)
    client.cookies.clear()
    frag = await sign_in(client, fake, email="owner@sharma.in")
    assert frag.startswith("mfa=")
    assert (await client.get("/auth/me")).status_code == 401  # not signed in yet
    r = await client.post(
        "/auth/login/2fa", json={"mfa_token": frag.removeprefix("mfa="), "code": _code(secret, 1)}
    )
    assert r.status_code == 200, r.text


async def test_microsoft_work_email_needs_verified_domain(
    client: AsyncClient,
    fake: Fake,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner = await signup(client)
    await add_member(client, owner, "ravi@sharma.in", "staff")
    client.cookies.clear()
    # A work account's email is whatever its tenant admin typed, unless xms_edov says the
    # domain is verified.
    assert (
        await sign_in(client, fake, "microsoft", email="ravi@sharma.in") == "sso-error=unverified"
    )
    assert (
        await sign_in(client, fake, "microsoft", email="ravi@sharma.in", xms_edov=True)
        == "signedin"
    )
    # Personal Microsoft accounts are verified by Microsoft.
    await client.post("/auth/logout")
    client.cookies.clear()
    await add_member(client, owner, "asha@outlook.com", "staff")
    client.cookies.clear()
    frag = await sign_in(
        client, fake, "microsoft", sub="msa-1", tid=sso.MS_CONSUMER_TENANT, email="asha@outlook.com"
    )
    assert frag == "signedin"
    # Limited to one tenant: other tenants are refused.
    monkeypatch.setattr(get_settings(), "microsoft_tenant", "11111111-2222-3333-4444-555555555555")
    client.cookies.clear()
    assert (
        await sign_in(client, fake, "microsoft", email="ravi@sharma.in", xms_edov=True)
        == "sso-error=failed"
    )


async def test_erasing_a_user_removes_the_link(client: AsyncClient, fake: Fake) -> None:
    owner = await signup(client)
    uid, _ = await add_member(client, owner, "ravi@sharma.in", "staff")
    client.cookies.clear()
    assert await sign_in(client, fake, email="ravi@sharma.in") == "signedin"
    client.cookies.clear()
    r = await client.post(f"/org/users/{uid}/erase", headers=auth(owner))
    assert r.status_code in (200, 204), r.text
    assert await sign_in(client, fake, email="ravi@sharma.in") == "sso-error=no-account"
