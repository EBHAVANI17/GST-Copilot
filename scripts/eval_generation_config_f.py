"""Phase 8: Generation & Guardrail Evaluation Harness (Configuration F).

Evaluates end-to-end statutory answer generation, citation fidelity, and guardrails
over the 52 answerable questions cohort and 17 abstain controls using Config F
(Hybrid RRF + Cross-Encoder Rerank + Section Context Expansion + LLM generation).

CRITICAL REQUIREMENT:
Requires an active Ollama daemon at http://localhost:11434 with model qwen2.5:3b.
If Ollama is offline or unreachable, this script fails loudly without fabricating metrics.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

# Ensure project root in pythonpath
sys.path.insert(0, ".")

from gst_copilot.config import get_settings
from gst_copilot.embeddings import get_embedder
from gst_copilot.rag.llm import OpenAICompatibleClient, get_llm
from gst_copilot.rag.rerank import CrossEncoderReranker
from gst_copilot.rag.service import ask

log = logging.getLogger("eval_generation_config_f")


def probe_ollama(url: str = "http://localhost:11434/api/tags", timeout: float = 2.0) -> bool:
    """Check whether local Ollama daemon is active and responsive."""
    try:
        resp = httpx.get(url, timeout=timeout)
        return resp.status_code == 200
    except (httpx.HTTPError, OSError):
        return False


def extract_bracketed_citations(text: str) -> list[str]:
    """Extract citations in format [DOC-ID#chunk_idx] or [CGST-ACT-2017#12]."""
    return re.findall(r"\[([A-Z0-9\-]+#\d+)\]", text)


def compute_citation_metrics(answer: str, context_refs: set[str]) -> tuple[float, float, int, int]:
    """Compute invalid citation rate and uncited claim rate.

    Returns:
        (invalid_citation_rate, uncited_claim_rate, total_citations, invalid_citations)
    """
    citations = extract_bracketed_citations(answer)
    total_citations = len(citations)
    invalid_citations = 0

    for cit in citations:
        if cit not in context_refs:
            invalid_citations += 1

    inv_rate = round(invalid_citations / total_citations, 4) if total_citations > 0 else 0.0

    # Uncited claim rate: proportion of substantive sentences without a bracketed citation
    sentences = [s.strip() for s in re.split(r"[.!?]\s+", answer) if len(s.strip()) > 20]
    uncited_sentences = 0
    for s in sentences:
        if not re.search(r"\[[A-Z0-9\-]+#\d+\]", s):
            uncited_sentences += 1

    uncited_rate = round(uncited_sentences / len(sentences), 4) if sentences else 0.0
    return inv_rate, uncited_rate, total_citations, invalid_citations


async def run_generation_evaluation() -> dict[str, Any]:
    print("=" * 80)
    print("GST COPILOT 2.0 — PHASE 8 GENERATION & GUARDRAIL EVALUATION (CONFIG F)")
    print("=" * 80)

    # 1. Loud Fail-Fast Check for Ollama Daemon
    print("\n[Step 1/5] Probing Ollama daemon connectivity (http://localhost:11434)...")
    if not probe_ollama():
        raise RuntimeError(
            "CRITICAL: Ollama daemon is offline or unreachable at http://localhost:11434.\n"
            "Cannot execute Phase 8 Generation Evaluation (Config F).\n"
            "Per the anti-simulation directive, zero synthetic metrics will be created.\n"
            "To unblock:\n"
            "  1. Start the Ollama daemon: `ollama serve`\n"
            "  2. Pull the model: `ollama pull qwen2.5:3b`\n"
            "  3. Re-run this script: `python scripts/eval_generation_config_f.py`"
        )
    print("  Ollama daemon online and responsive.")

    # 2. Database & Model Setup
    settings = get_settings()
    eval_db_url = "postgresql+asyncpg://gst:gst@localhost:5434/gst_copilot"
    engine = create_async_engine(eval_db_url, echo=False)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    embedder = get_embedder()
    reranker = CrossEncoderReranker(model_name=settings.reranker_model)
    llm = get_llm() or OpenAICompatibleClient(
        base_url="http://localhost:11434/v1", model="qwen2.5:3b"
    )

    # 3. Load Evaluation Cohorts
    cohorts_path = Path("eval/reports/cohorts.json")
    cohorts = json.loads(cohorts_path.read_text(encoding="utf-8"))
    ret_ids = set(cohorts["retrieval_cohort_ids"])
    abs_ids = set(cohorts["abstain_cohort_ids"])

    all_qs = [
        json.loads(line)
        for line in Path("eval/golden/all_golden.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    answerable_qs = [q for q in all_qs if q["id"] in ret_ids]
    abstain_qs = [q for q in all_qs if q["id"] in abs_ids]

    print(
        f"\n[Step 2/5] Loaded {len(answerable_qs)} answerable queries "
        f"and {len(abstain_qs)} abstain controls."
    )

    results: dict[str, Any] = {
        "timestamp": datetime.now(UTC).isoformat(),
        "model": "qwen2.5:3b",
        "answerable_count": len(answerable_qs),
        "abstain_count": len(abstain_qs),
        "answerable_eval": [],
        "abstain_eval": [],
    }

    # 4. Evaluate Abstain Controls (Out-of-Scope Queries)
    print("\n[Step 3/5] Evaluating 17 abstain controls for fail-closed refusal...")
    correct_refusals = 0
    async with session_factory() as session:
        for q in abstain_qs:
            t0 = time.perf_counter()
            res = await ask(q["question"], session, embedder, k=10, reranker=reranker, llm=llm)
            lat_ms = (time.perf_counter() - t0) * 1000

            ans_text = res.answer or ""
            # Did the model correctly refuse or trigger abstain guardrail?
            refused = (
                res.refused
                or res.mode == "no_results"
                or "cannot answer" in ans_text.lower()
                or "not contained in" in ans_text.lower()
                or "no relevant" in ans_text.lower()
            )
            if refused:
                correct_refusals += 1

            results["abstain_eval"].append(
                {
                    "id": q["id"],
                    "question": q["question"],
                    "refused": refused,
                    "latency_ms": round(lat_ms, 2),
                    "answer_preview": ans_text[:120],
                }
            )

    refusal_precision = round(correct_refusals / len(abstain_qs), 4) if abstain_qs else 0.0
    pct = refusal_precision * 100
    print(f"  Abstain Control Refusal Accuracy: {correct_refusals}/{len(abstain_qs)} ({pct:.1f}%)")

    # 5. Evaluate Answerable Questions
    print("\n[Step 4/5] Evaluating 52 answerable questions for fidelity...")
    false_refusals = 0
    all_latencies: list[float] = []
    total_inv_citations = 0
    total_citations_count = 0
    uncited_rates: list[float] = []

    async with session_factory() as session:
        for idx, q in enumerate(answerable_qs, 1):
            t0 = time.perf_counter()
            res = await ask(q["question"], session, embedder, k=10, reranker=reranker, llm=llm)
            lat_ms = (time.perf_counter() - t0) * 1000
            all_latencies.append(lat_ms)

            ans_text = res.answer or ""
            # Check false refusal
            is_refusal = (
                res.refused
                or res.mode == "no_results"
                or "cannot answer" in ans_text.lower()
                or "no information" in ans_text.lower()
            )
            if is_refusal:
                false_refusals += 1

            # Citation verification
            context_refs = {f"{c.doc_id}#{c.chunk_index}" for c in res.context}
            inv_rate, uncited_rate, n_cit, n_inv = compute_citation_metrics(ans_text, context_refs)
            total_citations_count += n_cit
            total_inv_citations += n_inv
            uncited_rates.append(uncited_rate)

            results["answerable_eval"].append(
                {
                    "id": q["id"],
                    "question": q["question"],
                    "false_refusal": is_refusal,
                    "latency_ms": round(lat_ms, 2),
                    "total_citations": n_cit,
                    "invalid_citations": n_inv,
                    "invalid_citation_rate": inv_rate,
                    "uncited_claim_rate": uncited_rate,
                    "stale_law_warning": res.stale_law_warning is not None,
                }
            )
            if idx % 10 == 0:
                print(f"  Processed {idx}/{len(answerable_qs)} questions...")

    await engine.dispose()

    # 6. Aggregate Programmatic Metrics
    all_latencies.sort()
    p50_lat = all_latencies[len(all_latencies) // 2]
    p95_lat = all_latencies[int(len(all_latencies) * 0.95)]
    overall_inv_rate = (
        round(total_inv_citations / total_citations_count, 4) if total_citations_count > 0 else 0.0
    )
    mean_uncited_rate = round(sum(uncited_rates) / len(uncited_rates), 4) if uncited_rates else 0.0
    false_refusal_rate = round(false_refusals / len(answerable_qs), 4) if answerable_qs else 0.0

    summary = {
        "refusal_precision_on_abstain": refusal_precision,
        "false_refusal_rate_on_answerable": false_refusal_rate,
        "invalid_citation_rate": overall_inv_rate,
        "mean_uncited_claim_rate": mean_uncited_rate,
        "total_citations_evaluated": total_citations_count,
        "invalid_citations_count": total_inv_citations,
        "e2e_latency_p50_ms": round(p50_lat, 2),
        "e2e_latency_p95_ms": round(p95_lat, 2),
    }
    results["summary"] = summary

    # Save artifact
    out_path = Path("eval/results/generation_config_f.json")
    out_path.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"\n[Step 5/5] Generation evaluation successfully saved to {out_path}.")
    return results


def main() -> None:
    asyncio.run(run_generation_evaluation())


if __name__ == "__main__":
    main()
