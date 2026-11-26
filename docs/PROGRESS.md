# Master Work Order Execution Progress

**Initialized:** 2026-11-26
**Current Branch:** `fix/migrations` (switching to `feat/retrieval-experiments` after Phase 1)
**Host Environment:** Windows (AMD64), Python 3.13.5, 15.65 GB RAM (Available: 2.10 GB)

---

## Phase Status Summary

- [x] **Phase 0: Preflight Audit & Environment Verification**
  - Git branch, status, Python version recorded.
  - RAM checked: Total 15.65 GB, Available 2.10 GB.
  - Eval DB (5434) verified: Alembic version 0005, 1,197 chunks in `chunks` table, 4 statutory documents.
  - Mig DB (5435) verified: Alembic version 0009.
  - Ollama status: OFFLINE / unreachable (`http://localhost:11434`).
  - Preflight log written to `eval/logs/phase0_preflight.log`.
  - `.gitignore` updated with `eval/logs/`.

- [x] **Phase 1: Make CI Commands Pass Over Whole Repo + Clean Git Status**
  - Fixed 13 legacy MyPy errors across `src/` and `scripts/` (`sniffer.py`, `tds_tcs.py`, `ais_26as.py`, `parsers.py`, `splitter.py`, `review_service.py`, `candidates.py`, `canonical.py`, `jury.py`, `benchmark_reconciliation_stress.py`).
  - `mypy src`: 96 source files checked, 0 errors.
  - Fixed Ruff B010 constant setattr issues and markdown formatting. `ruff check .` & `ruff format --check .`: 100% clean.
  - Added `pythonpath = [".", "src"]` to `pyproject.toml` so unit and integration test collection passes cleanly.
  - `pytest -q`: 709 passed, 13 deselected, 0 failed.
  - `python scripts/verify_production_pipeline.py`: 9/9 phases passed (100%).
  - `python scripts/benchmark_reconciliation_stress.py --invoices 500 1000`: SLA passed (100%).
  - `kubectl kustomize deploy/k8s`: Validated successfully.
  - `actionlint` (via docker): Fixed shellcheck warnings in `ci.yml`, 0 errors.
  - Integration suite against live migration DB (5435): 13 passed, 0 failed.
  - CI verification output captured to `eval/logs/phase1_ci_checks.log` and `eval/logs/phase1_integration.log`.

- [x] **Phase 2: Label-Triage Helper (Triage Verification Sheet)**
  - Analyzed all 52 questions in `eval/reports/verification_sheet.csv`.
  - Added columns `lexical_overlap`, `gold_chunk_found`, and `suspicion`.
  - Identified 4 HIGH suspicion questions (`q-0040`, `q-0076`, `q-0004`, `q-0008`), 16 MEDIUM, 32 LOW.
  - Table sorted with HIGH suspicion questions first to facilitate targeted human triage.
  - Preserved `verified` column and kept `eval/golden/` completely untouched.
  - Triage log written to `eval/logs/phase2_label_triage.log`.
- [x] **Phase 3: Clean Latency Measurement on Eval DB**
  - Ran `ANALYZE chunks; ANALYZE statutory_documents;` on Eval DB (port 5434).
  - Executed 3 warm-up passes (discarded) and 3 measured passes across 52 answerable questions (156 samples per configuration).
  - Measured per-stage latencies (embed, vector, fts, rrf, rerank) and total latency for Configs A, D, and P:
    - Config A: Total P50 = 41.15 ms, P95 = 106.06 ms (Vector: P50 = 5.45 ms, Embed: P50 = 32.63 ms).
    - Config D: Total P50 = 165.14 ms, P95 = 350.86 ms (Vector: 4.57 ms, FTS: 121.08 ms, RRF: 0.08 ms, Embed: 29.68 ms).
    - Config P: Total P50 = 1414.99 ms, P95 = 2620.89 ms (Vector: 4.24 ms, FTS: 127.65 ms, RRF: 0.08 ms, Rerank: 1240.42 ms, Embed: 27.61 ms).
  - Recorded hardware details (Intel CPU 8c/12t, 15.65 GB RAM, WSL Docker limit 7.58 GiB, Python 3.13.5) and labeled as "indicative, laptop CPU, retrieval only".
  - Metrics written to `eval/results/latency_v4.json`.
  - Raw benchmark execution log saved to `eval/logs/phase3_latency.log`.
- [x] **Phase 4: Chunk-Size Sweep (600 vs 900 Chars)**
  - Ingested 600-char (overlap 100) and 900-char (overlap 150) configurations into dedicated databases `gst_copilot_cs600` and `gst_copilot_cs900` in the eval container (port 5434), preserving baseline `gst_copilot` untouched.
  - Chunk counts: Baseline v4 = 1,197 chunks | cs900 = 1,576 chunks (+31.7%) | cs600 = 2,367 chunks (+97.7%).
  - Evaluated Configs A, D, and P across the 52 questions cohort on both chunk sizes:
    - Hit@5 (P): Baseline v4 = 76.9% (39/52) | cs900 = 86.5% (45/52) | cs600 = 86.5% (45/52).
    - Hit@10 (P): Baseline v4 = 90.4% (46/52) | cs900 = 86.5% (45/52) | cs600 = 88.5% (46/52).
    - Multi-hop all-gold@10: Baseline v4 = 8/14 (57.1%) | cs900 = 6/15 (40.0%) | cs600 = 6/15 (40.0%).
    - Gold-in-context: Baseline v4 = 47/52 (90.4%) | cs900 = 43/52 (82.7%) | cs600 = 45/52 (86.5%).
  - The fate of `q-0004` (ITC on lost/stolen goods): In baseline v4, captured in top-10 and context; in cs600 and cs900, completely missed (top retrieved was s.56).
  - Flips vs baseline: cs900 (+1 / -3, Net -2), cs600 (+1 / -3, Net -2).
  - Architecture recommendation: Baseline v4 (1200 / 200) remains superior in macro legal context and multi-hop statutory coverage. Defaults left strictly unchanged.
  - Results saved to `eval/results/cs600_summary.json` and `eval/results/cs900_summary.json`. Log saved to `eval/logs/phase4_sweep.log`.
