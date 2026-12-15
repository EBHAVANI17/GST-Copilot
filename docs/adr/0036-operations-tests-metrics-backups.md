# 36. Offline-safe tests, browser tests in CI, metrics and backups

Date: 2026-12-15
Status: Accepted

## Context

Before M12:

- Two API tests mocked retrieval, but still built the real embedder and reranker through
  FastAPI dependencies. They downloaded models from Hugging Face and failed without
  internet.
- The web UI (sign-in, 2FA, drafting returns) was only checked by hand.
- There was no way to watch the service in production.
- There was no tested backup procedure.

## Decision

- **Offline-safe tests:** tests that mock `ask` also override `get_embedder` and
  `get_reranker` with the fakes. `pytest -q` now needs no network.
- **Browser tests** (`tests/test_ui_browser.py`, marker `ui`, extra `.[ui]`):
  - Start a real uvicorn server against the CI Postgres and drive Chromium with
    Playwright.
  - Covered: sign-up, adding a client, drafting returns under it, turning on 2FA, and
    signing in again with a code.
  - They also assert that the session cookie is invisible to page scripts and that
    pages raise no errors.
  - Run in the CI integration job. Skipped by default locally.
- **Metrics** (`GET /metrics`, Prometheus text format, standard library only):
  - Requests by method, route template and status. Latency histogram by route. Build
    version and process start time.
  - Routes are labelled by template (`/clients/{client_id}`), and unmatched paths as
    `unmatched`, so attackers cannot create series.
  - `METRICS_TOKEN` requires a bearer token. `METRICS_ENABLED=false` turns it off.
  - Exempt from rate limits.
- **Backups:**
  - `scripts/backup.sh` writes a pg_dump custom-format file and checks it can be read
    back. Old dumps are pruned.
  - `scripts/restore.sh` replaces the target database in one transaction, then runs
    migrations. It refuses to run without `--yes`.
  - `docs/runbooks/backup-restore.md` covers schedule, off-site copies, single-firm
    recovery, monthly restore tests and alerts.
  - CI runs a backup and restore round trip on every pull request.

## Consequences

- CI takes about a minute longer (Chromium download and the browser tests).
- Metrics are per process. Prometheus sums them. Business metrics (returns drafted, tasks
  closed) stay in the activity trail rather than in Prometheus.
