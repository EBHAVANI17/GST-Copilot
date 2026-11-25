# Retrieval Evaluation Normalization & Matching Rules

To ensure transparent and reproducible retrieval metrics, every retrieved `RetrievedChunk` is evaluated against each `gold_sources` entry using two distinct matching criteria: **Section-Level Match** and **Strict Sub-Clause Match**.

---

## 1. Gold Source Normalization

Each string in `gold_sources` is normalized to a `(doc_id, base_section, sub_clause)` tuple:

| Raw Gold Source Example | `doc_id` | `base_section` | `sub_clause` |
|---|---|---|---|
| `CGST Act s.16(4)` | `CGST-ACT-2017` | `16` | `(4)` |
| `CGST Act s.17(5)(a)` | `CGST-ACT-2017` | `17` | `(5)(a)` / `(a)` |
| `CGST Act s.16` | `CGST-ACT-2017` | `16` | `None` |
| `CGST Rules r.86B` | `CGST-RULES-2017` | `86B` | `None` |
| `CGST Rules r.36(4)` | `CGST-RULES-2017` | `36` | `(4)` |
| `CBIC Circular No. 170/02/2022-GST` | `CIRC-170-2022` | `None` | `None` |
| `CBIC Circular No. 193/05/2023-GST` | `CIRC-193-2023` | `None` | `None` |

---

## 2. Matching Definitions

### A. Section-Level Match
A retrieved chunk matches a gold source at the **section level** if:
1. `chunk.doc_id == gold.doc_id`, **AND**
2. If `gold.base_section` is not `None`: `chunk.section == gold.base_section` (case-insensitive, stripped).
3. If `gold.base_section` is `None` (e.g., a Circular): `chunk.doc_id == gold.doc_id` is sufficient.

*Rationale:* PostgreSQL chunks store the parent section or rule number in `chunks.section` (e.g., `"16"`, `"17"`, `"86B"`). Section-level match measures whether the retriever surfaced the correct statutory section or circular.

### B. Strict Sub-Clause Match
A retrieved chunk matches a gold source at the **strict sub-clause level** if:
1. It satisfies **Section-Level Match**, **AND**
2. If `gold.sub_clause` is specified (e.g., `s.16(4)` or `s.17(5)(a)`):
   - Every sub-clause token in the hierarchy appears in `chunk.text` (e.g., for `s.16(4)`, `"(4)"` appears in `chunk.text`; for `s.17(5)(a)`, both `"(5)"` and `"(a)"` appear in `chunk.text`, or the specific clause marker appears in `chunk.text`).
3. If `gold.sub_clause` is `None` (e.g., `CGST Act s.16` or a Circular): equivalent to Section-Level Match.

*Rationale:* A section like Section 17 can span 9 chunks. Section-level match credits any chunk from Section 17, whereas Strict Sub-Clause Match verifies that the specific chunk containing the target sub-clause (e.g. `17(5)(a)`) was retrieved.

---

## 3. Pre-Expansion Chunks vs. Post-Expansion Context

Because `service._retrieve()` returns both:
1. **`chunks`** (the top-$k$ ranked passages before expansion), and
2. **`context`** (the expanded passages after `rag.expand.expand()` pulls surrounding chunks of the same section up to `context_max_chars`),

metrics are computed and reported separately for **Pre-Expansion Chunks** (measuring ranking precision) and **Post-Expansion Context** (measuring whether the LLM actually receives the gold passage).
