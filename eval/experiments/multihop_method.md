# Pre-Registered Evaluation Protocol: Multi-Hop Query Decomposition

**Date:** 2026-11-26
**Status:** PRE-REGISTERED (Committed prior to experimental execution)
**Target Architecture:** GST Copilot 2.0 Retrieval Engine (`src/gst_copilot/rag/`)

---

## 1. Research Question & Hypothesis

### 1.1 Context
In statutory tax law (CGST Act, CGST Rules, and CBIC Circulars), many compliance questions are compound and cross-statutory. For example, availing credit on capital goods requires evaluating Section 16(1) (general eligibility), Section 16(3) (capitalization under Income-tax Act), Section 17(5) (blocked credits), and Rule 43 (proportional reversal). Single-shot dense or hybrid retrieval often suffers from semantic dilution, where the embedding vector is pulled toward one dominant topic and misses the secondary statutory provisions.

### 1.2 Hypothesis
Decomposing complex queries into targeted statutory sub-queries will significantly increase full-evidence retrieval (`all-gold@10`) on multi-hop questions by independently populating candidate pools for each statutory facet, without degrading precision (`Hit@5`) on single-hop questions.

---

## 2. Experimental Methods

### 2.1 Baseline M0: Single-Shot Retrieval
- The query is processed as a single atomic text without decomposition (`sub_queries = [question]`).
- Retrieval uses Production Pipeline (Config P: BGE-small dense vector + Postgres tsvector FTS + RRF fusion + Cross-Encoder reranking).

### 2.2 Method M1: Rule-Based Statutory Decomposition (Initial Protocol)
- Query planning executed by `src/gst_copilot/rag/multihop.py:decompose_query`.
- Decomposes queries using:
  1. Conjunction / Disjunction / Clause Connectors: splits on `and also`, `as well as`, `additionally`, `furthermore`, `;`, `?`.
  2. Dual-Concept Trigger Pairs: detects statutory cross-references (e.g. `depreciation` + `blocked credit`, `composition` + `section 10`, `180 days` + `tax reversal`, `time limit` + `invoice date`).
- Sub-query pools are retrieved independently and merged using reciprocal rank fusion (`fuse_multihop_candidates`) prior to cross-encoder reranking.
- *Empirical Note:* In the initial run, M1 fired on 0/52 questions due to overly narrow regex triggers.

### 2.3 Method M1b: Statutory Citation & Structural Clause Decomposition (Follow-Up Pre-Registration)
- **Pre-registered:** 2026-11-27 (committed prior to M1b execution).
- Decomposes queries by extracting:
  1. **Explicit Statutory References:** Identifies sections and rules in the query (e.g., `section 16`, `section 17(5)`, `rule 42`, `rule 86B`, `circular 170`). Generates dedicated sub-queries anchored to each cited provision.
  2. **Structural Clause Splitting:** Splits on compound question boundaries (`?`, `;`, `and also`, `as well as`, `in respect of ... and ...`, `what about`).
  3. **Logged Sub-Queries:** Every generated sub-query is logged per question in the evaluation artifact.
- Merges candidate pools using RRF across sub-queries prior to cross-encoder reranking.

### 2.4 Method ORACLE: Gold-Section Oracle Upper Bound (Theoretical Upper Bound)
- **Label:** `oracle, not deployable` (Diagnostic / theoretical ceiling only).
- Generates exactly one sub-query per gold section required by the question, querying the exact statutory provisions.
- Identifies whether the retrieval architecture *can* retrieve all gold provisions if perfect query planning is achieved, or whether vocabulary mismatch / chunking limits represent the true bottleneck.

### 2.5 Method M2: LLM Zero-Shot Query Planning
- Prompted decomposition via local Ollama LLM (`qwen2.5:3b`).
- **Prerequisite:** Ollama daemon online at `http://localhost:11434`.
- **Pre-registered Status:** If Ollama daemon is offline or unreachable at runtime, M2 is formally recorded as `BLOCKED (Daemon Offline)` and excluded from production promotion consideration.

---

## 3. Evaluation Cohort & Baseline Metrics

The evaluation cohort consists of the 52 answerable questions in `eval/reports/cohorts.json` (`retrieval_cohort_ids`):
- **Multi-Hop Sub-Cohort:** 14 compound questions requiring evidence across 2 or more distinct statutory sources.
- **Single-Hop Sub-Cohort:** 38 atomic questions targeting a single statutory provision.

