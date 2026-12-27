# Backend audit, plan, design and engineering plan (December 2026)

Scope: everything behind the screens: the API, database, sign-in, email, daily jobs,
logging and the live deployment on Render. Checked by reading the code, running the
test suites, and read-only requests to the live site (version 0.42.0 at the time).

## 1. What is solid

| Area | Evidence |
| --- | --- |
| Firm data isolation | Every lookup by ID in the firm APIs checks `org_id` and answers 404 for another firm's IDs (clients, filings, notices, tasks, rates, users, tickets, notes). Staff client scope is also checked. |
| Sign-in | Passwords hashed off the event loop; lockout after wrong passwords; two-factor with recovery codes; Google and Microsoft sign-in; sessions expire (12 h) and are revoked by `token_version` (password change, sign out everywhere, deactivation). |
| CSRF | Cookie sessions need the `X-CSRF-Token` header on writes. |
| Rate limits | On by default, per user or per IP; Render's proxy address is handled (`TRUST_PROXY_HEADERS=true` in render.yaml). |
| Uploads | Size limits on notices (10 MB) and sales registers (5 MB). |
| Data rights | Firm export, user erasure, firm deletion, retention purge. |
| Operations | `/health`, `/ready`, request IDs on every response and log line, JSON logs, error handler that hides internals. |
| Tests | 425 unit, 9 integration, 57 Postgres workspace, 14 browser tests; ruff and mypy clean. |

## 2. Gaps

Severity: **P0** fix now (security, live today), **P1** reliability and operations,
**P2** scale and product, **User** a setting only the owner can change.

| # | Sev | Gap | Evidence | Fix |
| --- | --- | --- | --- | --- |
| G1 | P0 | `/metrics` is readable by anyone on the live site | `GET /metrics` answered 200 without a token; `METRICS_TOKEN` is unset, and an unset token means open | In staging and production, no token means closed (404). Local and CI unchanged. |
| G2 | P0 | API docs are public in production | `GET /docs` and `/openapi.json` answered 200: a full map of every endpoint | Off in staging and production unless `API_DOCS_ENABLED=true`. |
| G3 | P0 | No Content-Security-Policy, HSTS or Permissions-Policy headers | Live response headers have only nosniff, frame options and referrer policy | Add them. The UI already loads nothing from other sites; move the one inline script in admin.html to a file. |
| G4 | P1 | Email is fire-and-forget | `send_email` tries once and only logs a failure. A failed invite, password reset or ticket reply is invisible and never retried | Email outbox: every email is recorded (to, subject, kind, status, attempts, error), failures are retried with back-off by a job, and the console gets an Email log with Retry. Bodies are kept only until sent, because they hold sign-in links. |
| G5 | P1 | Daily jobs leave no record and are not safe to re-run | No run history; re-running the GitHub workflow emails every reminder twice; System status can only say whether `JOBS_TOKEN` is set | `job_runs` table; reminders run once a day (a second call the same day is skipped unless forced); System status shows each job's last run. |
| G6 | P1 | Server errors are only in Render's logs | Render free plan keeps logs briefly and the console cannot see them | Record each unhandled error (route, error type, request ID, firm, user; no request body) and show recent errors on System status. Purge after 30 days. |
| G7 | P2 | No email verification on open sign-up | Anyone can create a firm under an address they do not own | Verify the owner's email after sign-up (link), banner until verified. Next round. |
| G8 | P2 | Overview loads every user and firm into memory | `platform_overview` reads whole tables | Fine to about 10,000 users; move counts into SQL when that is near. |
| G9 | P2 | Support tickets cannot carry attachments | No file field | Needs object storage (Render free disk is wiped on deploy). Later. |
| G10 | P2 | People cannot see their active sessions | Only "sign out everywhere" | Session list per device. Later. |
| U1 | User | Daily jobs do not run on the live site | `POST /internal/jobs/due-reminders` answered 404: `JOBS_TOKEN` is unset | Set `JOBS_TOKEN` on Render and as a GitHub secret, and `APP_URL` as a GitHub variable. |
| U2 | User | Email, platform admins, sign-up and SSO settings | See System status in the console | As listed there. |
| B1 | Blocked | Law library refresh and answer model upgrade | Needs sources and keys | Unchanged. |

## Status

G1 to G6 are done (version 0.48.0, ADR 0053). While testing G6 a pre-existing bug was
found and fixed: every 500 response reported its request ID as "-".

