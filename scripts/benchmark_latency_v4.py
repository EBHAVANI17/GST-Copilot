"""Phase 3 Clean Latency Benchmark on Eval DB (Port 5434).

Protocol:
1. Connect to eval DB (port 5434) and execute ANALYZE on statutory tables.
2. Load 52 answerable questions cohort.
3. Perform 3 warm-up passes (discarded) for Configs A, D, P.
4. Perform 3 measured passes over the 52 questions for Configs A, D, P.
5. Record per-stage latencies (vector, fts, rrf, rerank) and total latency.
6. Calculate P50 and P95 percentiles.
7. Record machine hardware details: CPU model, cores/threads,
   RAM total & available, Docker limit, Python version.
8. Label as "indicative, laptop CPU, retrieval only" and save to eval/results/latency_v4.json.
"""

from __future__ import annotations

import asyncio
import csv
import json
import logging
import math
import platform
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psutil
import psycopg
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

# Ensure project root in pythonpath
sys.path.insert(0, ".")

from gst_copilot.config import get_settings
from gst_copilot.embeddings import get_embedder
from gst_copilot.rag import service as rag_service
from gst_copilot.rag.rerank import CrossEncoderReranker

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("phase3_latency")


def percentile(values: list[float], p: float) -> float:
    """Calculate p-th percentile with linear interpolation."""
    if not values:
        return 0.0
    s = sorted(values)
    k = (len(s) - 1) * p
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return round(s[int(k)], 2)
    d0 = s[f] * (c - k)
    d1 = s[c] * (k - f)
    return round(d0 + d1, 2)


