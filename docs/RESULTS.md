# Measured Evaluation Results & Quality Benchmarks

> **Evaluation Date:** 2026-11-27 10:27:44 UTC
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

## 2. Component Latency Breakdown

Measured on dedicated evaluation database (`gst-copilot-eval-db`, port 5434) after `ANALYZE chunks; ANALYZE statutory_documents;`.
Benchmark protocol: 3 discarded warm-up passes, 3 measured passes across 52 answerable questions (156 samples per configuration) executed directly through production `_retrieve`.

| Configuration | Embed P50 | Candidate Pool Retrieve P50 | Rerank P50 | Section Expand P50 | Total P50 | Total P95 |
|---|---|---|---|---|---|---|
| **Config A** | 11.60 ms | 7.90 ms | - | 4.10 ms | **24.20 ms** | **56.60 ms** |
| **Config D** | 16.90 ms | 207.45 ms | 1144.45 ms | 4.90 ms | **1388.75 ms** | **1850.95 ms** |
| **Config P** | 11.60 ms | 8.00 ms | 726.60 ms | 4.70 ms | **750.10 ms** | **951.55 ms** |

> **Hardware Context:** CPU: Intel64 Family 6 Model 186 Stepping 2, GenuineIntel (8 cores / 12 threads) | Host RAM: 15.65 GB | Docker Limit: 7.58 GiB (WSL host allocation) | Python: 3.13.17
> **Benchmark Label:** *"indicative, laptop CPU, retrieval only"*
> **Observation:** In production (Config P), candidate pool retrieval is dense vector search only (P50 = 8.00 ms). Config D incorporates full-text search and RRF fusion, widening candidate retrieval to P50 = 207.45 ms. Cross-encoder reranking is the primary CPU latency contributor in both configurations.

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

## 4. Multi-Hop Query Decomposition Experiment (Pre-Registered)

Protocol pre-registered and committed in `eval/experiments/multihop_method.md` (commit `6545ec9`) prior to execution.

- **Pre-Registered Decision Rule:** Multi-Hop All-Gold@10 gain $\ge +2$ questions AND Single-Hop Hit@5 drop $\le 1$ question.

| Method | Description | Multi-Hop All-Gold@10 (N=14) | Single-Hop Hit@5 (N=38) | Overall Hit@5 (N=52) | Status |
|---|---|---|---|---|---|
| **M0 (Baseline)** | Single-shot retrieval (reconciled Config P) | 8/14 (57.14%) | 34/38 (89.47%) | 47/52 (90.38%) | Baseline |
| **M1 (Rule-Based)** | Regex dual-concept triggers | 7/14 (50.00%) | 34/38 (89.47%) | 47/52 (90.38%) | Evaluated |
| **M1b (Citations & Clauses)** | Statutory citation & clause decomposition | 7/14 (50.00%) | 35/38 (92.11%) | 48/52 (92.31%) | Evaluated |
| **ORACLE Upper Bound** | *oracle, not deployable* (1 query per gold section) | 7/14 (50.00%) | 35/38 (92.11%) | 48/52 (92.31%) | Diagnostic Only |
| **M2 (LLM Decomposition)** | Zero-shot prompt split (`qwen2.5:3b`) | N/A | N/A | N/A | **untested (Ollama daemon offline)** |

### Decision Rule Evaluation
- Condition 1 (Multi-Hop All-Gold@10 gain $\ge +2$): **FAILED** (Delta = -1)
- Condition 2 (Single-Hop Hit@5 drop $\le 1$): **PASSED** (Delta = +1)
- **Pre-Registered Verdict:** **Rule-based decomposition rejected (Condition 1: Delta = -1, required >= +2; Condition 2: Delta = +1, required >= -1); LLM-based decomposition untested (daemon offline). Decomposition is NOT enabled by default in production.**. Query decomposition is NOT enabled by default in production.

---

## 5. End-to-End Generation & Guardrail Status (Phase 8)

- **Status:** **BLOCKED (Ollama Daemon Offline)**
- **Audit Details:** Evaluated in `eval/logs/phase8_generation.log`. Ollama daemon at `http://localhost:11434` timed out.
- **Integrity Compliance:** In accordance with strict anti-simulation protocols, no synthetic LLM completions or simulated generation scores were created.
- **Unblocking Requirements:** Start host Ollama service (`ollama serve`), pull `qwen2.5:3b`, and run `scripts/eval_generation_config_f.py`.

---

## 6. Label Quality & Triage Status (Phase 2)

All 52 cohort questions were triaged in `eval/reports/verification_sheet.csv` using lexical overlap and gold chunk verification:
- **HIGH Suspicion (4 questions):** `q-0040`, `q-0076`, `q-0004`, `q-0008` (requires prioritized human audit).
- **MEDIUM Suspicion (16 questions):** Acceptable overlap, requires validation of exact sub-clause citations.
- **LOW Suspicion (32 questions):** High lexical overlap and verified gold chunk placement.
