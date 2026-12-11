"""POST /close: the month-end close workflow (ADR 0031) on uploaded CSVs or demo data.

- POST /close             upload the purchase register and GSTR-2B, get the full report
- POST /close/stream      the same, as server-sent events: one `step` per finished step,
                          then `done` with the report (the UI shows the steps live)
- POST /close/demo        the same on synthetic data (recon/synth.py), no upload needed;
                          ?stream=true for events

Like /reconcile, the files are processed in memory and never stored; the audit trail
keeps their SHA-256 digests and the totals.
"""

import logging
from collections.abc import AsyncIterator
from dataclasses import asdict
from decimal import Decimal
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from gst_copilot.agent.close import DUE_DATE_NOTE, CloseReport, Step, run_close
from gst_copilot.api.ask import sse
from gst_copilot.api.reconcile import DraftGSTR3BResponse, read_upload, table4_response
from gst_copilot.config import get_settings
from gst_copilot.governance.audit import AuditLog, get_audit_log, sha256_hex
from gst_copilot.governance.tenant import get_tenant
from gst_copilot.logging import request_id_var
from gst_copilot.rag.llm import LLMClient, get_llm
from gst_copilot.recon import synth
from gst_copilot.recon.models import Invoice

log = logging.getLogger("gst_copilot.close")
router = APIRouter(tags=["month-end close"])


class StepOut(BaseModel):
    name: str
    title: str
    status: Literal["ok", "warning"]
    duration_ms: float
    summary: str
    data: dict[str, Any]


class ActionOut(BaseModel):
    priority: Literal["high", "medium", "low"]
    label: str
    title: str
    invoices: int
    tax: str
    action: str
    gstr3b_row: str
    citation: str
    owner: Literal["supplier", "books", "review"]


class FollowUpOut(BaseModel):
    supplier_gstin: str
    supplier_name: str
    invoices: list[dict[str, str]]
    tax_at_stake: str
    draft_message: str


class CloseResponse(BaseModel):
    period: str
    books_rows: int
    gstr2b_rows: int
    summary: dict[str, int]
    tax_by_label: dict[str, str]
    books_itc: str
    net_itc: str
    itc_at_risk: str
    risk_pct: float
    due_dates: dict[str, str]
    due_dates_note: str
    draft_3b: DraftGSTR3BResponse
    actions: list[ActionOut]
    follow_ups: list[FollowUpOut]
    narrative: str
    narrative_source: Literal["llm", "template"]
    narrative_rejected: str | None
    steps: list[StepOut]
    audit_seq: int | None = None  # this run's entry in GET /audit
    demo: bool = False
    disclaimer: str


def _step(s: Step) -> StepOut:
    return StepOut(**asdict(s))


def _response(r: CloseReport, audit_seq: int | None, demo: bool) -> CloseResponse:
    return CloseResponse(
        period=r.period,
        books_rows=r.books_rows,
        gstr2b_rows=r.gstr2b_rows,
        summary=r.summary,
        tax_by_label=r.tax_by_label,
        books_itc=r.books_itc,
        net_itc=r.net_itc,
        itc_at_risk=r.itc_at_risk,
        risk_pct=r.risk_pct,
        due_dates=r.due_dates,
        due_dates_note=DUE_DATE_NOTE,
        draft_3b=table4_response(r.draft_3b),
        actions=[ActionOut(**asdict(a)) for a in r.actions],
        follow_ups=[FollowUpOut(**asdict(f)) for f in r.follow_ups],
        narrative=r.narrative,
        narrative_source=r.narrative_source,
        narrative_rejected=r.narrative_rejected,
        steps=[_step(s) for s in r.steps],
        audit_seq=audit_seq,
        demo=demo,
        disclaimer=r.disclaimer,
    )


async def _audit(
    audit: AuditLog | None, tenant: str, r: CloseReport, digests: dict[str, str], demo: bool
) -> int | None:
    if audit is None:
        return None
    entry = await audit.record(
        tenant,
        "close",
        {
            **digests,
            "demo": demo,
            "period": r.period,
            "books_rows": r.books_rows,
            "gstr2b_rows": r.gstr2b_rows,
            "summary": r.summary,
            "net_itc": r.net_itc,
            "itc_at_risk": r.itc_at_risk,
            "narrative_source": r.narrative_source,
        },
        request_id_var.get(),
    )
    return entry.seq if entry else None