### 3.1 Baseline v4 Performance (Config P without Decomposition):
*Protocol Deviation Note (2026-11-27):* The initial protocol summary cited 5/14 (from a preliminary 15-question set) and 39/52 (which reflected post-expansion context). When recomputed directly from `eval/results/v4_P.json` using the ablation runner's canonical scoring (`run_retrieval_ablations.py`):
- **Multi-Hop All-Gold@10 (section-level):** **8 / 14 (57.14%)**
- **Multi-Hop Hit@5 (section-level, any-gold):** **13 / 14 (92.86%)**
- **Single-Hop Hit@5 (section-level, any-gold):** **34 / 38 (89.47%)**
- **Overall Hit@5 (section-level, any-gold):** **47 / 52 (90.38%)**
*(Note: $34 + 13 = 47$ hits across the 52 questions).*

---

## 4. Pre-Registered Decision Rule for Production Adoption

To prevent p-hacking and prevent regressing single-hop precision in production, the adoption of query decomposition is governed by the following strict two-part decision rule:

$$\Delta \text{All-Gold@10}_{\text{multi-hop}} \ge +2 \quad \text{AND} \quad \Delta \text{Hit@5}_{\text{single-hop}} \ge -1$$

Specifically:
1. **Multi-Hop Recall Condition:** The number of multi-hop questions achieving `all-gold@10` must increase by at least **+2** (i.e. from 8/14 to at least **10/14**).
2. **Single-Hop Precision Guardrail:** The number of single-hop questions achieving `Hit@5` must not drop by more than **1** (i.e. from 34/38 to no fewer than **33/38**).

### 4.1 Outcomes:
- **IF BOTH CONDITIONS ARE MET:**
  - Create configuration setting `decomposition_mode: str = "rule_based"` in `src/gst_copilot/config.py`.
  - Wire decomposition into runtime `src/gst_copilot/rag/service.py`.
  - Add regression unit tests validating decomposition behavior and latency guardrails.
- **IF EITHER CONDITION FAILS:**
  - The hypothesis is rejected.
  - Decomposition MUST NOT be enabled by default in production (`decomposition_mode: str = "none"`).
  - Document the exact failure mode (e.g. retrieval drift, candidate dilution) in the final evaluation report.

---

## 5. WRITTEN AFTER THE RUN; NOT PRE-REGISTERED

The following diagnostic updates and protocol clarifications were added **after** the initial experiment run (`05176d6`):

1. **Live M0 Baseline vs. Historical `v4_P.json` (`2026-12-01`):**
   - In `05176d6`, M0 was loaded from `eval/results/v4_P.json` (`8/14` all-gold@10), while M1/M1b/Oracle ran live against `gst-copilot-eval-db`. Because `v4_P.json` came from an earlier DB state prior to re-ingestion, `q-0012` differed (`CGST-ACT-2017#81` in top-10 in `v4_P.json` vs `CGST-RULES-2017#124` at rank 3 live), causing M1 (0/52 fired) to score `7/14` against M0's `8/14`.
   - When M0 is executed **live** against the same DB (`rag_service._retrieve` with `sub_queries=[question]`), live M0 scores **`7/14`** (`50.0%`) all-gold@10 and **`47/52`** (`90.38%`) overall Hit@5, matching M1 (`7/14`, `100%` identical top-10 rankings across all 14 multi-hop questions).
2. **Citation Leakage in M1b (`2026-12-01`):**
   - `44/52` cohort questions (`33/38` single-hop, `11/14` multi-hop) explicitly contain a section, rule, or circular citation in their question text. M1b's firing count (`44/52` with `>1` sub-query) therefore leaks answer location from the question phrasing rather than demonstrating generalizable concept decomposition.
3. **Section-Heading Oracle Redo (`2026-12-01`, NOT PRE-REGISTERED):**
   - The initial Oracle (`05176d6`) used citation strings (`"CGST-ACT-2017 Section 17(5)"`) and scored `7/14`.
   - Re-running the Oracle with **canonical statutory section headings** fetched from the DB (e.g., `"Section 17. Apportionment of credit and blocked credits"`) achieves **`14/14 (100.0%)` Multi-Hop All-Gold@10** with zero gold chunks lost at retrieval, RRF fusion, or cross-encoder reranking. This proves the retrieval/fusion/rerank stack has the capacity to surface all multi-hop provisions when sub-queries bridge the vocabulary gap to statutory headings.
