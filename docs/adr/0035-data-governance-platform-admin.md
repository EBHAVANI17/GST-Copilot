# 35. Data retention, export, erasure and the platform console

Date: 2026-12-15
Status: Accepted

## Context

A firm's workspace holds personal data: employees' names and emails, client contacts,
and questions typed into Ask Law. India's Digital Personal Data Protection Act, 2023
expects data to be kept no longer than needed and erased on request, and firms need a
way to leave with their data. The people who run a deployment also need to manage
firms (plans, seats, suspension) without a database shell.

## Decision

- **Retention:**
  - `RETENTION_ACTIVITY_DAYS` (default 730) and `RETENTION_ASK_LOG_DAYS` (default 365)
    cap how long the activity trail and Ask Law logs are kept. 0 keeps them forever.
  - A firm's owner may choose a shorter period for its own rows
    (`organizations.retention_days`, at least 30 days).
  - The worker purges nightly. `python -m gst_copilot.workspace purge` does the same by
    hand.
  - Clients, tasks and comments are the firm's working records and are not purged.
- **Export:** `GET /org/export` (owner) returns one JSON file with the firm, its members,
  clients, client members, tasks, comments, rate list, activity and Ask Law history.
  Password hashes, 2FA secrets and recovery codes never leave the server. The export
  itself is logged.
- **Erasing a former member:** `POST /org/users/{id}/erase` (admin, same rank rules as
  other member changes).
  - Replaces the name and email, randomises the password, clears 2FA, and removes
    client memberships.
  - Their tasks, comments and activity stay with the firm, credited to "Former member
    #id".
  - Owners must be demoted first, and nobody can erase themselves.
- **Deleting the firm:** `POST /org/delete` (owner).
  - Needs the firm's name typed out, the owner's password, and a 2FA code when 2FA is
    on.
  - Deletes the organization row. Foreign keys cascade to every table, Ask Law logs
    included.
  - Immediate and permanent. The UI says to export first.
- **Platform console:**
  - `PLATFORM_ADMIN_EMAILS` names the operators. Outside local/ci they must also have
    2FA on.
  - `/platform/firms` and `/platform/stats` show counts per firm: members, clients, open
    tasks, last activity. They never show a firm's client data.
  - `PATCH /platform/firms/{id}` sets plan, seat limit and active state. Each change is
    written to that firm's own activity trail, so the firm sees what the platform did.
  - For anyone else, `/platform/*` answers 404.
- Migration 0010 adds `organizations.plan` and `retention_days`, and an index on
  `activities.created_at` for the purge.

## Consequences

- Retention is enforced in bulk, overnight, not row by row in real time. A row may live
  up to a day past its period.
- `plan` is a label for the operator. Billing integration is out of scope; seat limits
  remain the enforced control.
- Deleted firms cannot be restored except from a database backup (see the M12 backup
  runbook).
