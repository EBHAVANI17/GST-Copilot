# Tracing answers with Arize Phoenix or Langfuse (ADR 0059)

Every question the copilot answers can be sent as a **trace**: one timeline showing each
step, how long it took, what it found, how many tokens the model used, and whether it
failed. This is how you find out *why* an answer was slow, wrong or refused.

```
gst.ask      the whole answer   refused? partial? how many citations? errors?
├ embed      embedding model    how long the question took to embed
├ retrieve   law passages       which passages (CGST-ACT-2017#105 ...) and their scores
├ rerank     re-ordering        (when the reranker is on)
├ expand     section context    (when context expansion is on)
└ generate   the LLM            model, input/output tokens, time to first word, truncated?
```

Tracing is **off** until you configure it, and the app works the same either way. If
the trace backend is down, answers are unaffected (the error is only logged).

## Option A: Arize Phoenix on your own machine (free, nothing leaves it)

```
pip install -e ".[tracing]"
pip install arize-phoenix && phoenix serve          # or: docker compose --profile observability up
export TRACING_ENDPOINT=http://localhost:6006/v1/traces
uvicorn gst_copilot.api.main:app                     # or: python -m gst_copilot.evals evals/golden.jsonl
```

Open http://localhost:6006. To keep eval runs apart from live traffic, give them their own
Phoenix project:

```
OTEL_RESOURCE_ATTRIBUTES=openinference.project.name=gst-copilot-evals \
  python -m gst_copilot.evals evals/golden.jsonl
```

## Option B: Langfuse (cloud or self-hosted)

Create a project in Langfuse, copy its keys, and set:

```
pip install -e ".[tracing]"
export LANGFUSE_PUBLIC_KEY=pk-lf-...
export LANGFUSE_SECRET_KEY=sk-lf-...
export LANGFUSE_HOST=https://cloud.langfuse.com      # or your own Langfuse URL
```

The app sends the same OpenTelemetry traces to Langfuse's OTLP endpoint
(`<host>/api/public/otel/v1/traces`) with the keys as Basic auth. Put the keys in the
environment (Render: Environment tab), never in the code.

## Privacy: what is sent

By default traces carry **numbers and ids only**: timings, token counts, model name,
passage ids and scores, question *length*, refused/partial/cited flags. They do **not**
carry the question, the answer or the law passage text, because questions name clients
and amounts and a hosted Langfuse is outside the firm.

`TRACING_CAPTURE_CONTENT=true` adds the text (clipped to 4,000 characters). Use it with
a local Phoenix, or with test data, not with real client questions in a hosted tool.

## Reading a trace

| You see | It usually means |
|---|---|
| `retrieve` long | The database or the keyword search is slow; check indexes. |
| `rerank` long | The cross-encoder runs on CPU; lower RERANK_CANDIDATES. |
| `generate` long, `gst.first_token_ms` short | The model writes a long answer; check LLM_MAX_TOKENS. |
| `gst.first_token_ms` long | The model server is cold or overloaded. |
| `gst.refused = true`, good passages in `retrieve` | Generation's fault: the prompt or model. |
| `gst.refused = true`, wrong passages | Retrieval's fault: glossary, chunking, embeddings. |
| `gst.invalid_citations > 0` | The model cited a passage it was not shown. |
| status ERROR, `gst.error_type = LLMError` | The model server failed or timed out. |
| `gst.cancelled = true` | The user closed the page mid-answer (not an error). |

Settings: `TRACING_ENDPOINT`, `TRACING_HEADERS` (`Name=value,Name2=value2`),
`TRACING_CAPTURE_CONTENT`, `TRACING_SERVICE_NAME`, `LANGFUSE_PUBLIC_KEY`,
`LANGFUSE_SECRET_KEY`, `LANGFUSE_HOST`.
