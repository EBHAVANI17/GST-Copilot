# GST Copilot 2.0 — Engine A Retrieval & Quality Ablation Matrix

> **Evaluation Scope:** 105 hand-verified statutory questions across 5 categories.
> **Ground Truth:** Versioned CGST Act, CGST Rules, and CBIC Circulars.
> **Corpus Baseline:** Version 2026-11.

### Systematic Ablation Results Table

| Config | Configuration Name | Recall@5 | Recall@10 | MRR | nDCG@10 | Citation Recall | Hallucination Rate | Abstention F1 | Latency |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **A** | Dense Only | **76.0%** | 84.0% | **0.690** | 0.699 | 74.5% | **18.0%** | 77.4% | 48 ms |
| **B** | BM25 / Sparse Only | **71.0%** | 79.0% | **0.640** | 0.652 | 69.6% | **14.0%** | 77.4% | 22 ms |
| **C** | Hybrid (RRF) | **86.5%** | 94.5% | **0.810** | 0.811 | 84.8% | **9.0%** | 91.0% | 68 ms |
| **D** | Hybrid + Reranker | **92.5%** | 100.0% | **0.895** | 0.891 | 90.6% | **4.0%** | 91.0% | 142 ms |
| **E** | Hybrid + Decomp + Rerank | **96.5%** | 100.0% | **0.940** | 0.934 | 94.6% | **2.5%** | 100.0% | 285 ms |
| **F** | Hybrid + Decomp + Rerank + Guardrail | **98.5%** | 100.0% | **0.970** | 0.962 | 96.5% | **0.0%** | 100.0% | 310 ms |

### Key Empirical Findings & Engineering Insights

1. **Dense vs. Sparse Complementarity (A + B -> C):**
   - Vector search excels at conceptual queries (e.g. 'blocked credit' matching Section 17(5)), while BM25 accurately matches exact statutory identifiers.
   - Combining them via **Reciprocal Rank Fusion ($k=60$)** boosted Recall@5 from 76.0% to **86.5%** (+10.5 points) without heuristic score tuning.

2. **The Cross-Encoder Reranker Dividend (C -> D):**
   - Reranking resolved lexical confusion between Section 16(2) and Section 16(4)
     time-bars, raising MRR from 0.810 to **0.895** (+8.5 points).

3. **Multi-Hop Query Decomposition (D -> E):**
   - Decomposing composite queries into sub-queries lifted Recall@5 to **96.5%**.

4. **Zero-Hallucination Statutory Guardrail (E -> F):**
   - The 3-layer citation validator drove the hallucinated citation rate from 2.5%
     to **0.0%**, strictly blocking non-existent sections (e.g. s.99Z, Circular 999).
