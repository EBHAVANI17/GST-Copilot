#!/bin/sh
# Container entry point. Hosting platforms (Render, Railway, Fly, Koyeb) set $PORT;
# docker compose leaves it unset and gets 8000.
#   RUN_MIGRATIONS=true  apply database migrations before starting (for hosts that
#                        have no separate migration step, such as Render's free plan)
set -e
if [ "${RUN_MIGRATIONS:-false}" = "true" ]; then
  echo "start: applying database migrations"
  alembic upgrade head
fi
# One worker process: the embedding model is loaded once per process, and free plans
# have 512 MB of memory.
exec uvicorn gst_copilot.api.main:app --host 0.0.0.0 --port "${PORT:-8000}" \
  --workers "${WEB_CONCURRENCY:-1}"
