"""Asynchronous Reconciliation Job Engine (ADR 0027, Enterprise Milestone P2).

Manages background reconciliation jobs for high-throughput invoice processing.
Supports immediate job ID issuance, progress tracking, and cached Excel pack generation.
"""

import asyncio
import logging
import uuid
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Literal

from gst_copilot.recon.export_excel import generate_reconciliation_excel_pack
from gst_copilot.recon.gstr3b import DraftTable4, compile_table4
from gst_copilot.recon.matcher import Result, reconcile
from gst_copilot.recon.parsers import parse_financial_upload

log = logging.getLogger("gst_copilot.recon.jobs")

JobStatus = Literal["PENDING", "PROCESSING", "COMPLETED", "FAILED"]


@dataclass
class ReconciliationJob:
    job_id: str
    created_at: datetime
    status: JobStatus = "PENDING"
    progress_pct: int = 0
    stage: str = "Queued"
    books_filename: str = "purchase_register"
    gstr2b_filename: str = "gstr2b"
    books_count: int = 0
    gstr2b_count: int = 0
    summary: dict[str, int] = field(default_factory=dict)
    results: list[Result] = field(default_factory=list)
    draft_3b: DraftTable4 | None = None
    excel_bytes: bytes | None = None
    error_message: str | None = None
    tolerance: Decimal = Decimal("1.00")
    date_tolerance_days: int = 30
    claim_date: date | None = None


# Thread-safe in-memory job store (survives requests within the process)
_JOBS: dict[str, ReconciliationJob] = {}
_MAX_STORED_JOBS = 100


def create_job(
    books_filename: str,
    gstr2b_filename: str,
    tolerance: Decimal = Decimal("1.00"),
    date_tolerance_days: int = 30,
    claim_date: date | None = None,
) -> ReconciliationJob:
    """Create and register a new reconciliation job."""
    # Evict oldest jobs if store exceeds limit
    if len(_JOBS) >= _MAX_STORED_JOBS:
        oldest_key = min(_JOBS.keys(), key=lambda k: _JOBS[k].created_at)
        _JOBS.pop(oldest_key, None)

    job_id = str(uuid.uuid4())
    job = ReconciliationJob(
        job_id=job_id,
        created_at=datetime.now(UTC),
        books_filename=books_filename,
        gstr2b_filename=gstr2b_filename,
        tolerance=tolerance,
        date_tolerance_days=date_tolerance_days,
        claim_date=claim_date,
    )
    _JOBS[job_id] = job
    return job


def get_job(job_id: str) -> ReconciliationJob | None:
    """Retrieve a job by its unique identifier."""
    return _JOBS.get(job_id)


def list_jobs() -> list[ReconciliationJob]:
    """List all registered jobs, newest first."""
    return sorted(_JOBS.values(), key=lambda j: j.created_at, reverse=True)


async def execute_reconciliation_job(
    job_id: str,
    books_data: bytes,
    gstr2b_data: bytes,
) -> None:
    """Execute the multi-pass reconciliation workflow in the background with progress updates."""
    job = _JOBS.get(job_id)
    if not job:
        log.error("Job %s not found in store", job_id)
        return

    job.status = "PROCESSING"
    job.stage = "Parsing uploaded financial documents"
    job.progress_pct = 15

    try:
        # 1. Parse financial files (in separate executor to avoid blocking event loop)
        loop = asyncio.get_running_loop()
        books, _ = await loop.run_in_executor(
            None, parse_financial_upload, books_data, job.books_filename, "books"
        )
        job.books_count = len(books)
        job.progress_pct = 35

        twob, _ = await loop.run_in_executor(
            None, parse_financial_upload, gstr2b_data, job.gstr2b_filename, "gstr2b"
        )
        job.gstr2b_count = len(twob)
        job.progress_pct = 50

        # 2. Multi-pass Reconciliation Matching
        job.stage = f"Reconciling {len(books)} books vs {len(twob)} GSTR-2B invoices"
        results = await loop.run_in_executor(
            None, reconcile, books, twob, job.tolerance, job.date_tolerance_days
        )
        job.results = results
        job.summary = dict(Counter(r.label for r in results))
        job.progress_pct = 75

        # 3. Form GSTR-3B Table 4 Statutory Compilation
        job.stage = "Compiling Form GSTR-3B Table 4 return draft"
        draft_3b = await loop.run_in_executor(
            None, compile_table4, books, twob, results, job.claim_date
        )
        job.draft_3b = draft_3b
        job.progress_pct = 90

        # 4. Pre-generate Multi-Tab Excel Pack
        job.stage = "Generating Multi-Tab Excel Reconciliation Pack"
        excel_bytes = await loop.run_in_executor(
            None, generate_reconciliation_excel_pack, books, twob, results, draft_3b, job.tolerance
        )
        job.excel_bytes = excel_bytes

        # Done
        job.status = "COMPLETED"
        job.stage = "Reconciliation completed successfully"
        job.progress_pct = 100
        log.info(
            "Job %s completed successfully: %d books, %d 2b rows",
            job_id,
            len(books),
            len(twob),
        )

    except Exception as exc:
        job.status = "FAILED"
        job.stage = f"Failed: {exc}"
        job.error_message = str(exc)
        log.exception("Job %s failed with error", job_id)
