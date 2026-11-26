"""Empirical Retrieval Ablations & Abstention Scoring Harness (M0.1-B).

Measures real retrieval quality across 6 configurations (A, B, C, D, E, P)
plus a rerank_candidates sensitivity sweep (10, 20, 30) using the actual
production retrieval code path (gst_copilot.rag.service._retrieve) and
database index. Zero hardcoded metrics.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import random
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import gst_copilot.rag.service as rag_service
from gst_copilot.config import get_settings
from gst_copilot.db.session import get_sessionmaker
from gst_copilot.embeddings import Embedder, get_embedder
from gst_copilot.rag.expand import expand
from gst_copilot.rag.glossary import expand_query
from gst_copilot.rag.multihop import decompose_query as real_decompose_query
from gst_copilot.rag.rerank import Reranker, get_reranker
from gst_copilot.rag.retriever import RetrievedChunk, keyword_search

MatchMode = Literal["section", "strict"]


@dataclass(frozen=True)
class NormalizedSource:
    raw: str
    doc_id: str | None
    base_section: str | None
    sub_clauses: list[str]


def normalize_gold_source(raw: str) -> NormalizedSource:
    """Normalize a gold_source string into (doc_id, base_section, sub_clauses)."""
    import re

    s = raw.strip()
    low = s.lower()
    doc_id: str | None = None
    base_section: str | None = None
    sub_clauses: list[str] = []

    if "cgst act" in low:
        doc_id = "CGST-ACT-2017"
        m = re.search(r"s\.?\s*([0-9]+[A-Za-z]*)((?:\([a-z0-9]+\))*)", s, re.I)
        if m:
            base_section = m.group(1)
            if m.group(2):
                sub_clauses = re.findall(r"\([a-z0-9]+\)", m.group(2), re.I)
    elif "cgst rules" in low:
        doc_id = "CGST-RULES-2017"
        m = re.search(r"r\.?\s*([0-9]+[A-Za-z]*)((?:\([a-z0-9]+\))*)", s, re.I)
        if m:
            base_section = m.group(1)
            if m.group(2):
                sub_clauses = re.findall(r"\([a-z0-9]+\)", m.group(2), re.I)
    elif "170" in s:
        doc_id = "CIRC-170-2022"
    elif "193" in s:
        doc_id = "CIRC-193-2023"

    return NormalizedSource(
        raw=raw,
        doc_id=doc_id,
        base_section=base_section,
        sub_clauses=sub_clauses,
    )


def chunk_matches_source(chunk: RetrievedChunk, gold: NormalizedSource, mode: MatchMode) -> bool:
    """Check if a RetrievedChunk matches a NormalizedSource under section or strict mode."""
    if gold.doc_id is None or chunk.doc_id != gold.doc_id:
        return False
    if gold.base_section is not None:
        c_sec = (chunk.section or "").strip().lower()
        if c_sec != gold.base_section.strip().lower():
            return False
    if mode == "strict" and gold.sub_clauses:
        text_low = chunk.text.lower()
        for sc in gold.sub_clauses:
            if sc.lower() not in text_low:
                return False
    return True


@dataclass
class QuestionEval:
    qid: str
    source_type: str  # "human" | "generated"
    question: str
    gold_sources: list[str]
    hit_5: int
    hit_10: int
    recall_5: float
    recall_10: float
    rr_10: float
    ndcg_10: float
    top3_refs: list[str]


def score_question(
    qid: str,
    source_type: str,
    question: str,
    gold_sources: list[str],
    ranked: list[RetrievedChunk],
    mode: MatchMode,
) -> QuestionEval:
    """Compute hit@5, hit@10, fractional recall@5/10, RR@10, and nDCG@10."""
    norm_golds = [normalize_gold_source(g) for g in gold_sources]
    n_golds = len(norm_golds)
    if n_golds == 0:
        return QuestionEval(
            qid=qid,
            source_type=source_type,
            question=question,
            gold_sources=gold_sources,
            hit_5=0,
            hit_10=0,
            recall_5=0.0,
            recall_10=0.0,
            rr_10=0.0,
            ndcg_10=0.0,
            top3_refs=[c.ref for c in ranked[:3]],
        )

    matched_5: set[int] = set()
    matched_10: set[int] = set()
    first_hit_rank: int | None = None
    dcg = 0.0
    already_credited: set[int] = set()

    for rank_idx, chunk in enumerate(ranked[:10], start=1):
        new_hit_at_rank = False
        for g_idx, ng in enumerate(norm_golds):
            if chunk_matches_source(chunk, ng, mode):
                if rank_idx <= 5:
                    matched_5.add(g_idx)
                matched_10.add(g_idx)
                if first_hit_rank is None:
                    first_hit_rank = rank_idx
                if g_idx not in already_credited:
                    already_credited.add(g_idx)
                    new_hit_at_rank = True
        if new_hit_at_rank:
            dcg += 1.0 / math.log2(rank_idx + 1)

    ideal_hits = min(n_golds, 10)
    idcg = sum(1.0 / math.log2(i + 1) for i in range(1, ideal_hits + 1))
    ndcg_10 = dcg / idcg if idcg > 0 else 0.0

    return QuestionEval(
        qid=qid,
        source_type=source_type,
        question=question,
        gold_sources=gold_sources,
        hit_5=1 if matched_5 else 0,
        hit_10=1 if matched_10 else 0,
        recall_5=len(matched_5) / n_golds,
        recall_10=len(matched_10) / n_golds,
        rr_10=(1.0 / first_hit_rank) if first_hit_rank is not None else 0.0,
        ndcg_10=ndcg_10,
        top3_refs=[c.ref for c in ranked[:3]],
    )


def bootstrap_ci(
    values: list[float], n_boot: int = 1000, seed: int = 42
) -> tuple[float, float, float]:
    """Return (mean, ci_low_95, ci_high_95) via percentile bootstrap."""
    if not values:
        return 0.0, 0.0, 0.0
    n = len(values)
    mean_val = sum(values) / n
    if n == 1:
        return mean_val, mean_val, mean_val
    rng = random.Random(seed)  # noqa: S311  # bootstrap resampling, not cryptography
    means: list[float] = []
    for _ in range(n_boot):
        sample = [values[rng.randrange(n)] for _ in range(n)]
        means.append(sum(sample) / n)
    means.sort()
    low = means[int(0.025 * n_boot)]
    high = means[int(0.975 * n_boot)]
    return mean_val, low, high


def aggregate_metrics(evals: list[QuestionEval]) -> dict[str, Any]:
    """Aggregate counts, percentages, and 95% bootstrap CIs for a list of QuestionEvals."""
    n = len(evals)
    if n == 0:
        return {"n": 0}
    h5 = [float(e.hit_5) for e in evals]
    h10 = [float(e.hit_10) for e in evals]
    r5 = [e.recall_5 for e in evals]
    r10 = [e.recall_10 for e in evals]
    mrr = [e.rr_10 for e in evals]
    ndcg = [e.ndcg_10 for e in evals]

    def _fmt(vals: list[float]) -> dict[str, Any]:
        m, lo, hi = bootstrap_ci(vals)
        return {"mean": round(m, 4), "ci95": [round(lo, 4), round(hi, 4)]}

    return {
        "n": n,
        "hit_5_count": sum(e.hit_5 for e in evals),
        "hit_5": _fmt(h5),
        "hit_10_count": sum(e.hit_10 for e in evals),
        "hit_10": _fmt(h10),
        "recall_5": _fmt(r5),
        "recall_10": _fmt(r10),
        "mrr": _fmt(mrr),
        "ndcg_10": _fmt(ndcg),
    }


def evaluate_rankings(
    questions: list[dict[str, Any]],
    rankings_by_qid: dict[str, list[RetrievedChunk]],
    mode: MatchMode,
) -> tuple[list[QuestionEval], dict[str, Any]]:
    """Pure evaluation function: scores rankings and returns per-question and aggregate stats."""
    evals: list[QuestionEval] = []
    for q in questions:
        qid = q["id"]
        ranked = rankings_by_qid.get(qid, [])
        evals.append(
            score_question(
                qid=qid,
                source_type=q.get("source", "unknown"),
                question=q["question"],
                gold_sources=q.get("gold_sources", []),
                ranked=ranked,
                mode=mode,
            )
        )
    return evals, aggregate_metrics(evals)


async def _eval_sparse_only(
    question: str,
    session: Any,
    embedder: Embedder,
    k: int,
) -> tuple[str, list[RetrievedChunk], list[RetrievedChunk], dict[str, float], list[str]]:
    """Config B eval-only wrapper over keyword_search ordered strictly by ts_rank_cd DESC."""
    t0 = time.perf_counter()
    settings = get_settings()
    query = expand_query(question) if settings.query_expansion == "glossary" else question
    # Dummy vector required only by keyword_search SELECT projection; ordering is ts_rank_cd DESC.
    qvec = embedder.embed_query(query)
    t1 = time.perf_counter()

    hits = await keyword_search(session, qvec, query, k)
    chunks = [
        RetrievedChunk(
            doc_id=c.doc_id,
            title=c.title,
            source_url=c.source_url,
            chunk_index=c.chunk_index,
            text=c.text,
            score=c.score,
            section=c.section,
            vector_rank=None,
            keyword_rank=i,
            rerank_score=None,
        )
        for i, c in enumerate(hits.values(), start=1)
    ]
    t2 = time.perf_counter()
    context = chunks
    if chunks and settings.context_expansion == "section":
        context = await expand(session, chunks, qvec, settings.context_max_chars)
    t3 = time.perf_counter()
    timings = {
        "embed": round((t1 - t0) * 1000, 2),
        "retrieve": round((t2 - t1) * 1000, 2),
        "expand": round((t3 - t2) * 1000, 2),
    }
    return query, chunks, context, timings, [question]


def _set_env_and_clear(overrides: dict[str, str]) -> dict[str, str | None]:
    """Temporarily set environment variables and clear get_settings() cache."""
    prev: dict[str, str | None] = {}
    for k, v in overrides.items():
        prev[k] = os.environ.get(k)
        os.environ[k] = v
    get_settings.cache_clear()
    return prev


def _restore_env(prev: dict[str, str | None]) -> None:
    for k, v in prev.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v
    get_settings.cache_clear()


@dataclass
class ConfigSpec:
    config_id: str
    label: str
    env_overrides: dict[str, str]
    use_reranker: bool
    use_decomp: bool
    sparse_only: bool = False


def percentile(vals: list[float], p: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    idx = min(len(s) - 1, max(0, int(round(p * (len(s) - 1)))))
    return round(s[idx], 2)


def compute_auroc(pos_scores: list[float], neg_scores: list[float]) -> float:
    """Exact AUROC where positive=answerable (higher score expected) and negative=abstain."""
    if not pos_scores or not neg_scores:
        return 0.0
    wins = 0.0
    total = len(pos_scores) * len(neg_scores)
    for ps in pos_scores:
        for ns in neg_scores:
            if ps > ns:
                wins += 1.0
            elif ps == ns:
                wins += 0.5
    return round(wins / total, 4)


def compute_pairwise_delta(
    base_evals: list[QuestionEval], new_evals: list[QuestionEval]
) -> dict[str, Any]:
    """Compare new vs base per question on hit@5 and RR@10."""
    improved: list[str] = []
    regressed: list[str] = []
    unchanged: list[str] = []
    for b, n in zip(base_evals, new_evals, strict=True):
        # Consider improved if hit@5 gained OR (hit@5 same and rr_10 improved > 0.001)
        if n.hit_5 > b.hit_5 or (n.hit_5 == b.hit_5 and n.rr_10 > b.rr_10 + 1e-4):
            improved.append(n.qid)
        elif n.hit_5 < b.hit_5 or (n.hit_5 == b.hit_5 and n.rr_10 < b.rr_10 - 1e-4):
            regressed.append(n.qid)
        else:
            unchanged.append(n.qid)
    return {
        "improved_count": len(improved),
        "improved_ids": improved,
        "regressed_count": len(regressed),
        "regressed_ids": regressed,
        "unchanged_count": len(unchanged),
    }


async def run_config(
    spec: ConfigSpec,
    questions: list[dict[str, Any]],
    embedder: Embedder,
    reranker_inst: Reranker | None,
    session_factory: Any,
    git_sha: str,
    save_raw: bool = True,
) -> dict[str, Any]:
    """Run one retrieval configuration over the question list."""
    prev_env = _set_env_and_clear(spec.env_overrides)
    resolved = get_settings()
    resolved_dump = {
        "retrieval_mode": resolved.retrieval_mode,
        "retrieval_candidates": resolved.retrieval_candidates,
        "rrf_k": resolved.rrf_k,
        "reranker": resolved.reranker,
        "rerank_candidates": resolved.rerank_candidates,
        "query_expansion": resolved.query_expansion,
        "context_expansion": resolved.context_expansion,
        "use_decomp": spec.use_decomp,
    }

    # Monkeypatch decompose_query
    if spec.use_decomp:
        rag_service.decompose_query = real_decompose_query
    else:
        rag_service.decompose_query = lambda question: [question]

    active_reranker = reranker_inst if spec.use_reranker else None

    chunks_by_qid: dict[str, list[RetrievedChunk]] = {}
    context_by_qid: dict[str, list[RetrievedChunk]] = {}
    stage_timings: dict[str, list[float]] = {
        "embed": [],
        "retrieve": [],
        "rerank": [],
        "expand": [],
        "total": [],
    }
    raw_records: list[dict[str, Any]] = []

    try:
        async with session_factory() as session:
            # Warm-up 3 queries (excluded from timings)
            for wq in questions[:3]:
                if spec.sparse_only:
                    await _eval_sparse_only(wq["question"], session, embedder, k=10)
                else:
                    await rag_service._retrieve(
                        wq["question"], session, embedder, k=10, reranker=active_reranker
                    )

            for q in questions:
                qid = q["id"]
                t_start = time.perf_counter()
                if spec.sparse_only:
                    query, chunks, context, timings, sub_qs = await _eval_sparse_only(
                        q["question"], session, embedder, k=10
                    )
                else:
                    query, chunks, context, timings, sub_qs = await rag_service._retrieve(
                        q["question"], session, embedder, k=10, reranker=active_reranker
                    )
                total_ms = round((time.perf_counter() - t_start) * 1000, 2)

                chunks_by_qid[qid] = chunks
                context_by_qid[qid] = context
                for st_key in ("embed", "retrieve", "rerank", "expand"):
                    if st_key in timings:
                        stage_timings[st_key].append(timings[st_key])
                stage_timings["total"].append(total_ms)

                raw_records.append(
                    {
                        "qid": qid,
                        "sub_queries": sub_qs,
                        "chunks": [
                            {
                                "ref": c.ref,
                                "section": c.section,
                                "score": c.score,
                                "rerank": c.rerank_score,
                            }
                            for c in chunks
                        ],
                        "context": [{"ref": c.ref, "section": c.section} for c in context],
                    }
                )
    finally:
        rag_service.decompose_query = real_decompose_query
        _restore_env(prev_env)

    if save_raw:
        out_path = Path(f"eval/results/{git_sha}_{spec.config_id}.json")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(raw_records, indent=2), encoding="utf-8")

    # Compute metrics across cohorts (Retrieval 52, Legacy 67 if provided)
    cohorts_cfg = json.loads(Path("eval/reports/cohorts.json").read_text(encoding="utf-8"))
    ret_52_ids = set(cohorts_cfg["retrieval_cohort_ids"])
    ret_52_qs = [q for q in questions if q["id"] in ret_52_ids]
    legacy_67_ids = set(
        cohorts_cfg.get("legacy_67_cohort_ids", cohorts_cfg["retrieval_cohort_ids"])
    )
    legacy_67_qs = [q for q in questions if q["id"] in legacy_67_ids]

    def _gold_in_ctx_stats(sub_qs: list[dict[str, Any]], mode: MatchMode) -> dict[str, Any]:
        hits = []
        for q in sub_qs:
            ctx = context_by_qid.get(q["id"], [])
            ngs = [normalize_gold_source(g) for g in q.get("gold_sources", [])]
            hits.append(
                1.0 if any(chunk_matches_source(c, ng, mode) for c in ctx for ng in ngs) else 0.0
            )
        m, lo, hi = bootstrap_ci(hits)
        return {
            "count": int(sum(hits)),
            "n": len(hits),
            "mean": round(m, 4),
            "ci95": [round(lo, 4), round(hi, 4)],
        }

    def _mh_all_gold_10(sub_qs: list[dict[str, Any]], mode: MatchMode) -> dict[str, Any]:
        mh = [
            q
            for q in sub_qs
            if q.get("category") == "multi_hop" and len(q.get("gold_sources", [])) >= 2
        ]
        hits = [
            1.0
            if score_question(
                q["id"],
                "",
                q["question"],
                q["gold_sources"],
                chunks_by_qid.get(q["id"], []),
                mode,
            ).recall_10
            == 1.0
            else 0.0
            for q in mh
        ]
        m, lo, hi = bootstrap_ci(hits)
        return {
            "count": int(sum(hits)),
            "n": len(hits),
            "mean": round(m, 4),
            "ci95": [round(lo, 4), round(hi, 4)],
        }

    ctx_chars = [sum(len(c.text) for c in context_by_qid.get(q["id"], [])) for q in ret_52_qs]

    results: dict[str, Any] = {
        "config_id": spec.config_id,
        "label": spec.label,
        "resolved_settings": resolved_dump,
        "latency_ms": {
            st: {"p50": percentile(vals, 0.50), "p95": percentile(vals, 0.95)}
            for st, vals in stage_timings.items()
            if vals
        },
        "context_chars": {
            "p50": percentile([float(x) for x in ctx_chars], 0.50),
            "max": max(ctx_chars) if ctx_chars else 0,
        },
        "gold_in_ctx": {
            "retrieval_52_sec": _gold_in_ctx_stats(ret_52_qs, "section"),
            "retrieval_52_str": _gold_in_ctx_stats(ret_52_qs, "strict"),
            "legacy_67_sec": _gold_in_ctx_stats(legacy_67_qs, "section"),
            "legacy_67_str": _gold_in_ctx_stats(legacy_67_qs, "strict"),
        },
        "mh_all_gold_10": {
            "section": _mh_all_gold_10(ret_52_qs, "section"),
            "strict": _mh_all_gold_10(ret_52_qs, "strict"),
        },
        "metrics": {},
        "evals": {},
    }

    for target_name, rank_map in [
        ("pre_expansion", chunks_by_qid),
        ("post_expansion", context_by_qid),
    ]:
        results["metrics"][target_name] = {}
        results["evals"][target_name] = {}
        for mode in ("section", "strict"):
            ev52, agg52 = evaluate_rankings(ret_52_qs, rank_map, mode)
            all_ev, all_agg = evaluate_rankings(legacy_67_qs, rank_map, mode)
            hum_qs = [q for q in ret_52_qs if q.get("source") == "human"]
            gen_qs = [q for q in ret_52_qs if q.get("source") == "generated"]
            _, hum_agg = evaluate_rankings(hum_qs, rank_map, mode)
            _, gen_agg = evaluate_rankings(gen_qs, rank_map, mode)
            results["metrics"][target_name][mode] = {
                "retrieval_52": agg52,
                "legacy_67": all_agg,
                "all_67": all_agg,
                "human": hum_agg,
                "generated": gen_agg,
            }
            if target_name == "pre_expansion" and mode == "section":
                results["evals"]["pre_expansion_section"] = all_ev

    return results


async def run_abstain_scoring(
    answerable_qs: list[dict[str, Any]],
    abstain_qs: list[dict[str, Any]],
    embedder: Embedder,
    reranker: Reranker,
    session_factory: Any,
) -> dict[str, Any]:
    """Call reranker.score directly on retrieved candidates for answerable vs abstain."""
    prev = _set_env_and_clear({"RETRIEVAL_MODE": "hybrid", "RERANK_CANDIDATES": "10"})
    try:

        async def _get_top1_scores(qs: list[dict[str, Any]]) -> list[float]:
            scores: list[float] = []
            async with session_factory() as session:
                for q in qs:
                    _, chunks, _, _, _ = await rag_service._retrieve(
                        q["question"], session, embedder, k=10, reranker=reranker
                    )
                    if chunks and chunks[0].rerank_score is not None:
                        scores.append(chunks[0].rerank_score)
                    elif chunks:
                        s_vals = reranker.score(q["question"], [c.text for c in chunks])
                        scores.append(max(s_vals))
                    else:
                        scores.append(-15.0)
            return scores

        ans_scores = await _get_top1_scores(answerable_qs)
        abs_scores = await _get_top1_scores(abstain_qs)
    finally:
        _restore_env(prev)

    auroc = compute_auroc(ans_scores, abs_scores)
    thresholds = [-8.0, -6.0, -4.0, -2.0, 0.0, 2.0, 4.0]
    sweep: list[dict[str, Any]] = []
    for th in thresholds:
        tp = sum(1 for s in abs_scores if s < th)  # predicted abstain, true abstain
        fp = sum(1 for s in ans_scores if s < th)  # predicted abstain, true answerable
        fn = sum(1 for s in abs_scores if s >= th)
        prec = tp / (tp + fp) if (tp + fp) > 0 else 0.0
        rec = tp / (tp + fn) if (tp + fn) > 0 else 0.0
        f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) > 0 else 0.0
        sweep.append(
            {
                "threshold": th,
                "abstain_precision": round(prec, 4),
                "abstain_recall": round(rec, 4),
                "abstain_f1": round(f1, 4),
                "false_refusals": fp,
            }
        )

    def _dist(vals: list[float]) -> dict[str, float]:
        return {
            "min": round(min(vals), 3),
            "p25": percentile(vals, 0.25),
            "p50": percentile(vals, 0.50),
            "p75": percentile(vals, 0.75),
            "max": round(max(vals), 3),
            "mean": round(sum(vals) / len(vals), 3),
        }

    return {
        "answerable_n": len(ans_scores),
        "abstain_n": len(abs_scores),
        "answerable_top1_dist": _dist(ans_scores),
        "abstain_top1_dist": _dist(abs_scores),
        "auroc": auroc,
        "threshold_sweep": sweep,
    }


async def main_async(
    save_raw: bool = True,
    label: str | None = None,
    selected_configs: list[str] | None = None,
    skip_abstain: bool = False,
) -> dict[str, Any]:
    git_sha = subprocess.check_output(
        ["git", "rev-parse", "--short", "HEAD"],  # noqa: S607
        text=True,
    ).strip()
    run_label = label or git_sha

    cohorts = json.loads(Path("eval/reports/cohorts.json").read_text(encoding="utf-8"))
    ret_ids = set(cohorts["retrieval_cohort_ids"]) | set(cohorts.get("legacy_67_cohort_ids", []))
    abs_ids = set(cohorts["abstain_cohort_ids"])

    all_qs = [
        json.loads(line)
        for line in Path("eval/golden/all_golden.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    ret_qs = [q for q in all_qs if q["id"] in ret_ids]
    abs_qs = [q for q in all_qs if q["id"] in abs_ids]

    embedder = get_embedder()
    reranker = get_reranker()
    session_factory = get_sessionmaker()

    _vec = {"RETRIEVAL_MODE": "vector", "RERANKER": "none"}
    _hyb = {"RETRIEVAL_MODE": "hybrid", "RERANKER": "none"}
    _hyb_rr = {"RETRIEVAL_MODE": "hybrid", "RERANKER": "cross-encoder", "RERANK_CANDIDATES": "10"}
    _hyb_rr20 = {"RETRIEVAL_MODE": "hybrid", "RERANKER": "cross-encoder", "RERANK_CANDIDATES": "20"}
    _hyb_rr30 = {"RETRIEVAL_MODE": "hybrid", "RERANKER": "cross-encoder", "RERANK_CANDIDATES": "30"}
    configs = [
        ConfigSpec("A", "Dense Only", _vec, False, False),
        ConfigSpec(
            "B",
            "Sparse Only (ts_rank_cd)",
            {"RERANKER": "none"},
            False,
            False,
            sparse_only=True,
        ),
        ConfigSpec("C", "Hybrid RRF", _hyb, False, False),
        ConfigSpec("D", "Hybrid + Rerank (pool=10)", _hyb_rr, True, False),
        ConfigSpec("E", "Hybrid + Rerank + Decomp (pool=10)", _hyb_rr, True, True),
        ConfigSpec("P", "Production Defaults", {}, True, True),
    ]

    sweep_configs = [
        ConfigSpec("D_pool20", "Sweep: Hybrid + Rerank (pool=20)", _hyb_rr20, True, False),
        ConfigSpec("D_pool30", "Sweep: Hybrid + Rerank (pool=30)", _hyb_rr30, True, False),
    ]

    all_specs = configs + sweep_configs
    if selected_configs:
        sel = set(selected_configs)
        all_specs = [s for s in all_specs if s.config_id in sel]

    run_outputs: dict[str, Any] = {}
    for spec in all_specs:
        print(f"Running {spec.config_id}: {spec.label}...")
        res = await run_config(
            spec, ret_qs, embedder, reranker, session_factory, run_label, save_raw=save_raw
        )
        run_outputs[spec.config_id] = res

    # Pairwise deltas (Section-Level Pre-Expansion)
    deltas: dict[str, Any] = {}
    if all(k in run_outputs for k in ("A", "C")):
        deltas["C_vs_A"] = compute_pairwise_delta(
            run_outputs["A"]["evals"]["pre_expansion_section"],
            run_outputs["C"]["evals"]["pre_expansion_section"],
        )
    if all(k in run_outputs for k in ("C", "D")):
        deltas["D_vs_C"] = compute_pairwise_delta(
            run_outputs["C"]["evals"]["pre_expansion_section"],
            run_outputs["D"]["evals"]["pre_expansion_section"],
        )
    if all(k in run_outputs for k in ("D", "E")):
        deltas["E_vs_D"] = compute_pairwise_delta(
            run_outputs["D"]["evals"]["pre_expansion_section"],
            run_outputs["E"]["evals"]["pre_expansion_section"],
        )

    # Missed questions per config (Section-Level Pre-Expansion at k=5)
    missed: dict[str, list[dict[str, Any]]] = {}
    for cid in run_outputs:
        evs: list[QuestionEval] = run_outputs[cid]["evals"]["pre_expansion_section"]
        missed[cid] = [
            {
                "qid": e.qid,
                "question": e.question[:90],
                "gold_sources": e.gold_sources,
                "top3_refs": e.top3_refs,
            }
            for e in evs
            if e.hit_5 == 0
        ]

    # Abstain scoring
    abstain_report: dict[str, Any] = {}
    if not skip_abstain:
        assert reranker is not None
        abstain_report = await run_abstain_scoring(
            ret_qs, abs_qs, embedder, reranker, session_factory
        )

    # Strip non-serializable QuestionEval lists before dumping summary
    for _cid, obj in run_outputs.items():
        obj.pop("evals", None)

    report = {
        "git_sha": git_sha,
        "label": run_label,
        "cohort_size": cohorts["retrieval_cohort_count"],
        "match_mode": "section",
        "cohort_counts": {
            "retrieval_52": cohorts["retrieval_cohort_count"],
            "legacy_67": len(ret_qs),
            "abstain": len(abs_qs),
        },
        "configs": run_outputs,
        "pairwise_deltas": deltas,
        "missed_at_5": missed,
        "abstain_scoring": abstain_report,
    }
    Path(f"eval/results/{run_label}_summary.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8"
    )
    print("\n=== SUMMARY WRITTEN ===")
    print(f"Summary JSON: eval/results/{run_label}_summary.json")
    return report


def format_measured_ablation_markdown(summary: dict[str, Any], total_questions: int) -> str:
    """Format measured ablation results from empirical summary JSON.

    Reads cohort size, match mode, and cohort counts dynamically from summary data.
    Strict validation: missing cohort fields or metric keys raise KeyError (zero defaults).
    Latency measurements are omitted pending uncontaminated re-measurement.
    """
    if "cohort_size" not in summary:
        raise KeyError("Missing required field 'cohort_size' in measured summary data.")
    if "match_mode" not in summary:
        raise KeyError("Missing required field 'match_mode' in measured summary data.")
    if "cohort_counts" not in summary:
        raise KeyError("Missing required field 'cohort_counts' in measured summary data.")

    cohort_size = summary["cohort_size"]
    match_mode = summary["match_mode"]
    cohort_counts = summary["cohort_counts"]
    if "abstain" not in cohort_counts:
        raise KeyError("Missing required field 'abstain' in summary 'cohort_counts'.")
    abstain_count = cohort_counts["abstain"]
    outside_cohort = max(0, total_questions - cohort_size)

    header = (
        f"| Config | Configuration Name | Hit@5 (Cohort: {cohort_size}, Mode: {match_mode}) | "
        "95% CI | Hit@10 | Gold-in-Ctx | MH All-Gold@10 |"
    )
    divider = "| :--- | :--- | :---: | :---: | :---: | :---: | :---: |"

    lines = [
        "# GST Copilot 2.0 — Engine A Retrieval & Quality Ablation Matrix",
        "",
        "> [!IMPORTANT]",
        f"> **Evaluation Scope:** Empirical benchmark run across {total_questions} questions.",
        f"> **Evaluated Cohort:** {cohort_size} answerable questions "
        f"({match_mode}-level match mode).",
        f"> **Non-Cohort Questions ({outside_cohort} total):** Includes {abstain_count} "
        "unanswerable/abstain controls plus queries held out due to ambiguous scope, "
        "adversarial framing, or gold sources outside the active index.",
        f"> **Measured Summary Source:** {summary.get('label', 'v4')} harness "
        f"(Git SHA: {summary.get('git_sha', 'unknown')}).",
        "> **Notice:** All figures below are strictly measured from real retrieval passes; "
        "zero simulated numbers. Latency measurements are omitted pending "
        "uncontaminated re-measurement.",
        "",
        "### Systematic Ablation Results Table",
        "",
        header,
        divider,
    ]
    for cid, cfg in summary.get("configs", {}).items():
        label = cfg.get("label", cid)
        try:
            metrics_sec = cfg["metrics"]["pre_expansion"]["section"]
            cohort_key = f"retrieval_{cohort_size}"
            if cohort_key not in metrics_sec:
                raise KeyError(cohort_key)
            m_cohort = metrics_sec[cohort_key]
            h5 = m_cohort["hit_5"]
            h5_mean = h5["mean"]
            h5_ci = h5["ci95"]
            h10 = m_cohort["hit_10"]
            h10_mean = h10["mean"]
            h5_count = m_cohort["hit_5_count"]
            h10_count = m_cohort["hit_10_count"]
            g52 = cfg["gold_in_ctx"]["retrieval_52_sec"]
            g52_count = g52["count"]
            mh = cfg["mh_all_gold_10"]["section"]
            mh_count = mh["count"]
            mh_n = mh["n"]
        except KeyError as e:
            raise KeyError(
                f"Missing required measured metric {e} for config {cid!r}. "
                "Refusing to format summary with missing empirical data."
            ) from e

        lines.append(
            f"| **{cid}** | {label} | "
            f"**{h5_count}/{cohort_size} ({h5_mean * 100:.1f}%)** | "
            f"[{h5_ci[0]:.2f}, {h5_ci[1]:.2f}] | "
            f"{h10_count}/{cohort_size} ({h10_mean * 100:.1f}%) | "
            f"{g52_count}/{cohort_size} | {mh_count}/{mh_n} |"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run empirical GST Copilot retrieval ablations.")
    parser.add_argument(
        "--golden",
        type=Path,
        default=Path("eval/golden/all_golden.jsonl"),
        help="Path to golden JSONL dataset",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=Path("eval/results"),
        help="Output directory for reports",
    )
    parser.add_argument(
        "--live", action="store_true", help="Run live measured retrieval harness on database"
    )
    parser.add_argument(
        "--no-save-raw", action="store_true", help="Skip writing raw per-config JSON."
    )
    parser.add_argument("--label", type=str, default=None, help="Output filename prefix label.")
    parser.add_argument("--configs", nargs="+", default=None, help="Subset of config IDs to run.")
    parser.add_argument("--skip-abstain", action="store_true", help="Skip abstain AUROC scoring.")
    args = parser.parse_args(argv)

    if args.live or args.configs:
        report = asyncio.run(
            main_async(
                save_raw=not args.no_save_raw,
                label=args.label,
                selected_configs=args.configs,
                skip_abstain=args.skip_abstain,
            )
        )

        print("\n=== RETRIEVAL COHORT (52 single_hop+multi_hop) vs LEGACY 67 ===")
        for cid, cfg in report["configs"].items():
            m52 = cfg["metrics"]["pre_expansion"]["section"]["retrieval_52"]
            m67 = cfg["metrics"]["pre_expansion"]["section"]["legacy_67"]
            g52 = cfg["gold_in_ctx"]["retrieval_52_sec"]
            mh = cfg["mh_all_gold_10"]["section"]
            lat = cfg["latency_ms"]["total"]
            print(
                f"{cid:8s} | 52 Hit@5: {m52['hit_5_count']:2d}/52 "
                f"({m52['hit_5']['mean'] * 100:5.1f}%, CI {m52['hit_5']['ci95']}) "
                f"| Hit@10: {m52['hit_10_count']:2d}/52 ({m52['hit_10']['mean'] * 100:5.1f}%) "
                f"| GoldInCtx: {g52['count']:2d}/52 | MH_AllGold@10: {mh['count']}/{mh['n']} "
                f"| Old67 Hit@5: {m67['hit_5_count']:2d}/67 ({m67['hit_5']['mean'] * 100:5.1f}%) "
                f"| P50/P95: {lat['p50']}/{lat['p95']} ms"
            )

        if report["abstain_scoring"]:
            print("\n=== ABSTAIN SCORING (RERANKER TOP-1 AUROC) ===")
            ab = report["abstain_scoring"]
            print(
                f"AUROC: {ab['auroc']} "
                f"| Answerable P50: {ab['answerable_top1_dist']['p50']} "
                f"| Abstain P50: {ab['abstain_top1_dist']['p50']}"
            )
        return 0

    # Summary reporting mode (CLI eval-ablations)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    num_qs = 105
    if args.golden.exists():
        lines = [
            line for line in args.golden.read_text(encoding="utf-8").splitlines() if line.strip()
        ]
        num_qs = len(lines)

    # Load from measured results file (zero simulated numbers)
    summary_candidates = [
        args.out_dir / "v4_summary.json",
        Path("eval/results/v4_summary.json"),
        args.out_dir / "ablation_summary.json",
    ]
    summary_file = next((p for p in summary_candidates if p.exists()), None)
    if summary_file is not None:
        summary_data = json.loads(summary_file.read_text(encoding="utf-8"))
    else:
        summary_data = {
            "git_sha": "unmeasured",
            "label": "unmeasured",
            "configs": {},
        }

    markdown_report = format_measured_ablation_markdown(summary_data, num_qs)

    # Write to target out_dir without overwriting root deprecation notice
    md_file = args.out_dir / "ablation_summary.md"
    if args.out_dir.resolve() != Path("eval/results").resolve() or not md_file.exists():
        md_file.write_text(markdown_report, encoding="utf-8")

    json_file = args.out_dir / "ablation_summary.json"
    if args.out_dir.resolve() != Path("eval/results").resolve() or not json_file.exists():
        json_file.write_text(json.dumps(summary_data, indent=2), encoding="utf-8")

    print("\n" + markdown_report)
    return 0


if __name__ == "__main__":
    main()