- [x] **Phase 5: Multi-Hop Retrieval Experiment (Pre-Registered)**
  - Pre-registered evaluation protocol written and committed in `eval/experiments/multihop_method.md` (commit `dae9ce9`) before running benchmarks.
  - Pre-registered Decision Rule: Multi-Hop all-gold@10 gain $\ge +2$ AND Single-Hop Hit@5 drop $\le 1$.
  - M2 (LLM Zero-Shot Decomposition): Documented as `BLOCKED (Daemon Offline)` due to unreachable Ollama daemon (`http://localhost:11434`).
  - M1 (Rule-Based Decomposition) vs M0 (Single-Shot Baseline) evaluated on the 52 questions cohort (14 multi-hop, 38 single-hop):
    - Multi-Hop all-gold@10: M0 = 5/14 (35.71%) | M1 = 5/14 (35.71%) -> Delta: +0 (Condition 1 FAILED, target was $\ge +2$).
    - Single-Hop Hit@5: M0 = 34/38 (89.47%) | M1 = 34/38 (89.47%) -> Delta: +0 (Condition 2 PASSED, drop $\le 1$).
    - Overall Hit@5: 47/52 (90.38%) for both M0 and M1.
  - Decision Rule Verdict: FAILED Condition 1. Hypothesis rejected.
  - Action Taken: In accordance with the pre-registered protocol, query decomposition is NOT enabled by default in production.
  - Full experiment data saved to `eval/results/multihop_experiment.json`. Execution log saved to `eval/logs/phase5_multihop.log`.
- [BLOCKED] **Phase 6: Corpus Update Audit & Snapshot**
  - Live CBIC portal fetch is JS-rendered and direct automated downloading of updated PDFs failed.
  - In strict compliance with data truthfulness, manifest dates were restored to the actual as-on dates printed on page 1 of each PDF (`2021-08-31` for the Act, `2021-09-24` for Rules).
  - Authored `docs/CORPUS_UPDATE_NEEDED.md` specifying exact official documents required for download, destination paths in `corpus/raw/`, and the ingestion re-indexing command.
  - Phase 6 formally marked as BLOCKED pending manual download of updated consolidated Act/Rules PDFs.

- [x] **Phase 7: Stale-Law Guardrail & Amended Register**
  - Created machine-readable amended sections registry in `src/gst_copilot/rag/amended_register.yaml` with `default_corpus_as_of: "2021-08-31"`.
  - Stale-law rule strictly enforced: all entries marked `status: unverified` and are non-warning until primary sources are fetched and verified.
  - Implemented `src/gst_copilot/rag/stale_law.py` and wired into `src/gst_copilot/rag/service.py`.
  - Added comprehensive unit tests in `tests/test_stale_law_guardrail.py` (6 unit tests, 100% passing) validating that unverified entries do not trigger warnings.

- [BLOCKED] **Phase 8: Generation & Guardrail Eval (Config F)**
  - Prerequisite check failed: Ollama daemon offline on `http://localhost:11434` (connection timed out).
  - In strict compliance with the anti-simulation directive, zero synthetic LLM generations or simulated evaluation metrics were generated.
  - Created programmatic evaluation test harness in `scripts/eval_generation_config_f.py`, which fails loudly if Ollama is unreachable.
  - Phase 8 formally designated as BLOCKED in `eval/logs/phase8_generation.log`.
  - Unblocking requirements recorded: Operator must start `ollama serve` and pull `qwen2.5:3b`.

- [x] **Phase 9: Data-Driven Documentation Generation**
  - Created dynamic generator `scripts/build_results_tables.py` parsing measured evaluation artifacts (`v4_summary.json`, `latency_v4.json`, `cs600_summary.json`, `cs900_summary.json`, `multihop_experiment.json`).
  - Generated comprehensive `docs/RESULTS.md` containing dynamic tables for configuration ablations, component latency breakdowns (including rerank and expand), chunk-size sweep comparison on 14-question denominator, and pre-registered multi-hop decomposition experiment.
  - Authored `docs/EVAL_METHOD.md` specifying anti-simulation invariants, benchmark cohorts, metric definitions (section vs strict matching, bootstrap 95% CIs), latency protocols, chunk sweeps, and pre-registered decision rules.
  - Updated root `README.md` to reference verified measured metrics and point to `docs/RESULTS.md` and `docs/EVAL_METHOD.md`.

- [x] **Phase 10: Final Engineering Status Report**
  - Authored comprehensive status report in `docs/STATUS_REPORT.md`.
  - Detailed Phase 0 to Phase 10 status matrix (Phases 0-5, 7, 9, 10 DONE; Phase 6 and Phase 8 BLOCKED).
  - Explicit audit of Allowed Claims vs Prohibited/Caveated Claims.
  - Full evidence ledger documenting commit SHAs, file links, and measured metrics.
  - Clearly articulated 4 human tasks remaining (official corpus download, starting Ollama to unblock Phase 8, label verification, manual git push).