class _Run:
    """Inputs for one close: uploaded or synthetic."""

    def __init__(
        self,
        books: list[Invoice],
        twob: list[Invoice],
        digests: dict[str, str],
        period: str | None,
        tolerance: Decimal,
        demo: bool,
    ) -> None:
        self.books, self.twob, self.digests = books, twob, digests
        self.period, self.tolerance, self.demo = period, tolerance, demo


def _tolerance(value: float | None) -> Decimal:
    return Decimal(str(value if value is not None else get_settings().recon_tolerance_rupees))


async def _report(run: _Run, llm: LLMClient | None) -> CloseReport:
    try:
        async for event in run_close(run.books, run.twob, run.tolerance, run.period, llm):
            if isinstance(event, CloseReport):
                return event
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    raise RuntimeError("close workflow ended without a report")  # pragma: no cover


def _stream(
    run: _Run, llm: LLMClient | None, audit: AuditLog | None, tenant: str
) -> StreamingResponse:
    request_id = request_id_var.get()

    async def events() -> AsyncIterator[str]:
        token = request_id_var.set(request_id)
        try:
            async for event in run_close(run.books, run.twob, run.tolerance, run.period, llm):
                if isinstance(event, Step):
                    yield sse("step", _step(event))
                else:
                    seq = await _audit(audit, tenant, event, run.digests, run.demo)
                    yield sse("done", _response(event, seq, run.demo))
        except ValueError as exc:
            yield sse("error", {"detail": str(exc)})
        finally:
            request_id_var.reset(token)

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


async def _uploaded(
    purchase_register: UploadFile, gstr2b: UploadFile, period: str | None, tolerance: float | None
) -> _Run:
    books, books_sha = await read_upload(purchase_register, "books")
    twob, twob_sha = await read_upload(gstr2b, "gstr2b")
    digests = {"purchase_register_sha256": books_sha, "gstr2b_sha256": twob_sha}
    return _Run(books, twob, digests, period or None, _tolerance(tolerance), demo=False)


Books = Annotated[UploadFile, File(description="Your purchase register CSV")]
TwoB = Annotated[UploadFile, File(description="GSTR-2B (B2B invoices) CSV")]
Period = Annotated[str | None, Form(description="Return period YYYY-MM (default: from books)")]
Tolerance = Annotated[float | None, Query(ge=0, le=100, description="Rupees")]


@router.post("/close", response_model=CloseResponse)
async def close_endpoint(
    purchase_register: Books,
    gstr2b: TwoB,
    tenant: Annotated[str, Depends(get_tenant)],
    audit: Annotated[AuditLog | None, Depends(get_audit_log)],
    llm: Annotated[LLMClient | None, Depends(get_llm)],
    period: Period = None,
    tolerance: Tolerance = None,
) -> CloseResponse:
    run = await _uploaded(purchase_register, gstr2b, period, tolerance)
    report = await _report(run, llm)
    log.info("close", extra={"fields": {"period": report.period, **report.summary}})
    return _response(report, await _audit(audit, tenant, report, run.digests, False), False)


@router.post("/close/stream", response_class=StreamingResponse)
async def close_stream_endpoint(
    purchase_register: Books,
    gstr2b: TwoB,
    tenant: Annotated[str, Depends(get_tenant)],
    audit: Annotated[AuditLog | None, Depends(get_audit_log)],
    llm: Annotated[LLMClient | None, Depends(get_llm)],
    period: Period = None,
    tolerance: Tolerance = None,
) -> StreamingResponse:
    return _stream(
        await _uploaded(purchase_register, gstr2b, period, tolerance), llm, audit, tenant
    )


@router.post("/close/demo", response_model=CloseResponse)
async def close_demo_endpoint(
    tenant: Annotated[str, Depends(get_tenant)],
    audit: Annotated[AuditLog | None, Depends(get_audit_log)],
    llm: Annotated[LLMClient | None, Depends(get_llm)],
    seed: Annotated[int, Query(ge=0, le=10_000)] = 7,
    invoices: Annotated[int, Query(ge=20, le=2_000)] = 120,
    stream: bool = False,
) -> CloseResponse | StreamingResponse:
    """A month of synthetic invoices (hard cases included), closed end to end."""
    books, twob, _ = synth.generate(seed=seed, invoices=invoices, hard=True)
    digests = {"demo_data": sha256_hex(f"synth:{seed}:{invoices}:hard")}
    run = _Run(books, twob, digests, None, _tolerance(None), demo=True)
    if stream:
        return _stream(run, llm, audit, tenant)
    report = await _report(run, llm)
    return _response(report, await _audit(audit, tenant, report, digests, True), True)
