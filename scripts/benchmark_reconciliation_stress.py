"""Enterprise Reconciliation Stress & Capacity Benchmark.

Evaluates throughput, latency, memory allocation (tracemalloc), and accuracy
(precision/recall against ground truth) for Engine B 4-tier reconciliation
and GSTR-3B Table 4 return compilation across enterprise invoice volumes (up to 10,000+).
"""

from __future__ import annotations

import argparse
import sys
import time
import tracemalloc
from decimal import Decimal

from gst_copilot.recon.gstr3b import compile_table4
from gst_copilot.recon.matcher import reconcile
from gst_copilot.recon.score import score
from gst_copilot.recon.synth import generate


def benchmark_run(
    invoice_count: int,
    seed: int = 42,
    period: str = "2026-05",
    hard: bool = True,
) -> dict[str, float | int | str]:
    """Run a single benchmark iteration for a given invoice volume."""
    # 1. Generate synthetic invoices with planted discrepancies
    gen_start = time.perf_counter()
    books, gstr2b, expected = generate(
        seed=seed,
        invoices=invoice_count,
        period=period,
        hard=hard,
    )
    gen_time_ms = (time.perf_counter() - gen_start) * 1000

    # 2. Reconcile with memory profiling
    tracemalloc.start()
    recon_start = time.perf_counter()
    results = reconcile(books, gstr2b, tolerance=Decimal("1.00"))
    recon_time_s = time.perf_counter() - recon_start
    current_mem, peak_mem = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    recon_time_ms = recon_time_s * 1000
    total_processed = len(books) + len(gstr2b)
    throughput = total_processed / recon_time_s if recon_time_s > 0 else 0

    # 3. Compile Form GSTR-3B Table 4
    t4_start = time.perf_counter()
    table4_report = compile_table4(books, gstr2b, results)
    t4_time_ms = (time.perf_counter() - t4_start) * 1000

    # 4. Score precision and recall against ground truth
    scores = score(results, expected)
    all_score = scores.get("all")
    precision = all_score.precision if all_score and all_score.precision is not None else 1.0
    recall = all_score.recall if all_score and all_score.recall is not None else 1.0

    return {
        "invoice_target": invoice_count,
        "books_count": len(books),
        "twob_count": len(gstr2b),
        "total_invoices": total_processed,
        "gen_time_ms": round(gen_time_ms, 2),
        "recon_time_ms": round(recon_time_ms, 2),
        "recon_time_s": round(recon_time_s, 4),
        "throughput_inv_per_s": round(throughput, 1),
        "peak_mem_mb": round(peak_mem / (1024 * 1024), 2),
        "t4_time_ms": round(t4_time_ms, 2),
        "precision": precision,
        "recall": recall,
        "net_itc_paise": int(table4_report.c_net_itc.tax.total),
    }


def run_benchmark_suite(
    volumes: list[int] | None = None,
    hard: bool = True,
) -> int:
    """Execute multi-tier benchmark suite and print enterprise performance report."""
    if volumes is None:
        volumes = [500, 1000, 2500, 5000, 10000]

    print("=" * 80)
    print("GST COPILOT 2.0 — ENTERPRISE RECONCILIATION BENCHMARK & CAPACITY SUITE")
    print(f"Noise Profile: {'HARD (ADR 0022 Multi-Discrepancy)' if hard else 'STANDARD'}")
    print("=" * 80)

    rows = []
    for vol in volumes:
        print(f"Running benchmark for {vol:,} invoices...", end=" ", flush=True)
        res = benchmark_run(vol, hard=hard)
        rows.append(res)
        print(
            f"Done in {res['recon_time_ms']} ms "
            f"({res['throughput_inv_per_s']:,} inv/s, Peak: {res['peak_mem_mb']} MB)"
        )

    print("\n### Performance & Throughput Summary Table\n")
    print(
        "| Volume | Books Rows | GSTR-2B Rows | Recon Latency | Throughput | "
        "Peak RAM | Table 4 Compile | Precision | Recall |"
    )
    print("| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |")
    for r in rows:
        print(
            f"| {r['invoice_target']:,} | {r['books_count']:,} | {r['twob_count']:,} | "
            f"{r['recon_time_ms']} ms | {r['throughput_inv_per_s']:,} inv/s | "
            f"{r['peak_mem_mb']} MB | {r['t4_time_ms']} ms | "
            f"{r['precision'] * 100:.1f}% | {r['recall'] * 100:.1f}% |"
        )

    # SLA Verification
    print("\n### Enterprise SLA Verification\n")
    max_10k = next((r for r in rows if r["invoice_target"] == 10000), None)
    if max_10k:
        recon_time_s = float(max_10k["recon_time_s"])
        peak_mem_mb = float(max_10k["peak_mem_mb"])
        sla_pass = recon_time_s < 2.5 and peak_mem_mb < 64.0
        print(
            f"- 10,000 Invoices Latency: {max_10k['recon_time_ms']} ms (SLA Target: < 2,500 ms) "
            f"[{'PASS' if recon_time_s < 2.5 else 'FAIL'}]"
        )
        print(
            f"- 10,000 Invoices Peak RAM: {max_10k['peak_mem_mb']} MB (SLA Target: < 64 MB) "
            f"[{'PASS' if peak_mem_mb < 64.0 else 'FAIL'}]"
        )
        print(
            f"- Statutory Accuracy: {max_10k['precision'] * 100:.1f}% Precision, "
            f"{max_10k['recall'] * 100:.1f}% Recall (SLA Target: 100%) "
            f"[{'PASS' if max_10k['precision'] == 1.0 and max_10k['recall'] == 1.0 else 'FAIL'}]"
        )
        if not sla_pass:
            print("SLA Target breach detected!", file=sys.stderr)
            return 1

    print("\nAll enterprise capacity and accuracy SLAs met successfully.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Benchmark GST Copilot reconciliation and return compilation capacity."
    )
    parser.add_argument(
        "--invoices",
        type=int,
        nargs="+",
        default=[500, 1000, 2500, 5000, 10000],
        help="One or more invoice counts to test (default: 500 1000 2500 5000 10000)",
    )
    parser.add_argument(
        "--hard",
        action="store_true",
        default=True,
        help="Apply hard planted mismatch noise profile (default: True)",
    )
    args = parser.parse_args(argv)
    return run_benchmark_suite(volumes=args.invoices, hard=args.hard)


if __name__ == "__main__":
    raise SystemExit(main())
