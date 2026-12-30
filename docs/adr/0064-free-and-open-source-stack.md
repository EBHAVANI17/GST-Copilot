# ADR 0064: Free and open-source stack; no paid cloud model platforms

Status: accepted (v0.59.0)

## Context

The roadmap listed AWS Bedrock and Google Vertex AI. Both bill for every token and need
a payment card. The owner asked for free, open-source parts only.

GST Copilot already talks to any OpenAI-compatible server, so an open model run locally
needs no new code. A few parts we shipped point at software that is free but not open
source: Arize Phoenix (Elastic License 2.0) and Redis 7.4+ (RSAL/SSPL).

## Decision

- Do not add Bedrock or Vertex adapters.
- The recommended answering model is **Qwen2.5-7B-Instruct** (Apache 2.0), served by
  **Ollama** (MIT) or **llama.cpp** (MIT). `docker compose --profile llm` runs Ollama and
  pulls the model.
- Use **Valkey** (BSD-3, the open-source Redis fork) in docker compose and CI. Render's
  Key Value service is already Valkey.
- Add **Jaeger** (Apache 2.0) as the open-source trace viewer (`--profile jaeger`). Phoenix
  stays optional.
- `docs/free-and-open-source.md` lists every part with its licence, and names the parts
  that are free but not open source.

## Evidence

The whole sample golden set ran on CPU (4 cores), with no paid service:
- **Answering:** Qwen2.5-1.5B-Instruct (Q4_K_M GGUF, 1.1 GB) on llama-cpp-python's
  OpenAI-compatible server.
- **Search:** bge-small embeddings and the MiniLM reranker on pgvector.

Results:
- retrieval hit@1 1.0;
- keyword correctness 1.0;
- correct refusal 1.0, with 0 invalid citations;
- latency p50 10.8 s, with the first token at 9.0 s.

A human check of the four answers found all four correct.

The same 1.5B model was unreliable as a **judge**: it marked 2 of 3 correct answers
"incorrect", once claiming a different number than the passage gives. So the judge
defaults to `qwen2.5:7b`, and the docs say not to judge with a 1.5B model.

## Consequences

- No per-question bill. The cost is hardware: about 6 GB of RAM for the 7B model, or
  about 2 GB for the 1.5B.
- Render's free plan (512 MB) cannot hold a model, so the live demo stays in search-only
  mode unless pointed at a model server the owner runs.
- On CPU, the first token takes seconds; a GPU, or a smaller model, makes it faster.
