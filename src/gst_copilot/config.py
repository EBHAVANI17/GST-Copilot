"""Application settings.

All configuration comes from environment variables (or a local .env file),
never from values hard-coded in the code. This is the "config" rule of the
twelve-factor app: the same Docker image runs in dev, CI and production,
and only the environment changes.
"""

from functools import lru_cache
from typing import Literal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def _asyncpg_url(url: str) -> str:
    """Accept the Postgres URL as hosting dashboards print it.

    postgres:// and postgresql:// get the asyncpg driver; libpq's sslmode=... becomes
    asyncpg's ssl=...; channel_binding (Neon) is dropped, as asyncpg does not take it.
    """
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            url = "postgresql+asyncpg://" + url[len(prefix) :]
    if not url.startswith("postgresql+asyncpg://"):
        return url
    parts = urlsplit(url)
    query = []
    for key, value in parse_qsl(parts.query, keep_blank_values=True):
        if key == "sslmode":
            query.append(("ssl", value))
        elif key != "channel_binding":
            query.append((key, value))
    return urlunsplit(parts._replace(query=urlencode(query)))


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: Literal["local", "ci", "staging", "production"] = "local"
    log_level: str = "INFO"

    # Hosting dashboards (Render, Neon, Supabase) give "postgres://...?sslmode=require";
    # that form is accepted and turned into the asyncpg form (see _asyncpg_url).
    database_url: str = "postgresql+asyncpg://gst:gst@localhost:5432/gst_copilot"
    # Empty: run without Redis (free hosting). Rate limits then count in memory, the
    # readiness check skips Redis, and the background worker cannot run.
    redis_url: str = "redis://localhost:6379/0"

    @field_validator("database_url")
    @classmethod
    def _normalise_database_url(cls, v: str) -> str:
        return _asyncpg_url(v.strip())

    # Database connection pool settings (M6, ADR 0029)
    db_pool_size: int = 10
    db_max_overflow: int = 10
    db_pool_timeout: float = 30.0
    # Check a pooled connection before use only after it sat idle this long (0 = always).
    db_ping_idle_seconds: float = 30.0

    # CORS origins for web clients and sidecars (M6, ADR 0029)
    cors_origins: list[str] = ["*"]

    # How long a readiness check may wait on a dependency before reporting it down.
    dependency_timeout_seconds: float = 2.0

    # --- Multi-user firm workspace (M7, ADR 0030) ---
    # Signs login tokens. MUST be set to a long random value outside local dev:
    # python -c "import secrets; print(secrets.token_urlsafe(48))"
    secret_key: str = "dev-insecure-change-me"  # noqa: S105 (refused in staging/production)
    # True: every tool endpoint (/ask, /reconcile, /check-invoice...) needs a signed-in
    # user. False keeps the old anonymous single-user mode (tests, local demos).
    auth_required: bool = True
    access_token_ttl_minutes: int = 12 * 60
    # Anyone may create a new firm account at POST /auth/signup. Turn off for a
    # private deployment and create firms with `python -m gst_copilot.workspace`.
    allow_signup: bool = True
    # Seats (active users) a new firm gets. 0 = unlimited.
    default_seat_limit: int = 25
    # Wrong passwords allowed per email before login is locked for a while.
    login_max_failures: int = 10
    login_lockout_minutes: int = 15
    # --- Filing through a GST Suvidha Provider (ADR 0039) ---
    # "off": the firm downloads the GSTR-1 JSON and uploads it on the portal itself.
    # "sandbox": a practice run of the OTP, upload and EVC steps; nothing reaches GSTN.
    # A provider name turns on live filing once its adapter and keys are configured.
    gsp_mode: str = "off"
    # --- Security hardening (M10, ADR 0034) ---
    # Session cookie flags. None: Secure in staging/production, not on local http.
    cookie_secure: bool | None = None
    # Requests per minute. Sign-in endpoints are counted per client IP; the rest per user
    # (or per IP when anonymous). Redis (REDIS_URL) shares counts across API processes;
    # without it each process counts on its own.
    rate_limit_enabled: bool = True
    rate_limit_auth_per_minute: int = 10
    rate_limit_tools_per_minute: int = 30
    rate_limit_api_per_minute: int = 240
    # Read the client IP from X-Forwarded-For (only behind a proxy you control).
    trust_proxy_headers: bool = False
    # --- Data governance and platform admin (M11, ADR 0035) ---
    # Days to keep the activity trail and Ask Law logs; 0 keeps them forever. A firm can
    # choose a shorter period for its own data. Purged daily by the worker.
    retention_activity_days: int = 730
    retention_ask_log_days: int = 365
    # Comma-separated emails of the people who run this deployment. They get the
    # Platform tab (every firm, plans, seats). Outside local/ci they must have 2FA on.
    platform_admin_emails: str = ""
    # Lets a scheduler (Google Cloud Scheduler, cron, GitHub Actions) run the daily jobs
    # through POST /internal/jobs/{name} with "Authorization: Bearer <token>", where no
    # background worker runs. Empty: the endpoint is off (404).
    jobs_token: str = ""
    # --- Operations (M12, ADR 0036) ---
    # GET /metrics for Prometheus. With METRICS_TOKEN set, scrapers must send
    # "Authorization: Bearer <token>"; otherwise restrict /metrics at your proxy.
    metrics_enabled: bool = True
    metrics_token: str = ""
    # In staging and production /metrics without METRICS_TOKEN answers 404 (ADR 0053).
    # The interactive API docs (/docs, /openapi.json) are off there unless this is true.
    api_docs_enabled: bool = False
    # Where links in emails point, e.g. https://gst.example.in (no trailing slash).
    app_base_url: str = "http://localhost:8000"
    # "Sign in with Google / Microsoft" (ADR 0047). A provider shows on the sign-in page
    # when both its ID and secret are set. Redirect URI to register with the provider:
    # {APP_BASE_URL}/auth/sso/google/callback (or /microsoft/callback).
    google_client_id: str = ""
    google_client_secret: str = ""
    microsoft_client_id: str = ""
    microsoft_client_secret: str = ""
    # "common": work and personal Microsoft accounts; "organizations": work only;
    # or one tenant ID to allow only your own Microsoft 365 organisation.
    microsoft_tenant: str = "common"

    # --- Email (M7.1): invites, password reset, due-date reminders ---
    # "none": no email (admins share one-time passwords). "console": print emails to the
    # log (local dev). "smtp": send through SMTP_* below. "memory": tests only.
    email_backend: Literal["none", "console", "smtp", "memory"] = "none"
    email_from: str = "GST Copilot <no-reply@localhost>"
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_starttls: bool = True
    invite_link_hours: int = 72
    reset_link_minutes: int = 60
    # Daily reminder: tasks due within this many days, plus everything overdue.
    reminder_days_ahead: int = 3

    # --- Embeddings (M1) ---
    # "fastembed" runs a small open model locally on CPU (downloaded on first use).
    # "fake" is a deterministic word-hashing embedder for tests and CI: no download.
    embedding_provider: Literal["fastembed", "fake"] = "fastembed"
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    # Must match the VECTOR(n) column in migration 0002. Changing it needs a new migration.
    embedding_dim: int = 384
    embedding_cache_dir: str | None = None

    # --- Chunking and retrieval ---
    # "section": one section/rule per chunk with a context header (M2, default).
    # "fixed": the M1 baseline of fixed-size windows, kept for comparison.
    chunking_strategy: Literal["section", "fixed"] = "section"
    chunk_size_chars: int = 1200
    chunk_overlap_chars: int = 200
    retrieval_top_k: int = 5
    # "vector": embeddings only (default). "hybrid": vector + keyword (full-text) search
    # merged with Reciprocal Rank Fusion. Hybrid lowered section_hit@5 (0.875 -> 0.75) on
    # the golden set, so it stays opt-in until a reranker is added (see ADR 0005).
    retrieval_mode: Literal["hybrid", "vector"] = "vector"
    # Where vector search runs (ADR 0062). "pgvector": in Postgres (default). "qdrant":
    # a Qdrant index kept in step with Postgres; keyword search stays in Postgres.
    vector_store: Literal["pgvector", "qdrant"] = "pgvector"
    qdrant_url: str = ""  # e.g. http://qdrant:6333 or a Qdrant Cloud URL
    qdrant_api_key: str = ""
    qdrant_path: str = ""  # embedded Qdrant in a local folder (no server); empty + no URL = memory
    qdrant_collection: str = "gst_chunks"
    # How many candidates each search returns before fusion.
    retrieval_candidates: int = 30
    # RRF constant: score = sum of 1 / (rrf_k + rank). 60 is the usual default.
    rrf_k: int = 60
    # Reranker (M2): re-score candidates with a cross-encoder, then keep the top k.
    # "none" = off, "cross-encoder" = a fastembed model (downloads on first use),
    # "fake" = word overlap, for tests and CI.
    # Default on: it raised section_hit@1 from 0.375 to 0.875 on the golden set (ADR 0006).
    reranker: Literal["none", "cross-encoder", "fake"] = "cross-encoder"
    # Small and fast (80 MB). Stronger, slower: BAAI/bge-reranker-base (1 GB).
    reranker_model: str = "Xenova/ms-marco-MiniLM-L-6-v2"
    # Candidates per search list given to the reranker (hybrid: up to 2x this).
    # 10 (was 20): rerank p50 1881 -> 850 ms, same section_hit@5 (ADR 0017).
    rerank_candidates: int = 10
    # "glossary": add the law's wording to everyday terms in the question before
    # searching ("ITC" -> "ITC (input tax credit)"), see rag/glossary.py.
    # Default on: section_hit@5 0.68 -> 0.76 on golden v2 (ADR 0011).
    query_expansion: Literal["none", "glossary"] = "glossary"
    # What the LLM sees. "none": the top-k ranked pieces. "section": the sections of
    # those pieces, whole and in order (small-to-big), up to context_max_chars.
    # Default "section": context_recall 0.662 -> 0.938 on the golden set (ADR 0008).
    context_expansion: Literal["none", "section"] = "section"
    # ~2,200 tokens: leaves room for rules + answer in Ollama's default 4,096 window.
    context_max_chars: int = 8000

    # --- Startup ---
    # Load embedder, reranker and LLM in the background when the API starts (M3).
    warmup_enabled: bool = True

    # --- Observability (M3) ---
    # Store every /ask in the ask_logs table (question, passages, answer, timings).
    # Questions can contain personal or business details: see ADR 0012 on retention.
    ask_log_enabled: bool = True
    # Traces of each answer (ADR 0059), sent over OTLP/HTTP to Arize Phoenix, Langfuse or
    # any OpenTelemetry backend. Empty = off. Phoenix: http://localhost:6006/v1/traces
    tracing_endpoint: str = ""
    tracing_headers: str = ""  # "Name=value,Name2=value2" sent with every export
    # Question and answer text in traces. Off: they can name clients and amounts.
    tracing_capture_content: bool = False
    tracing_service_name: str = "gst-copilot"
    # Langfuse shortcut: with both keys (and no TRACING_ENDPOINT) traces go to
    # <langfuse_host>/api/public/otel/v1/traces with the keys as Basic auth.
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""
    langfuse_host: str = "https://cloud.langfuse.com"

    # --- Safety (M5, ADR 0025) ---
    # Longest question /ask accepts, after trimming spaces. Longer ones get 422: a
    # long question is more room for instructions aimed at the model, and more tokens.
    ask_max_question_chars: int = 1000

    # --- Voice: spoken questions and answers read aloud (ADR 0060) ---
    # "off": the browser's own speech recognition (if it has one); "openai": an
    # OpenAI-compatible /audio/transcriptions server (OpenAI, Groq, Speaches...);
    # "local": faster-whisper in this process (pip install ".[voice]").
    stt_provider: Literal["off", "openai", "local"] = "off"
    stt_base_url: str = ""  # empty = the LLM server's URL
    stt_api_key: str = ""
    # OpenAI: whisper-1. Groq: whisper-large-v3-turbo. local: small.en, base.en, ...
    stt_model: str = "whisper-1"
    stt_language: str = "en"  # empty = let Whisper detect (e.g. for Hindi questions)
    stt_timeout_seconds: float = 60.0
    stt_max_seconds: int = 60  # the page stops recording after this long
    # "browser": the page reads answers aloud with the device's voices (free, offline);
    # "openai": an OpenAI-compatible /audio/speech server (OpenAI tts-1, Kokoro-FastAPI).
    tts_provider: Literal["browser", "openai"] = "browser"
    tts_base_url: str = ""
    tts_api_key: str = ""
    tts_model: str = "tts-1"
    tts_voice: str = "alloy"
    # Language for browser recognition and voices: Indian English by default.
    voice_locale: str = "en-IN"

    # --- Sorting scanned documents by type with CLIP (ADR 0061) ---
    # "clip" downloads fastembed's CLIP ViT-B/32 (about 600 MB, from Hugging Face) on
    # first use; needs about 1 GB of RAM, so leave "off" on a 512 MB free host.
    doc_classifier: Literal["off", "clip"] = "off"
    doc_classifier_model: str = "Qdrant/clip-ViT-B-32"
    doc_classifier_min_confidence: float = 0.45  # below this the answer is "Unsure"
    doc_classifier_cache_dir: str = ""  # empty = fastembed's default cache

    # --- Quality of real answers (ADR 0063; python -m gst_copilot.evals.online) ---
    quality_min_answers: int = 20  # no verdict on less traffic than this
    quality_min_votes: int = 10
    quality_low_evidence_score: float = 0.5  # best passage below this = weak evidence
    quality_max_refusal_rate: float = 0.35
    quality_max_invalid_citation_rate: float = 0.02
    quality_max_uncited_rate: float = 0.05
    quality_max_weak_evidence_rate: float = 0.25
    quality_max_not_helpful_rate: float = 0.25
    quality_max_truncation_rate: float = 0.05
    quality_max_p95_first_token_ms: float = 8000

    # --- ITC reconciliation (M4, ADR 0019) ---
    # Differences up to this many rupees (taxable value or total tax) are rounding,
    # not mismatches.
    recon_tolerance_rupees: float = 1.0

    # --- Document requests (ADR 0067) ---
    # Files clients send are kept in the database. Neon's free plan holds 0.5 GB in
    # all, so each firm's total is capped; raise it on a bigger database.
    client_documents_max_mb: int = 400

    # --- LLM (any OpenAI-compatible API: Ollama, OpenAI, Groq, OpenRouter...) ---
    # Leave llm_base_url empty to run in retrieval-only mode (no generation).
    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_model: str = ""
    llm_timeout_seconds: float = 60.0
    # Hard cap on answer length. Stops runaway answers (one m1-v1 answer ran to
    # 2,500 characters and dominated p95 latency). Truncated answers are flagged.
    llm_max_tokens: int = 512
    # > 0 discourages repeating the same words (0 = off). Legal answers repeat terms
    # like "input tax credit" legitimately, so keep it small if you use it.
    llm_frequency_penalty: float = 0.0
    # Price per million tokens, copied from the provider's official pricing page, for
    # cost estimates in evals and the usage report (observe/cost.py). 0 = local model:
    # no per-token bill (the cost is the hardware and electricity instead).
    llm_price_input_per_mtok: float = 0.0
    llm_price_output_per_mtok: float = 0.0
    llm_price_currency: str = "USD"
    # --- LLM judge for evaluation (offline; see evals/judge.py, ADR 0014) ---
    # Empty base URL / key = use the same server as the answering LLM.
    judge_base_url: str = ""
    judge_api_key: str = ""
    judge_model: str = "qwen2.5:7b"
    judge_timeout_seconds: float = 300.0
    # Which prompt in rag/prompt.py PROMPTS to use. m2-v7 won the ablation.
    prompt_version: Literal["m1-v1", "m2-v2", "m2-v3", "m2-v4", "m2-v5", "m2-v6", "m2-v7"] = "m2-v7"

    @property
    def is_deployed(self) -> bool:
        """Staging or production: closed-by-default settings apply (ADR 0053)."""
        return self.app_env in ("staging", "production")

    @property
    def chunker_version(self) -> str:
        """Stored with each document; a change triggers re-chunking on the next ingest."""
        from gst_copilot.ingest.structure import STRUCTURE_VERSION

        version = STRUCTURE_VERSION if self.chunking_strategy == "section" else "v1"
        return (
            f"{self.chunking_strategy}-{version}-{self.chunk_size_chars}-{self.chunk_overlap_chars}"
        )


@lru_cache
def get_settings() -> Settings:
    """One Settings object per process, created on first use."""
    return Settings()