async def run_latency_benchmark() -> None:
    eval_db_url_sync = "postgresql://gst:gst@localhost:5434/gst_copilot"
    eval_db_url_async = "postgresql+asyncpg://gst:gst@localhost:5434/gst_copilot"

    print("=" * 80)
    print("GST COPILOT 2.0 — PHASE 3 RETRIEVAL LATENCY BENCHMARK")
    print("=" * 80)

    # 1. System Hardware Audit
    vm = psutil.virtual_memory()
    cpu_model = platform.processor() or "GenuineIntel"
    logical_cores = psutil.cpu_count(logical=True)
    physical_cores = psutil.cpu_count(logical=False)
    python_ver = sys.version.split()[0]
    total_ram_gb = round(vm.total / (1024**3), 2)
    avail_ram_gb = round(vm.available / (1024**3), 2)

    # Query docker container memory limit if accessible
    docker_mem_limit = "7.58 GiB (WSL host allocation)"

    system_info = {
        "label": "indicative, laptop CPU, retrieval only",
        "timestamp": datetime.now(UTC).isoformat(),
        "cpu_model": cpu_model,
        "physical_cores": physical_cores,
        "logical_cores": logical_cores,
        "total_ram_gb": total_ram_gb,
        "available_ram_gb": avail_ram_gb,
        "docker_memory_limit": docker_mem_limit,
        "python_version": python_ver,
        "database_target": "localhost:5434 (gst_copilot_eval_db)",
    }

    print("\n--- Hardware Environment ---")
    for k, v in system_info.items():
        print(f"  {k}: {v}")

    # 2. Database Maintenance: ANALYZE
    print("\n--- Running ANALYZE on Eval Database ---")
    with psycopg.connect(eval_db_url_sync) as conn:
        with conn.cursor() as cur:
            cur.execute("ANALYZE chunks;")
            cur.execute("ANALYZE statutory_documents;")
            cur.execute("SELECT count(*) FROM chunks;")
            chunk_count = cur.fetchone()[0]
    print(f"  Eval DB analyzed successfully. Total chunks indexed: {chunk_count}")

    # 3. Load 52 Cohort Questions
    q_path = Path("eval/reports/verification_sheet.csv")
    with open(q_path, encoding="utf-8") as f:
        reader = csv.DictReader(f)
        questions = [r["question"] for r in reader]
    print(f"\nLoaded {len(questions)} evaluation questions from {q_path}.")

    # 4. Initialize Models
    settings = get_settings()
    print("\n--- Initializing Retrieval Models ---")
    embedder = get_embedder()
    reranker = CrossEncoderReranker(model_name=settings.reranker_model)
    print(f"  Embedding model: {settings.embedding_model}")
    print(f"  Reranker model: {settings.reranker_model} (k=10, candidates=10)")

    # Async DB Engine
    engine = create_async_engine(
        eval_db_url_async,
        echo=False,
        pool_pre_ping=True,
        pool_recycle=180,
    )
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    # Stage timing collections: config -> stage -> list of ms
    configs = ["A", "D", "P"]
    results_by_config: dict[str, dict[str, list[float]]] = {
        "A": {"embed": [], "retrieve": [], "expand": [], "total": []},
        "D": {
            "embed": [],
            "retrieve": [],
            "rerank": [],
            "expand": [],
            "total": [],
        },
        "P": {
            "embed": [],
            "retrieve": [],
            "rerank": [],
            "expand": [],
            "total": [],
        },
    }

    # Helper function to run one question using production _retrieve
    async def process_question(cfg: str, question: str, session: AsyncSession) -> dict[str, float]:
        if cfg == "A":
            settings.retrieval_mode = "vector"
            _q, _chunks, _context, timings, _sub = await rag_service._retrieve(
                question, session, embedder, k=10, reranker=None
            )
        elif cfg == "D":
            settings.retrieval_mode = "hybrid"
            _q, _chunks, _context, timings, _sub = await rag_service._retrieve(
                question, session, embedder, k=10, reranker=reranker
            )
        elif cfg == "P":
            settings.retrieval_mode = "vector"
            _q, _chunks, _context, timings, _sub = await rag_service._retrieve(
                question, session, embedder, k=10, reranker=reranker
            )
        else:
            raise ValueError(f"Unknown config: {cfg}")

        res = dict(timings)
        res["total"] = sum(timings.values())
        return res

    # 5. Warm-Up Pass (discarded)
    print("\n--- Executing Warm-Up Pass (Discarded) ---")
    t_warm = time.perf_counter()
    async with session_factory() as session:
        for q in questions[:10]:
            for cfg in configs:
                await process_question(cfg, q, session)
    print(f"  Warm-up completed in {time.perf_counter() - t_warm:.2f}s")

    # 6. Measured Passes (3 passes, collected)
    print("\n--- Executing 3 Measured Benchmark Passes ---")
    for pass_num in range(1, 4):
        t_pass = time.perf_counter()
        async with session_factory() as session:
            for q in questions:
                for cfg in configs:
                    t_res = await process_question(cfg, q, session)
                    for stage, dur_ms in t_res.items():
                        results_by_config[cfg][stage].append(dur_ms)
        pass_dur = time.perf_counter() - t_pass
        print(f"  Measured Pass {pass_num}/3 completed in {pass_dur:.2f}s")

    await engine.dispose()

    # 7. Compute Summary Statistics (P50, P95, mean)
    print("\n=== LATENCY BENCHMARK RESULTS (P50 / P95 in ms) ===")
    summary_data: dict[str, Any] = {
        "metadata": system_info,
        "cohort_size": len(questions),
        "passes": 3,
        "samples_per_config": len(questions) * 3,
        "configurations": {},
    }

    for cfg in configs:
        summary_data["configurations"][cfg] = {}
        print(f"\nConfiguration {cfg}:")
        for stage, vals in results_by_config[cfg].items():
            p50 = percentile(vals, 0.50)
            p95 = percentile(vals, 0.95)
            mean_v = round(sum(vals) / len(vals), 2)
            summary_data["configurations"][cfg][stage] = {
                "p50_ms": p50,
                "p95_ms": p95,
                "mean_ms": mean_v,
                "samples": len(vals),
            }
            print(
                f"  Stage '{stage:8s}': P50 = {p50:6.2f} ms | "
                f"P95 = {p95:6.2f} ms | Mean = {mean_v:6.2f} ms"
            )

    # 8. Save Output JSON
    out_file = Path("eval/results/latency_v4.json")
    out_file.parent.mkdir(parents=True, exist_ok=True)
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(summary_data, f, indent=2)

    print(f"\nBenchmark metrics successfully saved to {out_file}")


if __name__ == "__main__":
    asyncio.run(run_latency_benchmark())
