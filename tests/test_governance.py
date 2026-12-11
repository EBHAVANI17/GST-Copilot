"""M7 governance (ADR 0030): personal-data masking, tenants, the hash-chained audit trail."""

import tempfile
from collections.abc import AsyncIterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from gst_copilot.api.main import create_app
from gst_copilot.config import get_settings
from gst_copilot.db.session import get_session
from gst_copilot.embeddings import FakeEmbedder, get_embedder
from gst_copilot.governance.audit import (
    GENESIS,
    InMemoryAuditLog,
    entry_hash,
    get_audit_log,
    sha256_hex,
    verify_chain,
)
from gst_copilot.governance.pii import luhn_ok, mask, verhoeff_ok
from gst_copilot.governance.tenant import normalise
from gst_copilot.observe.store import get_ask_recorder
from gst_copilot.rag import service
from gst_copilot.rag.llm import Completion, get_llm
from gst_copilot.rag.rerank import get_reranker
from gst_copilot.rag.retriever import RetrievedChunk

# ---------- personal data ----------


def test_check_digits() -> None:
    assert verhoeff_ok("234123412346") and not verhoeff_ok("234123412345")
    assert luhn_ok("4111111111111111") and not luhn_ok("4111111111111112")


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("my PAN is ABCPE1234F", "PAN"),
        ("Aadhaar 2341 2341 2346", "AADHAAR"),
        ("call +91 98765 43210", "PHONE"),
        ("write to owner@example.co.in", "EMAIL"),
        ("card 4111-1111-1111-1111", "CARD"),
        ("A/c No. 123456789012 at SBI", "BANK_ACCOUNT"),
    ],
)
def test_masks_each_kind(text: str, kind: str) -> None:
    result = mask(text)
    assert result.found == {kind: 1}
    assert f"[{kind}]" in result.text


def test_keeps_gstin_amounts_dates_and_section_numbers() -> None:
    text = (
        "Is ITC on invoice of Rs 2500000 dated 2026-10-15 from 27AAPFU0939F1ZV allowed "
        "under section 16(2) if paid within 180 days? Total 234567890123."
    )
    result = mask(text)
    assert result.text == text and not result.masked


def test_masks_several_and_counts_them() -> None:
    result = mask("PAN ABCPE1234F, alt PAN ABCPF1234G, mail a@b.in")
    assert result.found == {"PAN": 2, "EMAIL": 1}
    assert "ABCPE1234F" not in result.text and "a@b.in" not in result.text


# ---------- tenants ----------


def test_tenant_ids() -> None:
    assert normalise(None) == "default" and normalise("  ") == "default"
    assert normalise("Acme-Traders_01") == "acme-traders_01"
    for bad in ["-acme", "acme corp", "a" * 64, "x;drop", "../etc"]:
        with pytest.raises(ValueError):
            normalise(bad)


# ---------- audit chain ----------


async def test_chain_links_and_verifies() -> None:
    log = InMemoryAuditLog()
    for i in range(3):
        await log.record("acme", "ask", {"n": i}, f"req-{i}")
    entries = await log.all("acme")
    assert [e.seq for e in entries] == [1, 2, 3]
    assert entries[0].prev_hash == GENESIS and entries[1].prev_hash == entries[0].hash
    check = verify_chain(entries)
    assert check.ok and check.entries == 3 and check.head_hash == entries[-1].hash


async def test_chain_detects_edit_delete_and_reorder() -> None:
    log = InMemoryAuditLog()
    for i in range(4):
        await log.record("acme", "reconcile", {"rows": i}, None)
    e = await log.all("acme")

    edited = [e[0], replace(e[1], detail={"rows": 999}), e[2], e[3]]
    assert verify_chain(edited).first_bad_seq == 2
    assert verify_chain(edited).reason == "hash does not match contents"

    deleted = [e[0], e[2], e[3]]
    assert not verify_chain(deleted).ok and verify_chain(deleted).first_bad_seq == 3

    # Even a forger who recomputes the edited entry's own hash breaks the next link.
    forged = replace(e[1], detail={"rows": 999})
    forged = replace(
        forged,
        hash=entry_hash(
            forged.tenant_id, 2, forged.created_at, None, forged.action, forged.detail,
            forged.prev_hash,
        ),
    )  # fmt: skip
    check = verify_chain([e[0], forged, e[2], e[3]])
    assert check.first_bad_seq == 3 and check.reason == "prev_hash does not link"


async def test_tenants_have_separate_chains() -> None:
    log = InMemoryAuditLog()
    await log.record("acme", "ask", {}, None)
    await log.record("globex", "ask", {}, None)
    await log.record("acme", "ask", {}, None)
    assert [e.seq for e in await log.all("acme")] == [1, 2]
    assert [e.seq for e in await log.all("globex")] == [1]


def test_digest() -> None:
    assert sha256_hex("abc") == sha256_hex(b"abc")
    assert len(sha256_hex("abc")) == 64


# ---------- API ----------

CHUNKS = [RetrievedChunk("SAMPLE-ACT", "Act", "https://x/act", 0, "apply within 30 days", 0.9)]


class SeesQuestion:
    """A fake model that remembers what it was sent."""

    def __init__(self) -> None:
        self.seen: list[str] = []

    async def complete(self, messages: list[dict[str, str]]) -> Completion:
        self.seen.append(messages[-1]["content"])
        return Completion("Apply within 30 days. [SAMPLE-ACT#0]", "fake", 10, 5)


@pytest.fixture
def audit_log() -> InMemoryAuditLog:
    return InMemoryAuditLog()


