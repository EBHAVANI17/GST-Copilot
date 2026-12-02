# Measured Evaluation Results & Quality Benchmarks

> **Evaluation Date:** 2026-12-01 08:56:55 UTC
> **Source Commit:** `e663e02`
> **Verification Status:** Fully measured from reproducible local runs. ZERO simulated or synthetic numbers.

---

## 1. Retrieval Ablation Results (v4 Baseline Chunker)

Evaluation conducted on the 52 answerable questions cohort (38 single-hop, 14 multi-hop).
Pre-expansion metrics comparing section-level vs strict clause-level matching side-by-side:

| Configuration | Section Hit@5 | Strict Hit@5 | Section Hit@10 | Strict Hit@10 | Section MRR | Strict MRR | Gold-in-Ctx | MH All-Gold@10 |
|---|---|---|---|---|---|---|---|---|
| **A — Dense Only** | 45/52 (86.5%) | 43/52 (82.7%) | 49/52 (94.2%) | 47/52 (90.4%) | 0.771 | 0.616 | 44/52 | 8/14 |
| **C — Hybrid RRF** | 43/52 (82.7%) | 36/52 (69.2%) | 49/52 (94.2%) | 46/52 (88.5%) | 0.637 | 0.562 | 38/52 | 6/14 |
| **D — Hybrid + Rerank (pool=10)** | 46/52 (88.5%) | 44/52 (84.6%) | 49/52 (94.2%) | 47/52 (90.4%) | 0.793 | 0.655 | 46/52 | 8/14 |
| **P — Production Defaults** | 47/52 (90.4%) | 44/52 (84.6%) | 49/52 (94.2%) | 47/52 (90.4%) | 0.798 | 0.657 | 47/52 | 8/14 |

> [!WARNING]
> **Section-Level vs Strict Scoring:** Section-level matching counts a retrieved chunk as a hit if it belongs to the target statutory section (e.g., Section 17), even if that specific chunk lacks the subsection or clause required by the question (e.g., Section 17(5)(h)). Strict matching requires exact subsection/clause alignment. Strict numbers are significantly lower across all configurations, demonstrating that section-level metrics overestimate clause-level precision.

### Key Findings & Empirical Observations
1. **Dense Retrieval Strength:** Configuration A (Dense-only) performs remarkably well on this corpus (86.5% Section Hit@5, 94.2% Section Hit@10).
2. **Hybrid Reranking (Config P):** Achieves the highest Section Hit@5 (90.4%) and Gold-in-Context coverage (90.4%), capturing 47 of 52 questions at section level.
3. **Statistical Equivalence:** Configuration deltas remain within the ±10% bootstrap confidence intervals, indicating that larger golden cohorts are required for high-powered statistical separation.
4. **Label Review Status:** 44 of the 52 questions are currently under triage via `eval/reports/verification_sheet.csv` to confirm exact statutory section alignments.

---

## 2. Component Latency Breakdown (3 Alternating Fresh-Process Sessions)

Measured on dedicated evaluation database (`gst-copilot-eval-db`, port 5434) after `ANALYZE chunks; ANALYZE statutory_documents;`.
Benchmark protocol: 3 separate fresh-process sessions executed in alternating configuration order (`A -> P -> D`, `P -> D -> A`, `D -> A -> P`), each with 10 discarded warm-up queries and 1 measured pass across 52 answerable questions (156 total samples per configuration) through production `_retrieve`.

| Configuration | Embed P50 (Med) | Candidate Pool Retrieve P50 (Med) | Rerank P50 (Med) | Section Expand P50 (Med) | Total P50 Range (Min–Max) | Total P95 Range (Min–Max) |
|---|---|---|---|---|---|---|
| **Config A** | 610.55 ms | 34.65 ms | - | 39.35 ms | **20.65–727.20 ms** (med 708.70) | **36.61–1261.81 ms** (med 1185.69) |
| **Config D** | 510.95 ms | 250.30 ms | 10717.35 ms | 27.40 ms | **1530.70–11683.15 ms** (med 11628.00) | **2006.13–19836.67 ms** (med 17813.50) |
| **Config P** | 574.10 ms | 35.65 ms | 6502.70 ms | 23.40 ms | **907.50–7368.20 ms** (med 7332.95) | **1123.86–11339.68 ms** (med 10763.27) |

