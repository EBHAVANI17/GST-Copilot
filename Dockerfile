# Multi-stage build: dependencies are built in one stage and copied into a
# small final image, which then runs as a non-root user.

FROM python:3.12-slim AS builder
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /build
COPY pyproject.toml ./
COPY src ./src
# Optional extras, e.g. --build-arg EXTRAS=tracing (OpenTelemetry, ADR 0059).
ARG EXTRAS=""
RUN if [ -n "$EXTRAS" ]; then pip wheel --wheel-dir /wheels ".[$EXTRAS]"; \
    else pip wheel --wheel-dir /wheels .; fi

FROM python:3.12-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
RUN useradd --create-home --uid 10001 app
COPY --from=builder /wheels /wheels
RUN pip install /wheels/* && rm -rf /wheels
# Fail the build, rather than deploy a site with no pages, if the web UI is missing.
RUN python -c "import pathlib, gst_copilot; ui = pathlib.Path(gst_copilot.__file__).parent / 'ui'; \
missing = [f for f in ('index.html', 'landing.html', 'app.js', 'theme.css', 'img/photo-team-desk.jpg', 'fonts/inter-latin.woff2') if not (ui / f).is_file()]; \
assert not missing, f'web UI missing from the package: {missing}'"
COPY alembic.ini ./
COPY migrations ./migrations
COPY scripts/start.sh ./start.sh
RUN mkdir -p /home/app/.cache && chown -R app:app /home/app/.cache
USER app
# fastembed stores downloaded models here (a volume in docker-compose, so it downloads once).
ENV EMBEDDING_CACHE_DIR=/home/app/.cache/fastembed
# PREFETCH_MODELS=true downloads the embedding and reranker models into the image, so
# hosts that start containers on demand (Cloud Run) do not download them on every cold
# start. Adds about 250 MB to the image. Used by cloudbuild.yaml.
ARG PREFETCH_MODELS=false
RUN if [ "$PREFETCH_MODELS" = "true" ]; then python -c "\
from fastembed import TextEmbedding; \
from fastembed.rerank.cross_encoder import TextCrossEncoder; \
from gst_copilot.config import get_settings; \
s = get_settings(); \
TextEmbedding(model_name=s.embedding_model, cache_dir=s.embedding_cache_dir); \
TextCrossEncoder(model_name=s.reranker_model, cache_dir=s.embedding_cache_dir)"; fi
EXPOSE 8000
# The platform restarts the container if this fails repeatedly.
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
  CMD python -c "import os, urllib.request; urllib.request.urlopen(f\"http://localhost:{os.environ.get('PORT', '8000')}/health\", timeout=2)"
# Listens on $PORT when the host sets it (Render, Railway, Fly), else 8000.
CMD ["./start.sh"]