@pytest.fixture
async def client(
    monkeypatch: pytest.MonkeyPatch, audit_log: InMemoryAuditLog
) -> AsyncIterator[AsyncClient]:
    async def fake_search(*args: Any, **kwargs: Any) -> list[RetrievedChunk]:
        return CHUNKS

    monkeypatch.setattr(service, "search", fake_search)
    monkeypatch.setattr(service, "candidate_pool", fake_search)
    monkeypatch.setenv("CONTEXT_EXPANSION", "none")
    monkeypatch.setenv("QUERY_EXPANSION", "none")
    get_settings.cache_clear()

    async def no_session() -> AsyncIterator[None]:
        yield None

    app = create_app()
    app.dependency_overrides[get_reranker] = lambda: None
    app.dependency_overrides[get_ask_recorder] = lambda: None
    app.dependency_overrides[get_session] = no_session
    app.dependency_overrides[get_embedder] = lambda: FakeEmbedder(384)
    app.dependency_overrides[get_audit_log] = lambda: audit_log
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        c.app = app  # type: ignore[attr-defined]
        yield c


async def test_ask_masks_personal_data_before_the_model(
    client: AsyncClient, audit_log: InMemoryAuditLog
) -> None:
    llm = SeesQuestion()
    client.app.dependency_overrides[get_llm] = lambda: llm  # type: ignore[attr-defined]
    question = "My PAN is ABCPE1234F, phone 9876543210. When must I apply?"
    r = await client.post("/ask", json={"question": question}, headers={"X-Tenant-ID": "acme"})
    assert r.status_code == 200
    body = r.json()
    assert body["pii_masked"] == {"PAN": 1, "PHONE": 1}
    assert "ABCPE1234F" not in llm.seen[0] and "9876543210" not in llm.seen[0]
    assert "[PAN]" in llm.seen[0]
    assert body["grounding"]["score"] == 1.0

    (entry,) = await audit_log.all("acme")
    assert entry.action == "ask" and entry.detail["pii_masked"] == {"PAN": 1, "PHONE": 1}
    assert entry.detail["question_sha256"] == sha256_hex(
        "My PAN is [PAN], phone [PHONE]. When must I apply?"
    )
    assert "ABCPE1234F" not in str(entry.detail)


async def test_masking_can_be_switched_off(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PII_MASKING", "false")
    get_settings.cache_clear()
    r = await client.post("/ask", json={"question": "PAN ABCPE1234F registration?"})
    assert r.json()["pii_masked"] == {}


async def test_bad_tenant_header_is_rejected(client: AsyncClient) -> None:
    r = await client.post(
        "/ask", json={"question": "registration?"}, headers={"X-Tenant-ID": "a b"}
    )
    assert r.status_code == 400 and "X-Tenant-ID" in r.text


async def test_audit_endpoints_are_per_tenant(
    client: AsyncClient, audit_log: InMemoryAuditLog
) -> None:
    for tenant in ("acme", "acme", "globex"):
        await client.post(
            "/ask", json={"question": "When must I register?"}, headers={"X-Tenant-ID": tenant}
        )
    acme = (await client.get("/audit", headers={"X-Tenant-ID": "acme"})).json()
    assert acme["tenant"] == "acme" and [e["seq"] for e in acme["entries"]] == [2, 1]
    ok = (await client.get("/audit/verify", headers={"X-Tenant-ID": "acme"})).json()
    assert ok["ok"] and ok["entries"] == 2 and ok["head_hash"] == acme["entries"][0]["hash"]

    chain = audit_log.entries["acme"]
    chain[0] = replace(chain[0], action="tampered")
    bad = (await client.get("/audit/verify", headers={"X-Tenant-ID": "acme"})).json()
    assert not bad["ok"] and bad["first_bad_seq"] == 1
    # The other tenant's trail is untouched.
    assert (await client.get("/audit/verify", headers={"X-Tenant-ID": "globex"})).json()["ok"]


async def test_reconcile_and_invoice_checks_are_audited(
    client: AsyncClient, audit_log: InMemoryAuditLog
) -> None:
    from gst_copilot.recon import synth
    from gst_copilot.recon.csvio import write_invoices

    books, twob, _ = synth.generate(seed=3, invoices=12)
    with tempfile.TemporaryDirectory() as d:
        write_invoices(Path(d) / "b.csv", books, "books")
        write_invoices(Path(d) / "g.csv", twob, "gstr2b")
        b, g = (Path(d) / "b.csv").read_bytes(), (Path(d) / "g.csv").read_bytes()
    files = {"purchase_register": ("b.csv", b, "text/csv"), "gstr2b": ("g.csv", g, "text/csv")}
    assert (await client.post("/reconcile", files=files)).status_code == 200
    invoice = {
        "supplier_gstin": "27AAPFU0939F1ZV",
        "invoice_no": "INV-1",
        "invoice_date": "2026-10-15",
        "place_of_supply": "29",
        "taxable_value": "100.00",
        "igst": "18.00",
        "invoice_total": "118.00",
    }
    assert (await client.post("/check-invoice", json=invoice)).status_code == 200

    rec, inv = await audit_log.all("default")
    assert rec.action == "reconcile" and rec.detail["purchase_register_sha256"] == sha256_hex(b)
    assert rec.detail["books_rows"] == len(books)
    assert inv.action == "check_invoice" and inv.detail["ok"] is True
    assert verify_chain([rec, inv]).ok


async def test_audit_off_gives_503(client: AsyncClient) -> None:
    client.app.dependency_overrides[get_audit_log] = lambda: None  # type: ignore[attr-defined]
    assert (await client.get("/audit")).status_code == 503
