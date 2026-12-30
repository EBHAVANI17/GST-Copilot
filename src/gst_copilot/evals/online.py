"""Quality of real answers, from the ask log (ADR 0063).

Offline evals (golden, holdout, safety sets) check a change before it ships; this checks
what users actually got. Every answer is already logged with its passages, scores,
citations, timings, tokens, prompt version and the user's vote, so no LLM is needed:

- rates: refused, partial, truncated, answers with no citation, answers where the model
  cited a passage it was not given, answers built on weak evidence (best passage
  below QUALITY_LOW_EVIDENCE_SCORE), and "not helpful" votes
- latency: p50 and p95 per stage (first token, generate, retrieve, ...)
- the same by prompt version, to compare versions on live traffic
- gates: each rate against its limit, only once there are QUALITY_MIN_ANSWERS answers

It also lists golden-set candidates: answers voted not helpful, refused, or with an
invented citation. A person reviews them and adds the right ones to evals/golden.jsonl,
so production failures become regression tests.

    python -m gst_copilot.evals.online --hours 24 --out reports --candidates
    POST /internal/jobs/quality-report   (daily; aggregates only, no question text)
"""

import argparse
import asyncio
import json
import math
import sys
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from gst_copilot.config import get_settings
from gst_copilot.db.models import AskLog

LATENCY_STAGES = ("first_token", "generate", "retrieve", "rerank", "embed")


