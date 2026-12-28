"""Score an eval dataset with Ragas (ADR 0058).

    pip install -e ".[evals]"
    python -m gst_copilot.evals evals/golden.jsonl            # writes reports/eval-*.dataset.jsonl
    python -m gst_copilot.evals.ragas_run reports/eval-<time>.dataset.jsonl

Metrics (each 0 to 1, higher is better):
- faithfulness: share of the answer's claims that the retrieved passages support.
  Low = the model added things the law passages do not say (hallucination).
- answer_relevancy: does the answer address the question? Ragas asks the judge to
  write questions the answer would fit and compares them to the real one by embedding.
- context_precision: are the passages that matter ranked above the ones that do not?
  (judged by the LLM against the reference answer)
- context_recall: do the passages contain what the reference answer needs?

Plus two exact versions that need no LLM, from the golden sections:
- id_context_precision and id_context_recall (evals/metrics.py).

The judge is the OpenAI-compatible server in JUDGE_BASE_URL / JUDGE_MODEL (or the
answering LLM's server). A local model through Ollama costs nothing. The embeddings are
the app's own (fastembed, local). Answers are not regenerated: only scored.
"""

import argparse
import asyncio
import json
import os
import sys
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from gst_copilot.config import get_settings
from gst_copilot.evals.dataset import EvalRecord, load_dataset, summarise
from gst_copilot.evals.metrics import context_id_recall, context_precision

# Ragas reports usage to its vendor unless told not to. Eval questions and answers can
# hold client details, so nothing leaves the machine except the calls to your judge.
os.environ.setdefault("RAGAS_DO_NOT_TRACK", "true")

LLM_METRICS = ("faithfulness", "answer_relevancy", "context_precision", "context_recall")


@dataclass(frozen=True)
class MetricSpec:
    """How to call one Ragas metric, and on which records."""

    name: str
    applies: Callable[[EvalRecord], bool]
    kwargs: Callable[[EvalRecord], dict[str, Any]]


def _has_reference(r: EvalRecord) -> bool:
    return r.answerable and bool(r.reference) and bool(r.retrieved_contexts)


SPECS: dict[str, MetricSpec] = {
    "faithfulness": MetricSpec(
        "faithfulness",
        lambda r: r.scorable and bool(r.retrieved_contexts),
        lambda r: {
            "user_input": r.user_input,
            "response": r.response,
            "retrieved_contexts": r.retrieved_contexts,
        },
    ),
    "answer_relevancy": MetricSpec(
        "answer_relevancy",
        lambda r: r.scorable,
        lambda r: {"user_input": r.user_input, "response": r.response},
    ),
    "context_precision": MetricSpec(
        "context_precision",
        _has_reference,
        lambda r: {
            "user_input": r.user_input,
            "reference": r.reference,
            "retrieved_contexts": r.retrieved_contexts,
        },
    ),
    "context_recall": MetricSpec(
        "context_recall",
        _has_reference,
        lambda r: {
            "user_input": r.user_input,
            "reference": r.reference,
            "retrieved_contexts": r.retrieved_contexts,
        },
    ),
}


class Scorer(Protocol):
    """Anything with `async ascore(**kwargs)` returning a number or an object with .value."""

    async def ascore(self, **kwargs: Any) -> Any: ...


def id_scores(r: EvalRecord) -> dict[str, float | None]:
    ref = set(r.reference_context_ids)
    return {
        "id_context_precision": context_precision(r.retrieved_context_ids, ref),
        "id_context_recall": context_id_recall(r.retrieved_context_ids, ref),
    }


async def score_records(
    records: list[EvalRecord],
    metrics: dict[str, Scorer],
    concurrency: int = 4,
) -> list[dict[str, Any]]:
    """One row per record: {id, type, scores{...}, errors{...}}. A metric that fails
    on one record is recorded as an error for that record; the run goes on."""
    gate = asyncio.Semaphore(concurrency)

    async def one(rec: EvalRecord) -> dict[str, Any]:
        scores: dict[str, float | None] = id_scores(rec)
        errors: dict[str, str] = {}
        for name, metric in metrics.items():
            spec = SPECS[name]
            if not spec.applies(rec):
                continue
            async with gate:
                try:
                    result = await metric.ascore(**spec.kwargs(rec))
                    value = getattr(result, "value", result)
                    scores[name] = None if value is None else round(float(value), 3)
                except Exception as exc:  # noqa: BLE001 (any judge failure is one row's error)
                    scores[name] = None
                    errors[name] = f"{type(exc).__name__}: {exc}"[:300]
        return {"id": rec.id, "type": rec.type, "scores": scores, "errors": errors}

    run: list[Awaitable[dict[str, Any]]] = [one(r) for r in records]
    return list(await asyncio.gather(*run))


