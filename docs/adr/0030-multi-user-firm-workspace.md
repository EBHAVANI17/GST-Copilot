# 30. Multi-user firm workspace: accounts, roles, clients, tasks, audit

Date: 2026-12-11
Status: Accepted

## Context

Through M6, GST Copilot was a single-user tool: anyone who could reach the API could ask,
reconcile and check invoices, and nothing tied the work to a person or a taxpayer.
The target users are tax and accounting firms where many employees serve many
clients. They need to:

- give every employee their own account, any number of them, with different rights;
- keep one firm's clients and history invisible to every other firm;
- know who works on which client, what is due, and what is overdue;
- see who did what (law questions, reconciliations, invoice checks) for which client.

## Decision

### 1. Tenancy: organization = firm

New tables (migration 0006): `organizations`, `users`, `clients`, `compliance_tasks`,
`task_comments`, `activities`; `ask_logs` gains `org_id`, `user_id`, `client_id`.
Every workspace row carries `org_id` and every query filters on it. A resource of
another firm answers **404, never 403**, so ids cannot be probed.

### 2. Seats: "n users" per firm

`organizations.seat_limit` caps active users (`0` = unlimited; new firms get
`DEFAULT_SEAT_LIMIT`, default 25). Deactivated users free their seat. Adding over the
limit answers 402. The operator changes limits with
`python -m gst_copilot.workspace set-seats <slug> <n>`.

### 3. Roles (each includes the ones below)

| Role | Can |
|---|---|
| staff | use the GST tools; see all clients; work on their own tasks, pick up unassigned ones; edit contacts and notes of their own clients; see their own activity |
| manager | add, import, edit, archive clients; create, assign, delete tasks; generate the return calendar; mark returns done after review; see the whole firm's activity |
| admin | add (one by one or in bulk), deactivate, reset passwords and change roles of managers and staff |
| owner | everything, including admins/owners and firm details. A firm always keeps one active owner |

Staff cannot move a return task (GSTR-1/3B/9) to *done*: it goes to *review*, and a
manager closes it (maker-checker).

### 4. Authentication with the standard library only

- Passwords: `hashlib.scrypt` (n=2^14, r=8, p=1, 16-byte salt), parameters stored in the
  hash. Minimum 10 characters mixing letters with digits or symbols.
- Tokens: HMAC-SHA256 signed payload (`sub`, `org`, `ver`, `exp`), key `SECRET_KEY`,
  default lifetime 12 hours. `users.token_version` is part of the token: password
  change, role change, deactivation, password reset and "sign out everywhere" bump it
  and revoke every older token, without a token store.
- Login answers the same 401 for unknown email and wrong password and runs a dummy
  hash for unknown emails (no account enumeration). After `LOGIN_MAX_FAILURES` (10)
  wrong passwords the account locks for `LOGIN_LOCKOUT_MINUTES` (15).
- Admin-created users get a one-time password shown once; they must change it at
  first sign-in.
- The app refuses to start in `staging`/`production` with the default `SECRET_KEY`.

No new dependency (no PyJWT, no passlib): fewer packages to audit for a security-
sensitive path, and the formats are small enough to test exhaustively.

### 5. Tools stay stateless about invoices

`AUTH_REQUIRED=true` (default) makes `/ask`, `/ask/stream`, `/feedback`, `/reconcile`,
`/check-invoice` and `/check-invoice/upload` require a signed-in user. They accept an
optional `client_id` (checked against the caller's firm). The activity row records
only counts, invoice numbers and failed rule names, never invoice contents: ADR 0021's
promise that books are processed in memory and not stored still holds.
`AUTH_REQUIRED=false` keeps the old anonymous mode (local demos, the existing tests).

### 6. Compliance calendar

`POST /tasks/generate` creates, for each active client and tax period, GSTR-1 (11th),
GSTR-3B (20th) and ITC reconciliation (18th) tasks for monthly filers, QRMP GSTR-1 (13th)
and GSTR-3B (22nd) at quarter end for quarterly filers, and optionally GSTR-9
(31 December). A unique key (client, kind, period) makes it idempotent. Dates are
the standing statutory ones; the API and UI say that extensions by notification
must be checked.

## Consequences

- A firm can onboard its whole team and client book in minutes (bulk users, CSV import).
- Audit trail per client and per employee; managers see workload and overdue work.
- Existing deployments must set `SECRET_KEY` and create the first firm (sign-up page,
  or `python -m gst_copilot.workspace create-firm` with `ALLOW_SIGNUP=false`).
- API clients of the old anonymous endpoints must sign in, or the operator sets
  `AUTH_REQUIRED=false`.
- Tokens live in the browser's localStorage: the UI escapes all user-supplied text
  to keep XSS out. Moving to HttpOnly cookies plus CSRF tokens is a possible later step.
- Not done yet: email invitations and password-reset emails (no mail service), SSO,
  per-client access restrictions inside a firm, billing.
