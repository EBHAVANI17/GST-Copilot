# ADR 0059: Traces of every answer for Langfuse and Arize Phoenix

Status: accepted (v0.54.0)

## Context

`ask_logs` (M3) stores each answer with its stage timings, and `python -m
gst_copilot.observe` summarises them. That answers "how are we doing this week?" but not
"why was this one answer slow or wrong?": there was no per-request timeline, no view of
which passages each step saw, and nothing a standard LLM observability tool could read.

## Decision

1. **OpenTelemetry, exported over OTLP/HTTP.** One standard; Phoenix, Langfuse and most
   other backends accept it. Off unless `TRACING_ENDPOINT` or the Langfuse keys are set;
   the SDK is an optional extra (`.[tracing]`). The app uses its own TracerProvider, not
   the global one, so nothing else in the process is affected.
2. **One trace per answer: `gst.ask` with children embed, retrieve, rerank, expand,
   generate.** The spans are written when the answer finishes or fails, from the times
   the pipeline already measures. Spans held open across `yield` in an async generator
   break when the client disconnects (the context is reset in another task), so
   building the trace afterwards keeps the streaming and normal paths identical and safe.
   Children are laid end to end from the measured durations (at least 1 microsecond
   each, so backends list them in order).
3. **Both attribute conventions.** OpenTelemetry GenAI (`gen_ai.usage.input_tokens`, ...)
   and OpenInference (`openinference.span.kind`, `llm.token_count.*`,
   `retrieval.documents.N.document.id/score`), so Phoenix shows the LLM and retriever
   views and Langfuse shows generations with token usage.
4. **Failures and cancellations.** An exception marks the root ERROR with the exception
   event; the stages that finished are still shown. A user closing the page mid-answer
   is `gst.cancelled`, not an error. A caller that stops reading right after the final
   event is a success: the trace is written before that event is handed over (found when
   eval runs showed up in Phoenix as unfinished).
5. **Privacy by default.** No question, answer or passage text unless
   `TRACING_CAPTURE_CONTENT=true`; only lengths, ids, scores, counts and flags.
6. **Never breaks answering.** Every tracing error is logged and swallowed.
7. **Local viewer.** `docker compose --profile observability up` adds Phoenix; the API
   image in compose is built with `EXTRAS=tracing`. The Render image is unchanged.

## Verification

- Unit tests with an in-memory exporter: span tree, parentage, ordering, durations,
  token attributes, privacy default, content capture, error and cancellation, a broken
  exporter, Langfuse endpoint and auth header.
- End to end: a golden-set eval run exported to a real Arize Phoenix 23 server; Phoenix
  stored 34 traces (170 spans), recognised LLM, RETRIEVER, EMBEDDING and CHAIN spans and
  read token counts, all with status OK.
- Langfuse was not reachable from the build environment; its path is the same OTLP
  exporter with a different URL and a Basic auth header, covered by a unit test.

## Consequences

- One small batch export per answer when on; nothing when off.
- Stage start times are reconstructed, so tiny gaps between stages are not shown.
- Judge calls in evals are not traced (they are not part of answering).
