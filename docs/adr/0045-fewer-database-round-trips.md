# 45. Fewer database round trips, and keeping the free instance awake

Date: 2026-12-24
Status: Accepted

## Context

Measured on the live free deployment (Render + Neon):
- The first request after a pause took 32 s, because Render's free plan sleeps after 15
  minutes idle.
- A failed sign-in (one query plus a password check) took 1.4 to 1.7 s while awake.
- The readiness check's database ping timed out after 2 s every time.

The setup guide puts Neon in Singapore, but `render.yaml` names no region, so the app
runs in Oregon. Every query then costs a trip across the Pacific and back. Counted
locally:
- The dashboard needed 18 round trips.
- Every other page needed 4 to 7.
- On every request, two of those only identified the user (user, then firm), and one
  was SQLAlchemy's pre-ping.

## Decision

- **Identify the user in one query**: user and firm with a join.
- **Dashboard in 7 queries instead of 16**. Task counts by status, overdue and due-soon
  come in one grouped query with `FILTER`. Clients, seats and notices come from one
  query of scalar subqueries. The team's open, overdue and recently done counts come in
  one grouped query. Each member's client count is a correlated subquery on the member
  list. A test checks the figures against a plain recount of the task and notice lists;
  it passes on both the old and the new code.
- **Check a pooled connection only after it sat idle** (`DB_PING_IDLE_SECONDS`, default
  30, 0 means always). A pool `checkout` event pings a connection unused for that long
  and raises `DisconnectionError` if it is dead, so the pool connects again, as
  pre-ping does. A test kills a pooled connection on the server and checks it is
  replaced. Without the hook the same test fails with "connection is closed".
- **Password hashing in a worker thread** (`hash_password_async`,
  `verify_password_async`). scrypt takes tens of milliseconds of CPU, far more on a 0.1
  CPU instance, and in the event loop it held up every other request meanwhile.
- **Keep-awake workflow**: during Indian office hours (07:30 to 20:20 IST, Monday to
  Saturday) a scheduled GitHub workflow calls `/health` every 10 minutes. It runs only
  when the repository variable `APP_URL` is set. `/health` does not touch the
  database, so Neon's free compute hours are not used.

## Result

Round trips per request, counted locally:

| Request | Before | After |
|---|---|---|
| Dashboard | 18 | 8 |
| /auth/me, /tasks, /filings | 5 | 3 |
| /clients, /org/users | 7 | 5 |

## Consequences

- The biggest remaining cost is the region mismatch, which needs a new Render service
  in Singapore (see the hosting guide). That is an account action, not a code change.
- A connection killed within 30 seconds of its last use is not caught by the idle
  check, and that request fails once. Neon closes connections only when its compute
  sleeps after 5 minutes idle, so this should not happen in practice.
