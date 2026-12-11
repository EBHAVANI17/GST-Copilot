"""Month-end close workflow (ADR 0031): steps, numbers, guarded summary, API."""

import json
from collections.abc import AsyncIterator
from decimal import Decimal
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from gst_copilot.agent.close import (
    SUPPLIER_LABELS,
    CloseReport,
    Step,
    due_dates,
    inr,
    narrate,
    run_close,
    verify_numbers,
)
from gst_copilot.api.main import create_app
from gst_copilot.client import parse_sse
from gst_copilot.governance.audit import InMemoryAuditLog, get_audit_log, sha256_hex
from gst_copilot.rag.llm import Completion, LLMError, get_llm
from gst_copilot.recon import synth
from gst_copilot.recon.csvio import write_invoices
from gst_copilot.recon.gstr3b import compile_table4
from gst_copilot.recon.matcher import reconcile

TOL = Decimal("1.00")


def test_due_dates() -> None:
    assert due_dates("2026-04") == {
        "gstr1_suppliers": "2026-05-11",
        "gstr2b_generated": "2026-05-14",
        "gstr3b_due": "2026-05-20",
        "itc_time_limit_s16_4": "2027-11-30",
    }
    assert due_dates("2026-12")["gstr3b_due"] == "2027-01-20"
    # January to March belong to the financial year that ended that March.
    assert due_dates("2027-02")["itc_time_limit_s16_4"] == "2027-11-30"


def test_inr() -> None:
    assert inr(Decimal("1244428.76")) == "Rs 12,44,428.76"
    assert inr("100") == "Rs 100.00" and inr("-1234567") == "-Rs 12,34,567.00"


async def _run(**kw: object) -> tuple[list[Step], CloseReport]:
    books, twob, _ = synth.generate(seed=7, invoices=120, hard=True)
    events = [e async for e in run_close(books, twob, TOL, **kw)]  # type: ignore[arg-type]
    *steps, report = events
    assert isinstance(report, CloseReport)
    return steps, report  # type: ignore[return-value]


async def test_steps_run_in_order_and_numbers_add_up() -> None:
    steps, report = await _run()
    assert [s.name for s in steps] == [
        "validate", "reconcile", "assess", "draft", "plan", "summarise",
    ]  # fmt: skip
    assert report.steps == steps and report.period == "2026-04"

    books, twob, _ = synth.generate(seed=7, invoices=120, hard=True)
    t4 = compile_table4(books, twob, reconcile(books, twob, TOL))
    assert Decimal(report.net_itc) == t4.c_net_itc.tax.total
    books_itc = sum(b.total_tax for b in books)
    assert Decimal(report.books_itc) == books_itc
    assert Decimal(report.itc_at_risk) == books_itc - t4.c_net_itc.tax.total
    assert sum(report.summary.values()) == len(reconcile(books, twob, TOL))


async def test_actions_and_supplier_notes() -> None:
    _, report = await _run()
    ranks = [{"high": 0, "medium": 1, "low": 2}[a.priority] for a in report.actions]
    assert ranks == sorted(ranks) and "matched" not in {a.label for a in report.actions}
    assert all(a.citation for a in report.actions)

    supplier_tax = sum(Decimal(report.tax_by_label.get(lb, "0")) for lb in SUPPLIER_LABELS)
    assert sum(Decimal(f.tax_at_stake) for f in report.follow_ups) == supplier_tax
    note = report.follow_ups[0]
    assert note.supplier_gstin in note.draft_message and "2026-05-11" in note.draft_message
    assert {i["issue"] for i in note.invoices} <= set(SUPPLIER_LABELS)


async def test_bad_period() -> None:
    with pytest.raises(ValueError, match="YYYY-MM"):
        await _run(period="April")


# ---------- the guarded summary ----------

FACTS = {"period": "2026-04", "net_itc": "3333645.81", "itc_at_risk": "1244428.76",
         "risk_pct": 27.2, "gstr3b_due": "2026-05-20", "books_itc": "4578074.57",
         "mismatched": 85, "top_supplier": "", "top_supplier_tax": ""}  # fmt: skip