G7 and G10 are done (version 0.49.0, ADR 0054): email verification on sign-up, and a
list of signed-in devices that can be signed out one by one.

G8 and G9 are done (version 0.50.0, ADR 0055): the console Overview counts in SQL,
and files on support tickets. Attachments are kept in Postgres rather than object
storage: the free plan has no persistent disk, and the size limits keep the total
small. Every gap in this audit is now closed; U1, U2 and B1 still need the owner.

## 3. Plan

1. **This round (P0 and P1):** G1, G2, G3, then G4, G5, G6. One commit for the security
   headers and closed endpoints, one for the outbox, job runs and error log.
2. **Next round:** G7 email verification, then G10 sessions.
3. **When needed:** G8 SQL counts, G9 attachments with object storage.

## 4. System design

```
Browser (workspace, admin console)
   |  HTTPS, cookie session + CSRF header
   v
FastAPI app (one Render web service)
   |-- middleware: request ID, rate limit, security headers (CSP, HSTS, ...)
   |-- firm APIs ----------------------------+
   |-- platform APIs (console) --------------+--> Postgres (Neon)
   |-- mailer --> email_outbox --> SMTP      |      email_outbox
   |-- error handler --> error_events -------+      job_runs
   |-- /internal/jobs/* <-- GitHub Actions cron     error_events
        (due-reminders, retention-purge, email-retry)
```

**Email outbox (G4).** `send_email(to, subject, body, kind=, org_id=)` keeps its
signature for callers.

- It writes a row with status `queued`, tries SMTP once, then marks it `sent` or
  `failed` with the error and the next attempt time (back-off: 5, 15 and 60 minutes,
  then 6 hours; at most 5 attempts, then `gave_up`).
- `POST /internal/jobs/email-retry` and the console's Retry button resend due failures.
- After sending, the body is blanked; unsent bodies are blanked after 24 hours. Invite
  and reset links must not sit in the database.
- Writing the log never blocks or breaks sending: if the database write fails, the
  email is still sent and the failure is logged.

**Job runs (G5).**

- Each job call writes a `job_runs` row: job, run key, status `running`, `ok` or
  `failed`, start and end times, and a small result (counts).
- Due reminders use the date as the run key and skip when a successful run with that key
  exists; `?force=true` runs anyway.
- System status reports each job: never run, last run OK (and when), or last run failed.

**Error log (G6).**

- The global error handler writes an `error_events` row: time, request ID, method,
  route template (not the raw URL, which can hold IDs and queries), error type, the
  first 300 characters of the message, user and firm IDs.
- It uses its own short session, so a broken request session cannot stop the write.
- System status shows the last 24 hours, grouped by route and error type.
- Retention purge removes rows older than 30 days.

**Headers (G3).**

- `Content-Security-Policy: default-src 'self'; script-src 'self'; style-src 'self'
  'unsafe-inline'; img-src 'self' data: blob:; font-src 'self'; connect-src 'self';
  object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'`.
  Inline styles stay allowed because the UI sets style attributes; scripts do not.
- HSTS (one year) in staging and production.
- `Permissions-Policy: camera=(), microphone=(), geolocation=()`.
- `Cross-Origin-Opener-Policy: same-origin`.
- Swagger pages (local only) are left without CSP.

## 5. Engineering plan

| Step | Change | Migration | Tests |
| --- | --- | --- | --- |
| 1 | Close `/metrics` and API docs in staging and production; System status wording | none | metrics and docs closed in production, open locally |
| 2 | Security headers; admin theme script moved to `admin-theme.js` | none | headers on UI and API responses; browser tests fail on any CSP violation |
| 3 | `email_outbox` and mailer changes; `email-retry` job; console Email log with Retry | 0022 | sent, failed then retried, gave up, bodies blanked, platform-only access |
| 4 | `job_runs`; reminders once a day; job status on System status | 0022 | second call skipped, force runs, failure recorded |
| 5 | `error_events` from the error handler; recent errors on System status; purge | 0022 | a forced 500 is recorded with route template and request ID |
| 6 | Daily jobs workflow calls `email-retry` | none | n/a |
| 7 | Docs: ADR 0053, free-hosting notes, version 0.48.0 | n/a | full suite, Postgres, integration, browser, migration down and up |

Rollout: all on PR #59. After it merges, Render deploys and runs migration 0022. The
owner then sets `JOBS_TOKEN` (U1), and optionally `METRICS_TOKEN` to read metrics.
