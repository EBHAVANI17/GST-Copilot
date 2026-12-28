# ADR 0058: Ragas, DeepEval and Promptfoo on the golden set

Status: accepted (v0.53.0)

## Context

Since M1 the project has its own evaluation (`python -m gst_copilot.evals`): retrieval
hit@k and MRR at document and section level, keyword checks, refusal rates, cost and
latency, and an LLM judge for faithfulness and correctness (ADR 0013, 0014). The numbers
are honest but home-grown, so they cannot be compared with other RAG systems, and the
standard metric names (faithfulness, answer relevancy, context precision, context recall,
hallucination) did not appear anywhere.

## Decision

1. **One dataset, three tools.** Every eval run also writes
   `reports/eval-<time>.dataset.jsonl` with Ragas' field names (`user_input`,
   `retrieved_contexts`, `response`, `reference`, plus `DOC:SECTION` ids). Answers are
   generated once by our pipeline; the tools only score them, so differences come from the
   metrics, not from different answers.
2. **Exact retrieval metrics first.** The golden set already names the sections that hold
   each answer, so `context_precision` (rank-aware, the Ragas definition) and
   `context_id_recall` are computed exactly, with no LLM, in every normal run.
3. **Ragas** (`python -m gst_copilot.evals.ragas_run`): faithfulness, answer relevancy,
   context precision and context recall, using the metric classes' `ascore` directly, a
   semaphore for concurrency, and one error per row instead of a failed run. Answer
   relevancy uses the app's own local embeddings.
4. **DeepEval** (`pytest -m llm_eval tests/llm_evals`): one test per question with
   faithfulness, answer relevancy, contextual precision and hallucination thresholds;
   unanswerable questions must be refused. Not in the default test run.
5. **Promptfoo** (`evals/promptfoo/`): a Python provider that answers through the real
   pipeline with a prompt version from its config (`ask(..., prompt_version=...)`), and
   tests generated from the golden set with deterministic checks, to compare m2-v5, m2-v6
   and m2-v7 side by side. Holdout and safety sets are never used to choose a prompt.
6. **Same judge, no vendor cloud.** All three call the OpenAI-compatible judge already
   configured for evals/judge.py. Ragas and DeepEval telemetry is switched off in code;
   Promptfoo's is switched off by an environment variable in the documented command, and
   the config sets `sharing: false`.
7. **Optional dependencies.** `pip install -e ".[evals]"`; the app never imports them.
   Code that touches the libraries types them as `Any`, so mypy gives the same result with
   or without them (CI runs without).

## Consequences

- A small local judge (qwen2.5:7b) is noisier than a large one. Ragas and DeepEval
  numbers are for comparing runs with the same judge, not absolute truth; the ID-based
  retrieval metrics and the hand-checked judge (ADR 0014) remain the gate.
- DeepEval 4 scores hallucination with higher = better; older versions did the
  opposite. The extra pins deepeval 4.
- The wiring was checked end to end with a stub model server: the eval run writes the
  dataset, Ragas and DeepEval read it and call the judge, and Promptfoo runs all three
  prompt versions through the provider. Real scores need the indexed law and a real model.