class Says:
    def __init__(self, text: str | Exception) -> None:
        self.text = text

    async def complete(self, messages: list[dict[str, str]]) -> Completion:
        if isinstance(self.text, Exception):
            raise self.text
        assert json.loads(messages[1]["content"]) == FACTS  # the model sees only the facts
        return Completion(self.text, "fake", None, None)


def test_verify_numbers_accepts_formats_and_dates() -> None:
    ok = "You can claim Rs 33,33,645.81 for April 2026; 27.2% at risk. File by 20 May (2026-05-20)."
    assert verify_numbers(ok, FACTS) == []
    assert verify_numbers("At risk: Rs 12,50,000.", FACTS) == ["1250000"]


async def test_llm_summary_kept_when_numbers_check_out() -> None:
    text = "- Claim Rs 33,33,645.81 for 2026-04.\n- 27.2% is at risk."
    summary, source, rejected = await narrate(FACTS, Says(text))
    assert (summary, source, rejected) == (text, "llm", None)


async def test_llm_summary_with_an_invented_number_is_replaced() -> None:
    summary, source, rejected = await narrate(FACTS, Says("You will save Rs 5,00,000 in tax."))
    assert source == "template" and rejected and "500000" in rejected
    assert "Rs 33,33,645.81" in summary


async def test_llm_down_falls_back_to_template() -> None:
    _, source, rejected = await narrate(FACTS, Says(LLMError("boom")))
    assert source == "template" and rejected == "the language model is unavailable"


# ---------- API ----------


@pytest.fixture
def audit_log() -> InMemoryAuditLog:
    return InMemoryAuditLog()


@pytest.fixture
async def client(audit_log: InMemoryAuditLog) -> AsyncIterator[AsyncClient]:
    app = create_app()
    app.dependency_overrides[get_llm] = lambda: None
    app.dependency_overrides[get_audit_log] = lambda: audit_log
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        yield c


def _files(tmp_path: Path) -> dict[str, tuple[str, bytes, str]]:
    books, twob, _ = synth.generate(seed=2, invoices=40)
    write_invoices(tmp_path / "b.csv", books, "books")
    write_invoices(tmp_path / "g.csv", twob, "gstr2b")
    return {
        "purchase_register": ("b.csv", (tmp_path / "b.csv").read_bytes(), "text/csv"),
        "gstr2b": ("g.csv", (tmp_path / "g.csv").read_bytes(), "text/csv"),
    }


async def test_close_upload(
    client: AsyncClient, tmp_path: Path, audit_log: InMemoryAuditLog
) -> None:
    files = _files(tmp_path)
    r = await client.post("/close", files=files, headers={"X-Tenant-ID": "acme"})
    assert r.status_code == 200
    body = r.json()
    assert body["period"] == "2026-04" and body["narrative_source"] == "template"
    assert body["draft_3b"]["c_net_itc"]["tax"]["total"] == body["net_itc"]
    assert len(body["steps"]) == 6 and body["audit_seq"] == 1 and not body["demo"]
    (entry,) = await audit_log.all("acme")
    assert entry.action == "close"
    assert entry.detail["purchase_register_sha256"] == sha256_hex(files["purchase_register"][1])


async def test_close_bad_period_is_422(client: AsyncClient, tmp_path: Path) -> None:
    r = await client.post("/close", files=_files(tmp_path), data={"period": "2026-13"})
    assert r.status_code == 422 and "YYYY-MM" in r.text


async def test_close_stream_sends_steps_then_done(client: AsyncClient) -> None:
    r = await client.post("/close/demo?stream=true&invoices=60")
    assert r.headers["content-type"].startswith("text/event-stream")
    events = list(parse_sse(iter(r.text.splitlines())))
    names = [e for e, _ in events]
    assert names == ["step"] * 6 + ["done"]
    done = events[-1][1]
    assert done["demo"] is True and done["audit_seq"] == 1
    assert [s["name"] for s in done["steps"]] == [d["name"] for _, d in events[:-1]]
