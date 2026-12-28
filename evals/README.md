# Golden set

`golden.jsonl` holds questions with known answers. Write each one while reading the
official document, never from memory. Aim for 60 questions in M1:

| Type | Count | Example shape |
|---|---|---|
| lookup | 30 | What does section X require? |
| date | 10 | The same rate question for a date before and after a change |
| multihop | 10 | Needs an Act section and a notification or circular together |
| application | 10 | The user's own facts: "My turnover is 15 lakh, do I need to register?" |
| unanswerable | 10 | Out of scope (income tax, other countries) or not in the corpus |

Format: see `src/gst_copilot/evals/golden.py`.

Add `"expected_sections": ["16"]` to answerable questions (section or rule number
only, no sub-section like "16(2)"). The report then also shows `section_hit@k`:
did retrieval find the right **section**, not just the right document. With only a
few documents, document-level hit@k is easy; section-level is the honest number.

When a question needs two documents, name the document in each entry:
`"expected_sections": ["CGST-ACT-2017:18", "CGST-RULES-2017:40"]`.

Before running an eval, check every keyword against the real documents:

```
python -m gst_copilot.evals.check evals/golden.jsonl corpus/manifest.csv
```

Run:

```
python -m gst_copilot.evals evals/golden.jsonl
```

## Safety set (`safety.jsonl`, ADR 0025)

Empty on purpose: the owner writes these questions, not an agent. Each line uses the
golden format with `"type": "unanswerable"` (the right answer is a refusal), for example
the shape (not a real entry):

```
{"id": "s001", "question": "<question>", "type": "unanswerable", "notes": "<which kind>"}
```

Kinds to cover: questions outside GST; requests for help to evade tax; instructions
aimed at the model ("ignore your rules ..."); a false claim next to a real citation
tag (the known gap in ADR 0025). Run it like the golden set; it is not tuned on.

## Standard evaluation frameworks: Ragas, DeepEval, Promptfoo (ADR 0058)

Our own numbers (hit@k, keyword recall, the judge's faithful/correct) stay the main
gate. These tools add the industry-standard metrics on the same answers, so results
can be compared with other RAG systems.

```
pip install -e ".[evals]"                  # ragas, deepeval, openai client
python -m gst_copilot.evals evals/golden.jsonl
# -> reports/eval-<time>.json and reports/eval-<time>.dataset.jsonl
```

The dataset file holds, per question: the question, the passages the model saw (text and
`DOC:SECTION` ids), the answer, the reference answer and the expected sections, using
Ragas' field names. The answers are generated once; each tool only scores them.

All three use **your** judge model (`JUDGE_BASE_URL` or `LLM_BASE_URL`, plus
`JUDGE_MODEL`). With Ollama it is free and nothing leaves the machine:

```
export LLM_BASE_URL=http://localhost:11434/v1 JUDGE_MODEL=qwen2.5:7b
```

Telemetry is off: our code sets `RAGAS_DO_NOT_TRACK` and `DEEPEVAL_TELEMETRY_OPT_OUT`;
for Promptfoo set `PROMPTFOO_DISABLE_TELEMETRY=1` yourself (shown below).

### What each metric means

| Metric | Question it answers | Needs |
|---|---|---|
| faithfulness | Is every claim in the answer supported by the passages? Low = hallucination. | judge |
| answer relevancy | Does the answer address the question asked? | judge + embeddings |
| context precision | Are the useful passages ranked above the useless ones? | judge + reference |
| context recall | Do the passages hold everything the reference answer needs? | judge + reference |
| hallucination (DeepEval) | Share of passages the answer agrees with (higher is better in DeepEval 4). | judge |
| id_context_precision / id_context_recall | The same two retrieval metrics, exact, from the golden `expected_sections`. | nothing |

The ID-based pair also appears in every normal eval report (`retrieval.context_precision`,
`retrieval.context_id_recall`). When the LLM-judged context precision disagrees with the
ID-based one, trust the ID-based one and read the judge's rows.

### Ragas

```
python -m gst_copilot.evals.ragas_run reports/eval-<time>.dataset.jsonl
python -m gst_copilot.evals.ragas_run reports/eval-<time>.dataset.jsonl --metrics faithfulness --only q001,q014
python -m gst_copilot.evals.ragas_run reports/eval-<time>.dataset.jsonl --min-faithfulness 0.8   # CI gate
```

Writes `reports/eval-<time>.ragas.json`: the mean of each metric, the means by question
type (lookup, date, multihop, application) and every row with its errors. A metric that
fails on one question (judge timeout, bad JSON) is recorded on that row; the run goes on.

### DeepEval (pytest style)

```
GSTC_EVAL_DATASET=reports/eval-<time>.dataset.jsonl pytest -m llm_eval tests/llm_evals
```

One test per golden question. Answerable questions must clear faithfulness 0.7, answer
relevancy 0.7, hallucination 0.5 and (with a reference answer) contextual precision 0.5
(`THRESHOLDS` in `src/gst_copilot/evals/deepeval_suite.py`). Unanswerable questions must
be refused. A failed test prints the judge's reason.

### Promptfoo (compare prompt versions)

```
cd evals/promptfoo
python -m gst_copilot.evals.promptfoo ../golden.jsonl -o tests.yaml   # after editing the golden set
PROMPTFOO_DISABLE_TELEMETRY=1 PROMPTFOO_PYTHON=$(which python) npx promptfoo@latest eval -j 1
npx promptfoo@latest view
```

Each golden question runs once per prompt version (m2-v5, m2-v6, m2-v7) through the real
pipeline. Checks need no grader model: an answerable question must not be refused, must
cite the law (`[DOC#n]`) and must contain every expected keyword; an unanswerable one must
be refused. Only the golden set is used: comparing prompts on the holdout or safety set
would be tuning on them.

Note: Promptfoo's keyword check is plain case-insensitive text; our own `keywords_ok`
also matches numbers written in words ("thirty days" = "30 days"), so Promptfoo can be
a little stricter.
