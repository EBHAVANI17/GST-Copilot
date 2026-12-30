# ADR 0063: Production monitoring and online evaluation

Status: accepted (v0.58.0)

## Context

Offline evals (ADR 0058) and traces (ADR 0059) check changes and explain single answers.
Nothing watched answer quality in production: whether the model is failing, refusing
more, inventing citations, getting slower, or annoying users, and failures in production
didn't flow back into the golden set.

## Decision

1. **Answer-quality metrics** in the existing Prometheus endpoint: answers by outcome
   (including model errors), invalid citations, per-stage latency histograms (with time
   to first token), tokens and votes. Small fixed label sets; no text.
2. **Alert rules with tests**: seven rules (service and answer quality) with `for:`
   windows and minimum-traffic guards, unit-tested with `promtool test rules` in CI.
3. **A Grafana dashboard**, provisioned from the repo, plus Prometheus and Grafana in a
   compose `monitoring` profile.
4. **Online evaluation without an LLM**: `evals/online.py` reads the ask log (which
   already records passages, scores, citations, timings, tokens, prompt version and the
   vote) and computes rates, latency percentiles and per-prompt-version slices, checked
   against limits only above a minimum sample size.
5. **Daily job** `POST /internal/jobs/quality-report` returns aggregates only; breaches
   notify the platform admins. The GitHub daily workflow runs it and warns.
6. **Closing the loop**: the CLI writes golden-set candidates (not helpful, refused,
   invented citation) for a person to review and add to `evals/golden.jsonl`.

An LLM judge on sampled production answers (faithfulness) was left out of the daily
job: it would send real client questions to a judge model and cost money every day. The
offline Ragas/DeepEval suites cover faithfulness; the candidates can be scored with them.

## Verification

- Unit tests: metrics after real `/ask/stream` calls (answered and model failure), votes;
  the report's rates, percentiles, per-version slices, limits, sample-size guard,
  candidates and Markdown; the job (auth, aggregates only, admin notified).
- `promtool test rules`: each alert fires when it should and stays quiet otherwise
  (including a quiet hour, and a healthy model while another one fails). A deliberately
  wrong expectation makes the tests fail.
- Live: the app answered through a stand-in OpenAI-compatible model; a real Prometheus
  3.5 scraped it; all 16 dashboard queries returned data; stopping the model put
  LanguageModelFailing and GstCopilotServerErrors into pending, and the stand-in's
  made-up citations put InventedCitations into pending.
- The report's SQL ran against Postgres through the CLI.
- Grafana itself was not run here; its dashboard queries were run against Prometheus.

## Consequences

- Thresholds are first guesses; tune them on real traffic.
- The free Render plan has no scraper; the daily report covers it until Prometheus or
  Grafana Cloud is added.
