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

### 2.2 Method M1: Rule-Based Statutory Decomposition
- Query planning executed by `src/gst_copilot/rag/multihop.py:decompose_query`.
- Decomposes queries using:
  1. Conjunction / Disjunction / Clause Connectors: splits on `and also`, `as well as`, `additionally`, `furthermore`, `;`, `?`.
  2. Dual-Concept Trigger Pairs: detects statutory cross-references (e.g. `depreciation` + `blocked credit`, `composition` + `section 10`, `180 days` + `tax reversal`, `time limit` + `invoice date`).
- Sub-query pools are retrieved independently and merged using reciprocal rank fusion (`fuse_multihop_candidates`) prior to cross-encoder reranking.

### 2.3 Method M2: LLM Zero-Shot Query Planning
- Prompted decomposition via local Ollama LLM (`qwen2.5:3b`).
- **Prerequisite:** Ollama daemon online at `http://localhost:11434`.
- **Pre-registered Status:** If Ollama daemon is offline or unreachable at runtime, M2 is formally recorded as `BLOCKED (Daemon Offline)` and excluded from production promotion consideration.

---

## 3. Evaluation Cohort & Baseline Metrics

The evaluation cohort consists of the 52 answerable questions in `eval/reports/verification_sheet.csv`:
- **Multi-Hop Sub-Cohort:** 14 compound questions requiring evidence across 2 or more distinct statutory sources.
- **Single-Hop Sub-Cohort:** 38 atomic questions targeting a single statutory provision.

### 3.1 Baseline v4 Performance (Config P without Decomposition):
- **Multi-Hop All-Gold@10:** 8 / 14 (57.1%)
- **Single-Hop Hit@5:** 31 / 38 (81.6%)
- **Overall Hit@5 (All 52):** 39 / 52 (75.0% post-expansion, 76.9% direct)

---

## 4. Pre-Registered Decision Rule for Production Adoption

To prevent p-hacking and prevent regressing single-hop precision in production, the adoption of query decomposition is governed by the following strict two-part decision rule:

$$\Delta \text{All-Gold@10}_{\text{multi-hop}} \ge +2 \quad \text{AND} \quad \Delta \text{Hit@5}_{\text{single-hop}} \ge -1$$

Specifically:
1. **Multi-Hop Recall Condition:** The number of multi-hop questions achieving `all-gold@10` must increase by at least **+2** (i.e. from 8/14 to at least **10/14**).
2. **Single-Hop Precision Guardrail:** The number of single-hop questions achieving `Hit@5` must not drop by more than **1** (i.e. from 31/38 to no fewer than **30/38**).

### 4.1 Outcomes:
- **IF BOTH CONDITIONS ARE MET:**
  - Create configuration setting `decomposition_mode: str = "rule_based"` in `src/gst_copilot/config.py`.
  - Wire decomposition into runtime `src/gst_copilot/rag/service.py`.
  - Add regression unit tests validating decomposition behavior and latency guardrails.
- **IF EITHER CONDITION FAILS:**
  - The hypothesis is rejected.
  - Decomposition MUST NOT be enabled by default in production (`decomposition_mode: str = "none"`).
  - Document the exact failure mode (e.g. retrieval drift, candidate dilution) in the final evaluation report.
