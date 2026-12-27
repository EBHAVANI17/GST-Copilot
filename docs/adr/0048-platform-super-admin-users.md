# 48. Platform super admin: every user, and what can be done to them

Date: 2026-12-27
Status: Accepted

## Context

The Platform console (ADR 0035) listed firms with counts and let the platform owner set
plans, seats and a firm's status. To run the product, the owner also has to support
people: find a user in any firm, see whether they ever signed in, and unblock them.
Examples: locked out, lost phone, forgotten password, left the firm but still active.

## Decision

The Platform tab gets three views: **Firms**, **Users** and **Admin log**.

- `GET /platform/users`: every user of every firm.
  - Search by name, email or firm.
  - Filters: active, deactivated, locked out, never signed in, without two-factor.
  - Columns: role, sign-in methods, last sign-in.
  - It shows no client data. A firm's member count links to its users.
- Actions on any user except yourself (Manage):
  - change role;
  - deactivate or reactivate;
  - reset password (a one-time password, shown once);
  - unlock;
  - sign out of every device;
  - turn off two-factor (lost phone);
  - remove Google / Microsoft sign-in.
  - Changes of role or access end the user's sessions at once.
  - A firm always keeps an active owner: to stop the last owner, deactivate the firm.
- Every action is written to that firm's own activity trail. The firm can see what the
  platform did and who did it. `GET /platform/audit` lists all such changes across firms.
- Stats add new firms and users signed in, over the last 30 days.
- There is no "log in as" (impersonation). Support works through these actions, and
  the platform owner never acts inside a firm's client data.

## Consequences

- Platform admins are still named in `PLATFORM_ADMIN_EMAILS` and need two-factor
  sign-in outside local/ci. The console answers 404 to everyone else.
