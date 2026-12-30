# Running GST Copilot on free, open-source software only (ADR 0064)

GST Copilot itself is MIT-licensed, and every part it needs has a free, open-source
choice. Nothing here needs a paid API or a credit card. AWS Bedrock and Google Vertex AI
are paid, so they are not used.

## The parts and their licences

| Part | Open-source choice | Licence | Setting |
|---|---|---|---|
| App and API | GST Copilot | MIT | |
| Database and vector search | PostgreSQL + pgvector | PostgreSQL | default |
| Queue and cache | Valkey (open-source Redis fork) | BSD-3 | `docker compose` default |
| Embeddings | fastembed + BAAI/bge-small-en-v1.5 | Apache 2.0 / MIT | default |
| Reranker | ms-marco-MiniLM-L-6-v2 | Apache 2.0 | default |
| **Answering model** | **Qwen2.5-7B-Instruct** on Ollama or llama.cpp | Apache 2.0 / MIT | see below |
| Vector index (large corpus) | Qdrant | Apache 2.0 | `VECTOR_STORE=qdrant` |
| Speech to text | Whisper via faster-whisper or Speaches | MIT | `STT_PROVIDER=local` |
| Text to speech | Kokoro-82M via Kokoro-FastAPI | Apache 2.0 | `TTS_PROVIDER=openai` |
| Document sorting | CLIP ViT-B/32 via fastembed | MIT | `DOC_CLASSIFIER=clip` |
| Tracing | OpenTelemetry + Jaeger | Apache 2.0 | `--profile jaeger` |
| Metrics and alerts | Prometheus | Apache 2.0 | `--profile monitoring` |
| Dashboards | Grafana | AGPL-3.0 | `--profile monitoring` |
| Evaluation | Ragas, DeepEval, Promptfoo; judge = local Qwen | Apache 2.0 / MIT | `JUDGE_MODEL=qwen2.5:7b` |

**Free but not open source** (avoid these if open source is a requirement):
- **Llama** models use Meta's community licence, and **Gemma** uses Google's terms.
- **Arize Phoenix** is under the Elastic License 2.0. Use Jaeger, or Langfuse self-hosted (MIT core), instead.
- **Redis 7.4 and later** use RSAL/SSPL. Valkey is the open-source fork.
- The **browser's own speech recognition** (the voice default) sends audio to the browser maker; Chrome sends it to Google. For fully open speech, use Whisper.

## The answering model

The model is the one part people usually pay for. Run an open model on your own machine instead:

```
docker compose --profile llm up -d ollama ollama-pull   # pulls qwen2.5:7b once (~4.7 GB)
```

then in `.env`:

```
DOCKER_LLM_BASE_URL=http://ollama:11434/v1
LLM_MODEL=qwen2.5:7b
JUDGE_MODEL=qwen2.5:7b
```

| Model (all Apache 2.0) | RAM | Notes |
|---|---|---|
| qwen2.5:1.5b | about 2 GB | runs on a laptop; short, simpler answers |
| qwen2.5:7b | about 6 GB | the recommended default; also the eval judge |
| qwen2.5:14b | about 10 GB | better reasoning, slower on CPU |

Use the 7B (or larger) model as the evaluation judge: in our run the 1.5B judge
marked correct answers wrong (ADR 0064).

`OLLAMA_MODEL=qwen2.5:1.5b docker compose --profile llm up -d ollama ollama-pull` picks
another size. llama.cpp's `llama-server` (MIT) works the same way: it serves the same
OpenAI-compatible API, so only `LLM_BASE_URL` changes.

Answers stay on your machine: no question or client data goes to a model company.

## Free hosting

- **Your own computer or office server:** `docker compose up`, with any of the profiles
  above. Everything is open source.
- **The live demo** (Render free plan + Neon free Postgres): it runs everything except the
  answering model, because 512 MB of memory is too little for one. Without a model,
  Research shows the matching law sections with citations (search-only mode). To add
  written answers for free, point `LLM_BASE_URL` at an Ollama machine you run, or at a
  provider's free tier serving an open-weight model (for example Groq). The model is
  open; the provider's service is not.

## Checking it

`docs/adr/0064-free-and-open-source-stack.md` records an end-to-end run on
Qwen2.5-1.5B-Instruct served by llama.cpp, all on CPU with no paid service.
