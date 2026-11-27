"""Pre-Registered Multi-Hop Retrieval Decomposition Experiment (Phase 5).

Evaluates whether query decomposition improves multi-hop all-gold@10 recall
without degrading single-hop Hit@5 precision against the pre-registered protocol
in eval/experiments/multihop_method.md (commit 6545ec9).

Methods:
- M0: Reconciled Single-shot baseline from eval/results/v4_P.json (canonical scoring:
      Hit@5 47/52, single-hop 34/38, multi-hop 13/14, all-gold@10 8/14).
- M1: Rule-based statutory query decomposition (dual-concept triggers).
- M1b: Statutory citation & structural clause decomposition.
- ORACLE: Gold-section upper bound (labelled "oracle, not deployable").
- M2: LLM zero-shot query decomposition (requires Ollama daemon; untested if offline).
"""

from __future__ import annotations

import asyncio
import csv
import json
import logging
import re
import sys
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

# Ensure project root in pythonpath
sys.path.insert(0, ".")

from eval.runners.run_retrieval_ablations import chunk_matches_source, normalize_gold_source

from gst_copilot.config import get_settings
from gst_copilot.embeddings import get_embedder
from gst_copilot.rag import service as rag_service
from gst_copilot.rag.multihop import decompose_query as real_decompose_query
from gst_copilot.rag.rerank import CrossEncoderReranker

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("phase5_multihop")


def probe_ollama(url: str = "http://localhost:11434/api/tags", timeout: float = 2.0) -> bool:
    if not url.startswith(("http://", "https://")):
        return False
    try:
        req = urllib.request.Request(url)  # noqa: S310
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
            return resp.status == 200
    except (urllib.error.URLError, TimeoutError, OSError):
        return False


def decompose_query_m1b(question: str) -> list[str]:
    """Method M1b: Decompose query by explicit statutory citations and structural clauses."""
    citations = re.findall(
        r"\b(?:section|sec\.?|rule|circular)\s*([0-9]+[a-zA-Z]?(?:\([0-9a-zA-Z]+\))*)",
        question,
        re.IGNORECASE,
    )
    sub_queries = [question]
    if citations:
        for c in set(citations):
            sub_queries.append(f"{question} section {c}")

    clauses = re.split(
        r"\b(?:and\s+also|as\s+well\s+as|along\s+with|in\s+respect\s+of|what\s+about|;\s*|\?\s*)\b",
        question,
        flags=re.IGNORECASE,
    )
    for cl in clauses:
        cl = cl.strip()
        if len(cl) > 20 and cl.lower() != question.lower():
            sub_queries.append(cl)

    seen: set[str] = set()
    res: list[str] = []
    for sq in sub_queries:
        sq_norm = " ".join(sq.split())
        if sq_norm and sq_norm.lower() not in seen:
            seen.add(sq_norm.lower())
            res.append(sq_norm)
    return res[:4]


def decompose_query_oracle(question: str, gold_sources: list[str]) -> list[str]:
    """Method ORACLE: Generate targeted sub-query per gold section (oracle upper bound)."""
    sub_queries = [question]
    for gs in gold_sources:
        parts = gs.split(":")
        doc = parts[0]
        sec = parts[1] if len(parts) > 1 else ""
        sub_queries.append(f"{doc} Section {sec}: {question}")

    seen: set[str] = set()
    res: list[str] = []
    for sq in sub_queries:
        sq_norm = " ".join(sq.split())
        if sq_norm and sq_norm.lower() not in seen:
            seen.add(sq_norm.lower())
            res.append(sq_norm)
    return res