def percentile(values: list[float], q: float) -> float | None:
    """Nearest-rank percentile (q in 0..100); None for no values."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(q / 100 * len(ordered)))
    return round(ordered[rank - 1], 1)


def _rate(n: int, d: int) -> float | None:
    return round(n / d, 4) if d else None


@dataclass
class Slice:
    answers: int = 0
    refused: int = 0
    partial: int = 0
    truncated: int = 0
    uncited: int = 0
    invalid_citation: int = 0
    weak_evidence: int = 0
    votes: int = 0
    down: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency: dict[str, list[float]] = field(default_factory=dict)

    def add(self, row: AskLog, low_score: float) -> None:
        self.answers += 1
        self.refused += row.refused
        self.partial += row.partial
        self.truncated += row.truncated
        answered = not row.refused
        self.uncited += answered and not row.cited
        self.invalid_citation += bool(row.invalid_citations)
        scores = [float(str(r.get("score") or 0)) for r in row.retrieved or []]
        self.weak_evidence += answered and (not scores or max(scores) < low_score)
        if row.feedback:
            self.votes += 1
            self.down += row.feedback < 0
        self.prompt_tokens += row.prompt_tokens or 0
        self.completion_tokens += row.completion_tokens or 0
        for stage in LATENCY_STAGES:
            ms = (row.timings_ms or {}).get(stage)
            if ms is not None:
                self.latency.setdefault(stage, []).append(float(ms))

    def summary(self) -> dict[str, Any]:
        answered = self.answers - self.refused
        return {
            "answers": self.answers,
            "refusal_rate": _rate(self.refused, self.answers),
            "partial_rate": _rate(self.partial, self.answers),
            "truncation_rate": _rate(self.truncated, self.answers),
            "uncited_rate": _rate(self.uncited, answered),
            "invalid_citation_rate": _rate(self.invalid_citation, self.answers),
            "weak_evidence_rate": _rate(self.weak_evidence, answered),
            "votes": self.votes,
            "not_helpful_rate": _rate(self.down, self.votes),
            "avg_prompt_tokens": round(self.prompt_tokens / self.answers) if self.answers else None,
            "avg_completion_tokens": (
                round(self.completion_tokens / self.answers) if self.answers else None
            ),
            "latency_ms": {
                st: {"p50": percentile(v, 50), "p95": percentile(v, 95)}
                for st, v in sorted(self.latency.items())
            },
        }


# (metric, limit, lower is better) -> breached when value > limit
def _limits() -> dict[str, float]:
    s = get_settings()
    return {
        "refusal_rate": s.quality_max_refusal_rate,
        "invalid_citation_rate": s.quality_max_invalid_citation_rate,
        "uncited_rate": s.quality_max_uncited_rate,
        "weak_evidence_rate": s.quality_max_weak_evidence_rate,
        "not_helpful_rate": s.quality_max_not_helpful_rate,
        "truncation_rate": s.quality_max_truncation_rate,
    }


def gates(summary: dict[str, Any]) -> list[dict[str, Any]]:
    """Breached limits; none until there is enough traffic to judge."""
    s = get_settings()
    if summary["answers"] < s.quality_min_answers:
        return []
    out = []
    for metric, limit in _limits().items():
        value = summary.get(metric)
        if metric == "not_helpful_rate" and summary["votes"] < s.quality_min_votes:
            continue
        if value is not None and value > limit:
            out.append({"metric": metric, "value": value, "limit": limit})
    p95 = summary["latency_ms"].get("first_token", {}).get("p95")
    if p95 is not None and p95 > s.quality_max_p95_first_token_ms:
        out.append(
            {
                "metric": "p95_first_token_ms",
                "value": p95,
                "limit": s.quality_max_p95_first_token_ms,
            }
        )
    return out


def candidate(row: AskLog) -> dict[str, Any] | None:
    reasons = []
    if row.feedback is not None and row.feedback < 0:
        reasons.append("voted not helpful")
    if row.invalid_citations:
        reasons.append("cited a passage it was not given")
    if row.refused:
        reasons.append("refused")
    if not reasons:
        return None
    return {
        "id": f"prod-{row.id}",
        "question": row.question,
        "type": "needs_review",
        "reasons": reasons,
        "answer": row.answer,
        "cited": row.cited,
        "retrieved": [r.get("ref") for r in (row.retrieved or [])][:8],
        "feedback_note": row.feedback_note,
        "prompt_version": row.prompt_version,
        "asked_at": row.created_at.isoformat() if row.created_at else None,
    }


@dataclass
class QualityReport:
    since: str
    until: str
    overall: dict[str, Any]
    by_prompt_version: dict[str, dict[str, Any]]
    breaches: list[dict[str, Any]]
    candidates: int

    @property
    def ok(self) -> bool:
        return not self.breaches


async def build(
    session: AsyncSession, since: datetime, until: datetime | None = None
) -> tuple[QualityReport, list[dict[str, Any]]]:
    until = until or datetime.now(UTC)
    low = get_settings().quality_low_evidence_score
    rows = (
        await session.execute(
            select(AskLog)
            .where(AskLog.created_at >= since, AskLog.created_at < until)
            .order_by(AskLog.id)
        )
    ).scalars()
    overall = Slice()
    versions: dict[str, Slice] = {}
    cands = []
    for row in rows:
        overall.add(row, low)
        versions.setdefault(row.prompt_version or "unknown", Slice()).add(row, low)
        c = candidate(row)
        if c:
            cands.append(c)
    summary = overall.summary()
    report = QualityReport(
        since=since.isoformat(timespec="minutes"),
        until=until.isoformat(timespec="minutes"),
        overall=summary,
        by_prompt_version={v: sl.summary() for v, sl in sorted(versions.items())},
        breaches=gates(summary),
        candidates=len(cands),
    )
    return report, cands


def _pct(v: Any) -> str:
    return "-" if v is None else f"{v * 100:.1f}%"


def markdown(r: QualityReport) -> str:
    o = r.overall
    lat = o["latency_ms"]
    lines = [
        f"## Answer quality {r.since} to {r.until}",
        "",
        f"**{o['answers']} answer{'' if o['answers'] == 1 else 's'}.** "
        + ("All limits met." if r.ok else "Limits breached:"),
    ]
    for b in r.breaches:
        lines.append(f"- {b['metric']}: {b['value']} (limit {b['limit']})")
    lines += [
        "",
        "| | value |",
        "|---|---|",
        f"| refused | {_pct(o['refusal_rate'])} |",
        f"| answered without a citation | {_pct(o['uncited_rate'])} |",
        f"| cited a passage it was not given | {_pct(o['invalid_citation_rate'])} |",
        f"| weak evidence | {_pct(o['weak_evidence_rate'])} |",
        f"| cut off (truncated) | {_pct(o['truncation_rate'])} |",
        f"| not helpful ({o['votes']} vote{'' if o['votes'] == 1 else 's'}) "
        f"| {_pct(o['not_helpful_rate'])} |",
    ]
    for st in ("first_token", "generate", "retrieve"):
        if st in lat:
            lines.append(f"| {st} p50 / p95 | {lat[st]['p50']} / {lat[st]['p95']} ms |")
    if len(r.by_prompt_version) > 1:
        lines += [
            "",
            "| prompt | answers | refused | not helpful | invalid citation |",
            "|---|---|---|---|---|",
        ]
        for v, sm in r.by_prompt_version.items():
            lines.append(
                f"| {v} | {sm['answers']} | {_pct(sm['refusal_rate'])} | "
                f"{_pct(sm['not_helpful_rate'])} | {_pct(sm['invalid_citation_rate'])} |"
            )
    lines += ["", f"{r.candidates} golden-set candidates to review."]
    return "\n".join(lines) + "\n"


async def _main(args: argparse.Namespace) -> int:
    from gst_copilot.db.session import get_sessionmaker

    since = datetime.now(UTC) - timedelta(hours=args.hours)
    async with get_sessionmaker()() as session:
        report, cands = await build(session, since)
    args.out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    path = args.out / f"quality-{stamp}.json"
    path.write_text(json.dumps(asdict(report) | {"ok": report.ok}, indent=2))
    print(markdown(report))
    print(f"report: {path}")
    if args.candidates and cands:
        cpath = args.out / f"golden-candidates-{stamp}.jsonl"
        cpath.write_text("".join(json.dumps(c, ensure_ascii=False) + "\n" for c in cands))
        print(f"candidates: {cpath} (contains real questions: keep it private)")
    return 0 if report.ok else 1


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--hours", type=float, default=24)
    p.add_argument("--out", type=Path, default=Path("reports"))
    p.add_argument("--candidates", action="store_true", help="also write golden-set candidates")
    sys.exit(asyncio.run(_main(p.parse_args())))


if __name__ == "__main__":
    main()
