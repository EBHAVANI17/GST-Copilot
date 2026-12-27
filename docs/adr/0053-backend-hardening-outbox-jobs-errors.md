# 53. Backend hardening: closed endpoints, security headers, email outbox, job runs, error log

Date: 2026-12-27
Status: Accepted

## Context

The backend audit (docs/audit/2026-12-backend-audit.md) found:

- `/metrics` and the interactive API docs were public on the live site.
- Responses had no Content-Security-Policy or HSTS.
- Email was fire-and-forget: one attempt, failures only in logs.
- Daily jobs left no record and sent reminders twice if re-run.
- Server errors were visible only in Render's short-lived logs.

A pre-existing bug also showed up while testing: every 500 response reported its request
ID as "-", because the error handler runs after the request middleware has reset it.

## Decision

1. **Closed by default where deployed** (`APP_ENV` staging or production):
   - `/metrics` without `METRICS_TOKEN` answers 404;
   - `/docs`, `/redoc` and `/openapi.json` are off unless `API_DOCS_ENABLED=true`.
2. **Headers on every response:**
   - Content-Security-Policy: scripts, fonts, images and requests only from this site;
     inline styles allowed; no frames. The local-only API docs are exempt.
   - Permissions-Policy and Cross-Origin-Opener-Policy.
   - HSTS where deployed.
   - The admin console's inline theme script became `admin-theme.js`. Browser tests fail
     on any CSP violation, and a unit test forbids inline scripts in the UI's HTML.
3. **Email outbox** (`email_outbox`, migration 0022):
   - `send_email` records every email, tries once, and marks it sent or failed.
   - A failure is retried after 5, 15 and 60 minutes, then 6 hours; after 5 attempts it
     is given up. Retries happen in `POST /internal/jobs/email-retry` (hourly in office
     hours from the keep-awake workflow, and daily) and from the console.
   - Bodies hold sign-in links, so a sent email's body is blanked at once and an unsent
     one's after a day.
   - Recording never blocks sending.
4. **Job runs** (`job_runs`):
   - Each job call is recorded with its result or error.
   - Due reminders run once per day: a second call is skipped unless `force=true`, and so
     is a call while a run started in the last 15 minutes is still going.
5. **Error events** (`error_events`):
   - The error handler records the route template, error type, first line of the
     message, request ID and the signed-in user and firm. It never records the raw URL
     or body.
   - The request ID now comes from the request itself, which fixes the "-" bug.
6. **Console:**
   - An Email log page (filters, search, Retry, Retry due now), with a sidebar count of
     failing email.
   - System status gains Background jobs and Recent errors sections, and checks for
     daily jobs (from recorded runs), email delivery and server errors.
7. **One database for these records:** they use a short session of their own, from the
   same database as the request (the middleware passes it on, so tests' databases work).
8. **Retention:** error events are kept 30 days; job runs and the email log 90 days.

## Consequences

- To read metrics on the live site, set `METRICS_TOKEN`.
- To use the API docs there, set `API_DOCS_ENABLED=true`.
- Hourly retries wake the Neon database for a few minutes each office hour.
- Email sent from a worker process outside a request uses the configured database,
  as before.