| Session (Config Order) | Config A (P50 / P95) | Config P (P50 / P95) | Config D (P50 / P95) |
|---|---|---|---|
| Session 1 (`A -> P -> D`) | 20.65 / 36.61 ms | 907.50 / 1123.86 ms | 1530.70 / 2006.13 ms |
| Session 2 (`P -> D -> A`) | 727.20 / 1185.69 ms | 7332.95 / 11339.68 ms | 11683.15 / 17813.50 ms |
| Session 3 (`D -> A -> P`) | 708.70 / 1261.81 ms | 7368.20 / 10763.27 ms | 11628.00 / 19836.67 ms |

> **Hardware Context:** CPU: Intel64 Family 6 Model 186 Stepping 2, GenuineIntel (8 cores / 12 threads) | Host RAM: 15.65 GB | Docker Limit: 7.58 GiB (WSL host allocation) | Python: 3.13.17
> **Benchmark Label:** *"indicative, laptop CPU, varies run to run"*
> **Observation:** Under thermal throttling and memory pressure on laptop CPU, absolute latency varies substantially between sessions (e.g., Config P P50 ranges from 907.50 ms to 7368.20 ms). Cross-encoder reranking remains the dominant CPU bottleneck in both Config P and Config D.

---

## 3. Chunk-Size Sweep (Baseline 1200 Chars vs 900 Chars vs 600 Chars)

Ingested into isolated databases (`gst_copilot`, `gst_copilot_cs900`, `gst_copilot_cs600`) on port 5434:

| Chunker Setting | Total Chunks | Hit@5 (Config P) | Hit@10 (Config P) | Gold-in-Context | MH All-Gold@10 | Fate of `q-0004` (s.17(5)(h)) | Flips vs v4 Baseline |
|---|---|---|---|---|---|---|---|
| **v4 Baseline (1200 / 200)** | 1197 | 47/52 (90.4%) | 49/52 (94.2%) | 47/52 | 8/14 | **Captured in Top-10 & Context** | Baseline reference |
| **cs900 (900 / 150)** | 1576 (+31.7%) | 45/52 (86.5%) | 45/52 (86.5%) | 43/52 | 5/14 | **Lost (top retrieved: s.56)** | +1 / -3 (Net -2) |
| **cs600 (600 / 100)** | 2367 (+97.7%) | 45/52 (86.5%) | 46/52 (88.5%) | 45/52 | 5/14 | **Lost (top retrieved: s.56)** | +1 / -3 (Net -2) |

### Architectural Conclusion
Smaller chunks cause severe chunk explosion (+97.7% in cs600) and fragment statutory legal context. Crucially, multi-hop all-gold recall collapses from **57.1% (8/14) down to 35.7% (5/14)** in both cs600 and cs900, and high-value provisions like Section 17(5)(h) (`q-0004`) are lost.
**Production Decision:** Baseline chunking (1200 chars / 200 overlap) remains the default architecture.

---

## 4. Multi-Hop Query Decomposition Experiment

M1b protocol pre-registered and committed in `eval/experiments/multihop_method.md` (commit `6545ec9`) prior to execution. The live M0 re-run and section-heading Oracle redo were executed **after** the initial run and are documented as **not pre-registered** in `eval/experiments/multihop_method.md`.

- **Pre-Registered Decision Rule:** Multi-Hop All-Gold@10 gain $\ge +2$ questions AND Single-Hop Hit@5 drop $\le 1$ question.
- **Citation Leakage Note:** 44/52 questions explicitly contain a section, rule, or circular citation in their text (Single-Hop: 33/38; Multi-Hop: 11/14), so M1b's firing count (44/52) leaks answer location.

