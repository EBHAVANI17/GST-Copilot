# Monitoring answer quality in production (ADR 0063)

Three layers, from fastest to slowest:

| Layer | What it answers | Where |
|---|---|---|
| Metrics and alerts | Is it up? Are answers failing, refused, slow, citing what they weren't given? | Prometheus + Grafana, `monitoring/` |
| Daily quality report | How did yesterday's real answers do, per prompt version? | `POST /internal/jobs/quality-report`, `python -m gst_copilot.evals.online` |
| Offline evals | Is a change safe to ship? | `python -m gst_copilot.evals` (golden, holdout, safety sets), Ragas, DeepEval, Promptfoo (ADR 0058) |

Failures found in production flow back: the quality report lists answers voted "not
helpful", refused, or with an invented citation as **golden-set candidates**. A person
checks each one and adds the right ones to `evals/golden.jsonl`, so they become
regression tests for the next change.

## Metrics (GET /metrics)

| Metric | Meaning |
|---|---|
| `gst_answers_total{mode, outcome}` | outcome: answered, partial, truncated, refused, error (model unavailable) |
| `gst_answer_invalid_citations_total` | citations to passages the model wasn't given (removed before users see them) |
| `gst_answer_stage_seconds{stage}` | histogram: embed, retrieve, rerank, expand, first_token, generate |
| `gst_llm_tokens_total{kind}` | prompt and completion tokens (what a paid model bills) |
| `gst_feedback_total{vote}` | helpful (up) and not helpful (down) |
| `http_requests_total`, `http_request_duration_seconds` | by route template and status |

No question or answer text is in metrics. Where deployed, `/metrics` needs `METRICS_TOKEN`.

## Prometheus, alerts and Grafana

```
docker compose --profile monitoring up -d     # Prometheus :9090, Grafana :3000
```

Grafana opens on the **GST Copilot** dashboard: refusal, invalid-citation, not-helpful
and model-failure rates; answers by outcome; time to first token (p50 and p95); p95 by
stage; tokens per minute; requests and 5xx by route.

Alerts (`monitoring/alerts.yml`):

| Alert | When | Severity |
|---|---|---|
| GstCopilotDown | metrics unreachable 5 min | page |
| GstCopilotServerErrors | over 5% of requests 5xx for 10 min | page |
| LanguageModelFailing | over 10% of questions get "model unavailable" for 10 min | page |
| HighRefusalRate | over 35% refused over an hour (20+ answers) | ticket |
| InventedCitations | over 2% invalid citations per answer (20+ answers) | ticket |
| SlowFirstToken | p95 time to first token over 8 s for 15 min | ticket |
| UsersFindAnswersUnhelpful | over 25% "not helpful" over 6 h (10+ votes) | ticket |

Quality alerts need some traffic first, so a quiet night doesn't page anyone. The rules
have their own tests (`monitoring/alerts_test.yml`, run in CI with `promtool`). Send
alerts on with Alertmanager (email, Slack, PagerDuty) as you would for any service.

On Render's free plan there's no Prometheus to scrape the app: use Grafana Cloud's free
tier (it can scrape a public URL with a bearer token), or rely on the daily quality
report below.

## Daily quality report

The daily GitHub workflow calls `POST /internal/jobs/quality-report` (with `JOBS_TOKEN`).
It reads the last 24 hours of the ask log and returns **aggregates only**:

- refusal, partial, truncation, uncited, invalid-citation, weak-evidence and not-helpful
  rates
- p50 and p95 latency per stage, and average tokens
- the same numbers per prompt version, to compare versions on real traffic

It checks each rate against its limit (`QUALITY_MAX_*` settings), and only once there are
`QUALITY_MIN_ANSWERS` answers. A breach notifies the platform admins in the app (the bell)
and shows as a warning in the workflow run.

For the full picture, including the golden-set candidates (these contain real questions,
so keep the file private):

```
python -m gst_copilot.evals.online --hours 168 --candidates --out reports
```

"Weak evidence" means the best passage scored under `QUALITY_LOW_EVIDENCE_SCORE` (0.5):
the answer may lean on the model's own knowledge rather than the law. Tune it on your
own corpus and model.
