# GST Copilot Evaluation Methodology & Benchmarking Protocol

This document specifies the empirical evaluation methodology, golden cohorts, metric definitions, latency benchmarking protocols, and experimental decision rules for GST Copilot 2.0 (`gst_copilot.rag`).

---

## 1. Principles & Anti-Simulation Invariants

To guarantee scientific rigor, empirical reproducibility, and enterprise trust:
1. **Zero Simulation Invariant:** No evaluation metric, ablation score, latency figure, or citation accuracy rate may ever be generated synthetically, hardcoded, or fabricated by a language model. Every reported number must be dynamically computed by executing the software against a live, migrated database.
2. **Pre-Registration Requirement:** Methodological rules, threshold decision gates, and success criteria for experimental interventions must be written and committed to version control *before* running evaluations on benchmark cohorts.
3. **Hardware & Environment Transparency:** All timing and throughput metrics must explicitly specify the host machine, CPU architecture, core counts, RAM availability, container constraints, driver version, and whether GPU acceleration was utilized.
4. **Human Label Triage Distinction:** Curated human-verified labels must be clearly segregated from synthetic or generated test pairs. Unverified labels are maintained under provisional status and triaged via systematic suspicion scoring.

---

## 2. Benchmark Cohorts

The evaluation harness evaluates questions across four frozen cohorts defined in `eval/reports/cohorts.json`:

| Cohort | Size | Composition | Purpose |
|---|---|---|---|
| **Retrieval Cohort** | 52 questions | 38 Single-Hop, 14 Multi-Hop (8 Human, 44 Generated) | Core statutory retrieval accuracy, recall, and context expansion |
| **Abstention Cohort** | 17 questions | Out-of-scope non-GST, personal income tax, and unanswerable queries | Measures fail-closed safety and cross-encoder abstention AUROC |
| **Generation Cohort** | 16 questions | Adversarial, ambiguous, and temporal-edge queries | End-to-end LLM answer fidelity, faithfulness, and refusal accuracy |
| **Legacy Cohort** | 67 questions | Historical benchmark set | Backwards compatibility and regression tracking |

### Question Triage & Suspicion Scoring
Questions in the retrieval cohort are audited via `eval/reports/verification_sheet.csv`. Each question is scored on:
- **Lexical Overlap:** Jaccard token overlap between the user question and the text of the ground-truth statutory section.
- **Gold Chunk Placement:** Verified presence of the exact citation within the ingested corpus.
- **Suspicion Tiering:** Questions with zero overlap and missing gold chunks are prioritized as `HIGH` suspicion for immediate legal expert verification.

---

## 3. Metric Definitions

Evaluations measure pre-expansion retrieval ranks and post-expansion LLM context windows:

### Pre-Expansion Retrieval Metrics
- **Section-Level Match:** A retrieved chunk matches a gold citation if `chunk.document_id == gold.document_id` and `chunk.section == gold.section` (e.g. Section 16 of CGST Act).
- **Strict Sub-Clause Match:** A retrieved chunk matches only if the base section matches *and* all cited sub-clause designations (e.g. `(4)`, `(5)(a)`) are physically present within `chunk.text`.
- **Hit@k (k=5, 10):** Binary indicator ($1$ or $0$) of whether at least one required gold citation appears in the top-$k$ pre-expansion candidate list.
- **Fractional Recall@k:** Mean across cohort questions of $\frac{|\text{matched gold sources in top-}k|}{|\text{total gold sources required for question}|}$.
- **Multi-Hop All-Gold@10:** Strict fraction of multi-hop questions ($\ge 2$ required citations) where *every* required gold source appears in the top-10 candidate chunks.
- **MRR (Mean Reciprocal Rank):** $\frac{1}{\text{rank}}$ of the first correctly matched gold citation within top-10 candidates.
- **nDCG@10:** Normalized Discounted Cumulative Gain over distinct gold sources matched across ranks 1 through 10.
- **Bootstrap 95% Confidence Intervals:** Empirical percentile intervals computed from 1,000 resamples with replacement using a fixed pseudo-random seed (`42`).

### Post-Expansion Context Metrics
- **Gold-in-Context:** Fraction of cohort questions where at least one required statutory citation is present in the final context window assembled for the LLM after section expansion.

---

## 4. Latency Benchmarking Protocol

Latency benchmarks are executed via `scripts/benchmark_latency_v4.py` under the following conditions:

1. **Database Isolation:** Run against a dedicated local pgvector container (`gst-copilot-eval-db`, port 5434).
2. **Catalog Warmth:** Pre-executed `ANALYZE chunks; ANALYZE statutory_documents;` to ensure PostgreSQL planner statistics are up to date.
3. **Warm-Up Passes:** 3 complete passes across all 52 questions are run and discarded to warm query caches, connection pools, and BGE embedding models.
4. **Measured Sampling:** 3 subsequent measured passes across 52 answerable questions yield 156 samples per configuration.
5. **Component Instrumentation** (via production `rag_service._retrieve()`):\
   - `embed`: Query encoding time via BGE-small / FastEmbed.
   - `retrieve`: Candidate pool retrieval — vector cosine search (Config A/P) or hybrid pgvector + FTS with Reciprocal Rank Fusion (Config D).
   - `rerank`: Cross-encoder scoring and re-sorting of the top-$k$ candidates (Config D/P only; absent for Config A).
   - `expand`: Section-level context expansion after final ranking (when enabled).
   - `total`: Cumulative wall-clock time from query submission to candidate pool completion.
6. **Reporting:** Both Median (P50) and 95th Percentile (P95) are reported alongside host hardware specs.

---

## 5. Chunk-Size Sweep Protocol

To evaluate the trade-off between retrieval granularity and macro statutory context:
- Ingestion pipelines run across three configurations:
  - **cs1200 (Baseline):** 1,200 characters per chunk, 200 characters overlap.
  - **cs900:** 900 characters per chunk, 150 characters overlap.
  - **cs600:** 600 characters per chunk, 100 characters overlap.
- Each configuration is loaded into a dedicated, isolated database (`gst_copilot`, `gst_copilot_cs900`, `gst_copilot_cs600`) to prevent corpus cross-contamination.
- Evaluations are run across identical question cohorts and scored on Hit@5, Hit@10, Multi-Hop All-Gold@10, Gold-in-Context, and flip analysis (questions that improved vs degraded).

---

## 6. Pre-Registered Experimental Protocols

Before introducing algorithmic modifications to production pipelines, a formal pre-registration markdown document must be authored and committed.

### Case Study: Multi-Hop Query Decomposition (`eval/experiments/multihop_method.md`)
- **Hypothesis:** Splitting compound queries into sub-queries improves recall on multi-hop legal questions.
- **Pre-Registered Decision Rule:**
  - *Condition 1:* Multi-Hop All-Gold@10 must increase by at least $+2$ questions ($\ge +14.3\%$).
  - *Condition 2:* Single-Hop Hit@5 must not degrade by more than $1$ question ($\le -2.6\%$).
- **Outcome (M1b — Statutory Citation & Clause Decomposition):** Condition 1 failed ($\Delta_{\text{MH All-Gold@10}} = -1$, required $\ge +2$). Single-hop precision improved by $+1$. In strict adherence to the pre-registered protocol, query decomposition was rejected; `decomposition_mode="none"` remains the production default.