async def run_experiment() -> None:
    eval_db_url_async = "postgresql+asyncpg://gst:gst@localhost:5434/gst_copilot"
    engine = create_async_engine(eval_db_url_async, echo=False, pool_pre_ping=True)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    settings = get_settings()
    embedder = get_embedder()
    reranker = CrossEncoderReranker(model_name=settings.reranker_model)

    print("=" * 80)
    print("PHASE 5 MULTI-HOP RETRIEVAL DECOMPOSITION EXPERIMENT")
    print("Pre-Registered Protocol: eval/experiments/multihop_method.md")
    print("=" * 80)

    # 1. Load 52 Cohort Questions
    cohort_questions: list[dict[str, Any]] = []
    with open("eval/golden/all_golden.jsonl", encoding="utf-8") as f:
        all_q_map = {json.loads(line)["id"]: json.loads(line) for line in f}

    with open("eval/reports/verification_sheet.csv", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            qid = row["id"]
            if qid in all_q_map:
                cohort_questions.append(all_q_map[qid])
            else:
                cohort_questions.append(
                    {
                        "id": qid,
                        "question": row["question"],
                        "gold_sources": [
                            s.strip() for s in row["gold_sources"].split("|") if s.strip()
                        ],
                        "category": row.get("category", "single_hop"),
                    }
                )

    mh_questions = [
        q
        for q in cohort_questions
        if q.get("category") == "multi_hop" and len(q.get("gold_sources", [])) >= 2
    ]
    sh_questions = [
        q
        for q in cohort_questions
        if not (q.get("category") == "multi_hop" and len(q.get("gold_sources", [])) >= 2)
    ]
    mh_ids = {q["id"] for q in mh_questions}
    print(
        f"Cohort composition: Total={len(cohort_questions)} | Multi-Hop={len(mh_questions)} | Single-Hop={len(sh_questions)}"
    )

    # 2. Reconcile Baseline M0 from eval/results/v4_P.json
    p_path = Path("eval/results/v4_P.json")
    p_data = json.loads(p_path.read_text(encoding="utf-8"))
    p_map = {item["qid"]: item for item in p_data}

    m0_q_results: list[dict[str, Any]] = []
    for q in cohort_questions:
        qid = q["id"]
        item = p_map.get(qid, {})
        raw_chunks = item.get("chunks", [])
        ranked_chunks = [
            SimpleNamespace(
                doc_id=c.get("doc_id") or c.get("ref", "").split("#")[0],
                section=c.get("section"),
                text=c.get("text", ""),
                ref=c.get("ref"),
            )
            for c in raw_chunks
        ]
        norm_golds = [normalize_gold_source(g) for g in q.get("gold_sources", [])]
        is_multihop = qid in mh_ids

        hit_5 = (
            1
            if any(
                any(chunk_matches_source(c, ng, mode="section") for ng in norm_golds)
                for c in ranked_chunks[:5]
            )
            else 0
        )
        hit_10 = (
            1
            if any(
                any(chunk_matches_source(c, ng, mode="section") for ng in norm_golds)
                for c in ranked_chunks[:10]
            )
            else 0
        )
        all_gold_10 = False
        if is_multihop:
            found_all = True
            for ng in norm_golds:
                if not any(chunk_matches_source(c, ng, mode="section") for c in ranked_chunks[:10]):
                    found_all = False
                    break
            all_gold_10 = found_all

        m0_q_results.append(
            {
                "id": qid,
                "category": "multi_hop" if is_multihop else "single_hop",
                "sub_queries": [q["question"]],
                "sub_queries_count": 1,
                "hit_5": hit_5,
                "hit_10": hit_10,
                "all_gold_10": all_gold_10 if is_multihop else None,
                "top_ref": ranked_chunks[0].ref if ranked_chunks else None,
                "top_section": ranked_chunks[0].section if ranked_chunks else None,
            }
        )

    m0_sh_res = [r for r in m0_q_results if r["category"] != "multi_hop"]
    m0_mh_res = [r for r in m0_q_results if r["category"] == "multi_hop"]
    m0_results = {
        "method": "M0: Baseline (No Decomposition, Config P)",
        "source": "Recomputed from eval/results/v4_P.json via canonical ablation scoring",
        "use_decomposition": False,
        "multi_query_fired_count": 0,
        "single_hop": {
            "n": len(m0_sh_res),
            "hit_5": sum(r["hit_5"] for r in m0_sh_res),
            "hit_5_pct": round(sum(r["hit_5"] for r in m0_sh_res) / len(m0_sh_res) * 100, 2),
            "hit_10": sum(r["hit_10"] for r in m0_sh_res),
            "hit_10_pct": round(sum(r["hit_10"] for r in m0_sh_res) / len(m0_sh_res) * 100, 2),
        },
        "multi_hop": {
            "n": len(m0_mh_res),
            "hit_5": sum(r["hit_5"] for r in m0_mh_res),
            "hit_5_pct": round(sum(r["hit_5"] for r in m0_mh_res) / len(m0_mh_res) * 100, 2),
            "hit_10": sum(r["hit_10"] for r in m0_mh_res),
            "hit_10_pct": round(sum(r["hit_10"] for r in m0_mh_res) / len(m0_mh_res) * 100, 2),
            "all_gold_10": sum(1 for r in m0_mh_res if r["all_gold_10"]),
            "all_gold_10_pct": round(
                sum(1 for r in m0_mh_res if r["all_gold_10"]) / len(m0_mh_res) * 100, 2
            ),
        },
        "overall": {
            "n": len(m0_q_results),
            "hit_5": sum(r["hit_5"] for r in m0_q_results),
            "hit_5_pct": round(sum(r["hit_5"] for r in m0_q_results) / len(m0_q_results) * 100, 2),
            "hit_10": sum(r["hit_10"] for r in m0_q_results),
            "hit_10_pct": round(
                sum(r["hit_10"] for r in m0_q_results) / len(m0_q_results) * 100, 2
            ),
        },
        "per_question": {r["id"]: r for r in m0_q_results},
    }

    # 3. Method Evaluation Function for Live Runs
    async def evaluate_live_method(
        method_name: str,
        decomposer_name: str,
    ) -> dict[str, Any]:
        print(f"\n--- Evaluating {method_name} ({decomposer_name}) ---")
        q_results: list[dict[str, Any]] = []

        async with session_factory() as session:
            for q in cohort_questions:
                qid = q["id"]
                question = q["question"]
                gold_sources = q.get("gold_sources", [])
                norm_golds = [normalize_gold_source(g) for g in gold_sources]
                is_multihop = qid in mh_ids

                # Generate sub-queries
                if decomposer_name == "m1":
                    sub_queries = real_decompose_query(question)
                elif decomposer_name == "m1b":
                    sub_queries = decompose_query_m1b(question)
                elif decomposer_name == "oracle":
                    sub_queries = decompose_query_oracle(question, gold_sources)
                else:
                    sub_queries = [question]

                # Set decomposer in runtime service
                rag_service.decompose_query = lambda q_text, sq=sub_queries: sq

                # Run exact Config P pipeline via rag_service._retrieve
                (
                    query,
                    ranked_chunks,
                    context,
                    timings,
                    actual_sub_queries,
                ) = await rag_service._retrieve(
                    question, session, embedder, k=10, reranker=reranker
                )

                hit_5 = (
                    1
                    if any(
                        any(chunk_matches_source(c, ng, mode="section") for ng in norm_golds)
                        for c in ranked_chunks[:5]
                    )
                    else 0
                )
                hit_10 = (
                    1
                    if any(
                        any(chunk_matches_source(c, ng, mode="section") for ng in norm_golds)
                        for c in ranked_chunks[:10]
                    )
                    else 0
                )
                all_gold_10 = False
                if is_multihop:
                    found_all = True
                    for ng in norm_golds:
                        if not any(
                            chunk_matches_source(c, ng, mode="section") for c in ranked_chunks[:10]
                        ):
                            found_all = False
                            break
                    all_gold_10 = found_all

                q_results.append(
                    {
                        "id": qid,
                        "category": "multi_hop" if is_multihop else "single_hop",
                        "sub_queries": actual_sub_queries,
                        "sub_queries_count": len(actual_sub_queries),
                        "hit_5": hit_5,
                        "hit_10": hit_10,
                        "all_gold_10": all_gold_10 if is_multihop else None,
                        "top_ref": f"{ranked_chunks[0].doc_id}#{ranked_chunks[0].chunk_index}"
                        if ranked_chunks
                        else None,
                        "top_section": ranked_chunks[0].section if ranked_chunks else None,
                    }
                )

        sh_res = [r for r in q_results if r["category"] != "multi_hop"]
        mh_res = [r for r in q_results if r["category"] == "multi_hop"]

        mh_all_gold_10 = sum(1 for r in mh_res if r["all_gold_10"])
        sh_hit_5 = sum(r["hit_5"] for r in sh_res)
        sh_hit_10 = sum(r["hit_10"] for r in sh_res)
        mh_hit_5 = sum(r["hit_5"] for r in mh_res)
        mh_hit_10 = sum(r["hit_10"] for r in mh_res)
        overall_hit_5 = sum(r["hit_5"] for r in q_results)
        overall_hit_10 = sum(r["hit_10"] for r in q_results)
        multi_query_count = sum(1 for r in q_results if r["sub_queries_count"] > 1)

        return {
            "method": method_name,
            "decomposer": decomposer_name,
            "use_decomposition": True,
            "multi_query_fired_count": multi_query_count,
            "single_hop": {
                "n": len(sh_res),
                "hit_5": sh_hit_5,
                "hit_5_pct": round(sh_hit_5 / len(sh_res) * 100, 2),
                "hit_10": sh_hit_10,
                "hit_10_pct": round(sh_hit_10 / len(sh_res) * 100, 2),
            },
            "multi_hop": {
                "n": len(mh_res),
                "hit_5": mh_hit_5,
                "hit_5_pct": round(mh_hit_5 / len(mh_res) * 100, 2),
                "hit_10": mh_hit_10,
                "hit_10_pct": round(mh_hit_10 / len(mh_res) * 100, 2),
                "all_gold_10": mh_all_gold_10,
                "all_gold_10_pct": round(mh_all_gold_10 / len(mh_res) * 100, 2),
            },
            "overall": {
                "n": len(q_results),
                "hit_5": overall_hit_5,
                "hit_5_pct": round(overall_hit_5 / len(q_results) * 100, 2),
                "hit_10": overall_hit_10,
                "hit_10_pct": round(overall_hit_10 / len(q_results) * 100, 2),
            },
            "per_question": {r["id"]: r for r in q_results},
        }

    # 4. Run Methods
    m1_results = await evaluate_live_method(
        method_name="M1: Rule-Based Statutory Decomposition",
        decomposer_name="m1",
    )
    m1b_results = await evaluate_live_method(
        method_name="M1b: Statutory Citation & Structural Clause Decomposition",
        decomposer_name="m1b",
    )
    oracle_results = await evaluate_live_method(
        method_name="ORACLE: Gold-Section Oracle Upper Bound",
        decomposer_name="oracle",
    )
    oracle_results["note"] = "oracle, not deployable"

    # 5. Check M2 Status
    ollama_online = probe_ollama()
    m2_results: dict[str, Any] = {
        "method": "M2: LLM Zero-Shot Query Planning (qwen2.5:3b)",
        "status": "online" if ollama_online else "untested (Ollama daemon offline)",
        "description": (
            "Pre-registered protocol requires local Ollama daemon at http://localhost:11434. "
            + (
                "Online."
                if ollama_online
                else "Daemon was offline; M2 left untested per pre-registration rules."
            )
        ),
    }

    await engine.dispose()

    # 6. Evaluate Pre-Registered Decision Rule for M1b vs M0
    m0_mh_ag10 = m0_results["multi_hop"]["all_gold_10"]
    m1b_mh_ag10 = m1b_results["multi_hop"]["all_gold_10"]
    delta_mh_ag10 = m1b_mh_ag10 - m0_mh_ag10

    m0_sh_h5 = m0_results["single_hop"]["hit_5"]
    m1b_sh_h5 = m1b_results["single_hop"]["hit_5"]
    delta_sh_h5 = m1b_sh_h5 - m0_sh_h5

    cond1_passed = delta_mh_ag10 >= 2
    cond2_passed = delta_sh_h5 >= -1

    rule_verdict = (
        "ADOPTED"
        if (cond1_passed and cond2_passed)
        else (
            f"Rule-based decomposition rejected (Condition 1: Delta = {delta_mh_ag10:+d}, required >= +2; "
            f"Condition 2: Delta = {delta_sh_h5:+d}, required >= -1); LLM-based decomposition untested (daemon offline). "
            "Decomposition is NOT enabled by default in production."
        )
    )

    decision_eval = {
        "pre_registered_rule": "Delta(All-Gold@10_mh) >= +2 AND Delta(Hit@5_sh) >= -1",
        "condition_1_multihop_all_gold_gain": {
            "required": ">= +2 questions",
            "m0_baseline": f"{m0_mh_ag10}/{m0_results['multi_hop']['n']}",
            "m1b_result": f"{m1b_mh_ag10}/{m1b_results['multi_hop']['n']}",
            "delta": delta_mh_ag10,
            "status": "PASSED" if cond1_passed else "FAILED",
        },
        "condition_2_singlehop_precision_guardrail": {
            "required": ">= -1 question drop",
            "m0_baseline": f"{m0_sh_h5}/{m0_results['single_hop']['n']}",
            "m1b_result": f"{m1b_sh_h5}/{m1b_results['single_hop']['n']}",
            "delta": delta_sh_h5,
            "status": "PASSED" if cond2_passed else "FAILED",
        },
        "verdict": rule_verdict,
        "action_taken": "Decomposition remains disabled by default (decomposition_mode='none').",
    }

    experiment_report = {
        "timestamp": datetime.now(UTC).isoformat(),
        "pre_registered_protocol": "eval/experiments/multihop_method.md (commit 6545ec9)",
        "m0_baseline": m0_results,
        "m1_rule_based": m1_results,
        "m1b_citation_clause": m1b_results,
        "oracle_upper_bound": oracle_results,
        "m2_llm_zero_shot": m2_results,
        "decision_rule_evaluation": decision_eval,
    }

    out_path = Path("eval/results/multihop_experiment.json")
    out_path.write_text(json.dumps(experiment_report, indent=2), encoding="utf-8")
    print(f"\n[Artifact] Experiment results saved to {out_path}.")

    # 7. Print Executive Summary
    print("\n" + "=" * 80)
    print("PRE-REGISTERED DECISION RULE EVALUATION SUMMARY")
    print("=" * 80)
    print("M0 Baseline (Config P, single query, reconciled from v4_P.json):")
    print(
        f"  Multi-Hop All-Gold@10: {m0_mh_ag10}/{m0_results['multi_hop']['n']} ({m0_results['multi_hop']['all_gold_10_pct']}%)"
    )
    print(
        f"  Single-Hop Hit@5:      {m0_sh_h5}/{m0_results['single_hop']['n']} ({m0_results['single_hop']['hit_5_pct']}%)"
    )
    print(
        f"  Overall Hit@5:         {m0_results['overall']['hit_5']}/{m0_results['overall']['n']} ({m0_results['overall']['hit_5_pct']}%)"
    )

    print("\nM1 Rule-Based Decomposition (Initial Triggers):")
    print(
        f"  Multi-Query Fired On:  {m1_results['multi_query_fired_count']}/{len(cohort_questions)} questions"
    )
    print(
        f"  Multi-Hop All-Gold@10: {m1_results['multi_hop']['all_gold_10']}/{m1_results['multi_hop']['n']} ({m1_results['multi_hop']['all_gold_10_pct']}%)"
    )
    print(
        f"  Single-Hop Hit@5:      {m1_results['single_hop']['hit_5']}/{m1_results['single_hop']['n']} ({m1_results['single_hop']['hit_5_pct']}%)"
    )

    print("\nM1b Statutory Citation & Structural Clause Decomposition:")
    print(
        f"  Multi-Query Fired On:  {m1b_results['multi_query_fired_count']}/{len(cohort_questions)} questions"
    )
    print(
        f"  Multi-Hop All-Gold@10: {m1b_mh_ag10}/{m1b_results['multi_hop']['n']} ({m1b_results['multi_hop']['all_gold_10_pct']}%) [Delta: {delta_mh_ag10:+d}]"
    )
    print(
        f"  Single-Hop Hit@5:      {m1b_sh_h5}/{m1b_results['single_hop']['n']} ({m1b_results['single_hop']['hit_5_pct']}%) [Delta: {delta_sh_h5:+d}]"
    )
    print(
        f"  Overall Hit@5:         {m1b_results['overall']['hit_5']}/{m1b_results['overall']['n']} ({m1b_results['overall']['hit_5_pct']}%)"
    )

    print("\nORACLE Upper Bound (oracle, not deployable):")
    print(
        f"  Multi-Hop All-Gold@10: {oracle_results['multi_hop']['all_gold_10']}/{oracle_results['multi_hop']['n']} ({oracle_results['multi_hop']['all_gold_10_pct']}%)"
    )
    print(
        f"  Single-Hop Hit@5:      {oracle_results['single_hop']['hit_5']}/{oracle_results['single_hop']['n']} ({oracle_results['single_hop']['hit_5_pct']}%)"
    )
    print(
        f"  Overall Hit@5:         {oracle_results['overall']['hit_5']}/{oracle_results['overall']['n']} ({oracle_results['overall']['hit_5_pct']}%)"
    )

    print(f"\nDecision Rule Verdict: {rule_verdict}")
    print(f"Action: {decision_eval['action_taken']}")


def main() -> None:
    asyncio.run(run_experiment())


if __name__ == "__main__":
    main()