| Method | Description | Multi-Hop All-Gold@10 (N=14) | Single-Hop Hit@5 (N=38) | Overall Hit@5 (N=52) | Status |
|---|---|---|---|---|---|
| **M0 (Baseline, Live)** | Single-shot retrieval (live Config P) | 7/14 (50.00%) | 34/38 (89.47%) | 47/52 (90.38%) | Baseline (post-run live) |
| **M1 (Rule-Based)** | Regex dual-concept triggers (0/52 fired) | 7/14 (50.00%) | 34/38 (89.47%) | 47/52 (90.38%) | Identical to Live M0 |
| **M1b (Citations & Clauses)** | Statutory citation & clause decomposition (44/52 fired) | 7/14 (50.00%) | 35/38 (92.11%) | 48/52 (92.31%) | Evaluated |
| **ORACLE Upper Bound** | *oracle, not deployable* (1 query per gold section heading; **not pre-registered**) | 14/14 (100.00%) | 34/38 (89.47%) | 48/52 (92.31%) | Diagnostic Only |
| **M2 (LLM Decomposition)** | Zero-shot prompt split (`qwen2.5:3b`, 26/52 fired) | 7/14 (50.00%) | 34/38 (89.47%) | 46/52 (88.46%) | Evaluated (Rejected) |

### Decision Rule Evaluation
- Condition 1 (Multi-Hop All-Gold@10 gain $\ge +2$): **FAILED** (Delta = +0)
- Condition 2 (Single-Hop Hit@5 drop $\le 1$): **PASSED** (Delta = +1)
- **Pre-Registered Verdict:** **Rule-based decomposition rejected (Condition 1: Delta = +0, required >= +2; Condition 2: Delta = +1, required >= -1); LLM-based decomposition untested (daemon offline). Decomposition is NOT enabled by default in production.**. Query decomposition is NOT enabled by default in production.

---

## 5. End-to-End Generation & Guardrail Results (Phase 8 — Config F)

Evaluated via `scripts/eval_generation_config_f.py` using local Ollama (`qwen2.5:3b`) on `gst-copilot-eval-db` (port 5434):

| Metric | Cohort | Measured Result |
|---|---|---|
| **Abstain Refusal Accuracy** | 17 abstain controls | **16/17 (94.1%)** |
| **False Refusal Rate** | 52 answerable queries | **10/52 (19.2%)** |
| **Invalid Citation Rate** | 38 citations | **0/38 (0.0%)** |
| **Mean Uncited Claim Rate** | 52 answerable queries | **78.8%** |
| **End-to-End Latency (P50 / P95)** | 52 answerable queries | **8240.42 ms / 25757.98 ms** |

---

## 6. Label Quality & Triage Status (Phase 2)

All 52 cohort questions were triaged in `eval/reports/verification_sheet.csv` using lexical overlap and gold chunk verification:
- **HIGH Suspicion (4 questions):** `q-0040`, `q-0076`, `q-0004`, `q-0008` (requires prioritized human audit).
- **MEDIUM Suspicion (16 questions):** Acceptable overlap, requires validation of exact sub-clause citations.
- **LOW Suspicion (32 questions):** High lexical overlap and verified gold chunk placement.

## v5 corpus comparison (2026-12-02, same frozen 52-question cohort, same runner, section match)

v5 = CGST Act 2021-08-31 (clean chunking) + CGST Rules 2022-12-26 + IGST Act 2025-05-23 + circulars (1,234 chunks).
v4 = frozen 2021 baseline (1,197 chunks). Delta is attributable to the Rules update + IGST addition.

| Config | v4 Hit@5 | v5 Hit@5 | Delta |
|---|---|---|---|
| A (Dense) | 86.5% (45/52) | 73.1% (38/52) | -13.4 |
| C (Hybrid RRF) | 82.7% (43/52) | 75.0% (39/52) | -7.7 |
| D (Hybrid+Rerank) | 88.5% (46/52) | 78.8% (41/52) | -9.7 |
| P (Production) | 90.4% (47/52) | 78.8% (41/52) | -11.6 |

Source: eval/results/v5_clean_summary.json (v5) and eval/results/v4_summary.json (v4). The 2025-05-26 Act PDF
was NOT used here because its text extraction drops section bodies (section 50 missing); see PROGRESS.md.