def build_report(rows: list[dict[str, Any]], metrics: list[str], judge: str) -> dict[str, Any]:
    by_type: dict[str, list[dict[str, float | None]]] = {}
    for row in rows:
        by_type.setdefault(row["type"], []).append(row["scores"])
    return {
        "tool": "ragas",
        "judge_model": judge,
        "metrics": metrics,
        "questions": len(rows),
        "summary": summarise([r["scores"] for r in rows]),
        "by_type": {t: summarise(s) for t, s in sorted(by_type.items())},
        "errors": sum(len(r["errors"]) for r in rows),
        "rows": rows,
    }


# --- the real Ragas objects (imported only here, so the app never needs ragas) ---


def _ragas_embeddings() -> Any:
    from ragas.embeddings.base import BaseRagasEmbedding

    from gst_copilot.embeddings import get_embedder

    # Typed as Any: mypy sees the same code whether or not ragas is installed.
    base: Any = BaseRagasEmbedding

    class AppEmbeddings(base):  # type: ignore[misc]
        """Ragas calls these; the app's local fastembed model answers."""

        def __init__(self) -> None:
            super().__init__()
            self._e = get_embedder()

        def embed_text(self, text: str, **_: Any) -> list[float]:
            return self._e.embed_query(text)

        async def aembed_text(self, text: str, **_: Any) -> list[float]:
            return await asyncio.to_thread(self._e.embed_query, text)

        def embed_texts(self, texts: list[str], **_: Any) -> list[list[float]]:
            return self._e.embed_documents(texts)

        async def aembed_texts(self, texts: list[str], **_: Any) -> list[list[float]]:
            return await asyncio.to_thread(self._e.embed_documents, texts)

    return AppEmbeddings()


def judge_endpoint() -> tuple[str, str, str]:
    """(base_url, api_key, model) of the judge, as evals/judge.py uses it."""
    s = get_settings()
    base = s.judge_base_url or s.llm_base_url
    if not base or not s.judge_model:
        raise SystemExit(
            "No judge model: set JUDGE_BASE_URL (or LLM_BASE_URL) and JUDGE_MODEL. "
            "Ollama example: LLM_BASE_URL=http://localhost:11434/v1 JUDGE_MODEL=qwen2.5:7b"
        )
    # Local servers ignore the key, but the OpenAI client insists on one.
    return base, s.judge_api_key or s.llm_api_key or "local", s.judge_model


def build_ragas_metrics(names: list[str]) -> dict[str, Scorer]:
    try:
        from openai import AsyncOpenAI
        from ragas.llms import llm_factory
        from ragas.metrics.collections import (
            AnswerRelevancy,
            ContextPrecisionWithReference,
            ContextRecall,
            Faithfulness,
        )
    except ImportError as exc:  # pragma: no cover
        raise SystemExit(f'Ragas is not installed ({exc}). Run: pip install -e ".[evals]"') from exc

    base, key, model = judge_endpoint()
    timeout = get_settings().judge_timeout_seconds
    llm = llm_factory(model, client=AsyncOpenAI(base_url=base, api_key=key, timeout=timeout))
    made: dict[str, Callable[[], Any]] = {
        "faithfulness": lambda: Faithfulness(llm=llm),
        "answer_relevancy": lambda: AnswerRelevancy(llm=llm, embeddings=_ragas_embeddings()),
        "context_precision": lambda: ContextPrecisionWithReference(llm=llm),
        "context_recall": lambda: ContextRecall(llm=llm),
    }
    return {n: made[n]() for n in names}


def print_summary(report: dict[str, Any]) -> None:
    print(f"\nRagas, judged by {report['judge_model']}: {report['questions']} questions")
    for name, value in report["summary"].items():
        print(f"  {name:<22} {'-' if value is None else f'{value:.3f}'}")
    if report["errors"]:
        print(f"  ({report['errors']} metric calls failed; see the report's rows)")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("dataset", type=Path, help="reports/eval-<time>.dataset.jsonl")
    p.add_argument("--metrics", default=",".join(LLM_METRICS), help="comma-separated")
    p.add_argument("--only", help="comma-separated question ids, e.g. q001,q014")
    p.add_argument("--concurrency", type=int, default=2)
    p.add_argument("--min-faithfulness", type=float, help="exit 1 if the mean is below this")
    args = p.parse_args()

    names = [n.strip() for n in args.metrics.split(",") if n.strip()]
    unknown = set(names) - set(SPECS)
    if unknown:
        sys.exit(f"Unknown metrics: {', '.join(sorted(unknown))}. Known: {', '.join(SPECS)}")
    records = load_dataset(args.dataset)
    if args.only:
        wanted = set(args.only.split(","))
        records = [r for r in records if r.id in wanted]
    metrics = build_ragas_metrics(names)
    rows = asyncio.run(score_records(records, metrics, args.concurrency))
    report = build_report(rows, names, judge_endpoint()[2])
    out = args.dataset.with_name(args.dataset.name.replace(".dataset.jsonl", "") + ".ragas.json")
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print_summary(report)
    print(f"Report: {out}")
    faith = report["summary"].get("faithfulness")
    if args.min_faithfulness is not None and (faith is None or faith < args.min_faithfulness):
        sys.exit(f"faithfulness {faith} is below {args.min_faithfulness}")


if __name__ == "__main__":
    main()
