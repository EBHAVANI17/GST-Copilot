# GST Copilot Retrieval Evaluation Harness

Empirical retrieval evaluation for Engine A (`gst_copilot.rag`), measuring retrieval and context-expansion quality over curated golden cohorts without LLM generation calls.

## 1. Running the Ablation

Run against a migrated and ingested PostgreSQL+pgvector database:

- Default full run (all configs A–E, P, pool sweep, abstain AUROC):
  `python -m eval.runners.run_retrieval_ablations`
- CLI alias:
  `gst-copilot eval-ablations`
- Targeted config subset with custom output prefix (skipping abstain AUROC):
  `python -m eval.runners.run_retrieval_ablations --label v4 --configs A C D P --skip-abstain`

## 2. CLI Flags

- `--label <name>`: Prefix for saved output files (defaults to the current short git SHA).
- `--configs <ID...>`: Subset of configuration IDs to execute (`A`, `B`, `C`, `D`, `E`, `P`, `D_pool20`, `D_pool30`).
- `--skip-abstain`: Skips the cross-encoder abstention AUROC and threshold-sweep pass.
- `--no-save-raw`: Disables writing per-question raw ranking JSON files to `eval/results/`.

## 3. Outputs & Artifacts

- `eval/results/<label>_<config>.json`: Raw per-question rankings (pre-expansion `chunks`, post-expansion `context`, sub-queries, scores).
- `eval/results/<label>_summary.json`: Aggregated metrics, 95% bootstrap confidence intervals, pairwise deltas, missed questions, stage latencies, and abstain AUROC.
- `eval/reports/cohorts.json`: Frozen question ID lists for `retrieval_cohort` (52 `single_hop` + `multi_hop`), `generation_cohort` (16 `adversarial` + `ambiguous`), `abstain_cohort` (17), and `legacy_67_cohort`.
- `eval/reports/source_register.csv`: Per-pair `(question_id, gold_source)` corpus index availability and temporal audit.
- `eval/reports/normalization.md`: Canonical rules mapping raw citations to document IDs and matching tiers.
- `eval/reports/verification_sheet.csv`: Human audit spreadsheet pairing each cohort question with retrieved gold chunk excerpts.

## 4. Metric Definitions

- **Section-Level vs. Strict Sub-Clause Match**: Section match checks `doc_id` and base `section` (e.g., `16`); strict match also verifies every cited sub-clause marker (e.g., `(4)`, `(5)(a)`) appears in `chunk.text`.
- **Hit@k (k=5, 10)**: Fraction of cohort questions where at least one gold source matches within the top-`k` pre-expansion ranked chunks.
- **Fractional Recall@k**: Mean across questions of `|matched gold sources in top-k| / |total gold sources for question|`.
- **All-Gold@10 (Multi-Hop)**: Fraction of multi-hop questions with `>=2` gold sources where every required gold source appears in the top-10 ranked chunks.
- **Gold-in-Context**: Fraction of questions where at least one gold source appears anywhere inside the post-expansion LLM `context` list.
- **MRR & nDCG@10**: Mean Reciprocal Rank of the first top-10 match, and normalized Discounted Cumulative Gain over distinct gold sources matched in ranks 1–10.
- **Bootstrap 95% CI**: Percentile confidence interval from 1,000 fixed-seed (`42`) random resamples with replacement over cohort questions.
- **Abstain AUROC**: Mann-Whitney rank separation probability using top-1 `CrossEncoderReranker` scores comparing answerable queries vs. out-of-scope `should_abstain` controls.
