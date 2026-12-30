# 48. Platform super admin: every user, and what can be done to them

Date: 2026-12-27
Status: Accepted

## Context

The Platform console (ADR 0035) listed firms with counts and let the platform owner set
plans, seats and a firm's status. To run the product, the owner also has to support
people: find a user in any firm, see whether they ever signed in, and unblock them.
Examples: locked out, lost phone, forgotten password, left the firm but still active.

## Decision

A separate **admin console** at `/ui/admin.html`, laid out like other operator consoles: a left sidebar, breadcrumbs, a search box (`/` focuses it), light and dark themes. The workspace's Platform tab shows four figures and an "Open admin console" button. Pages:

- **Overview** (`GET /platform/overview`): firms, new firms and new users against the previous 30 days, users active in 7 and 30 days, two-factor coverage, clients, filings. A 12-week chart of new firms, new users and weekly active users (anyone who did anything that week). A "Needs attention" list: locked-out users, firms at 90% of their seats, active firms quiet for 14 days, users invited over a week ago who never signed in, owners without two-factor. Each links to the matching filtered list.
- **Firms**: a sortable table with a seat meter, status chips and CSV export.
- **Firm detail** (`GET /platform/firms/{id}`):
  - Overview: 30-day usage counts (sign-ins, filings, tasks done, notices, research questions, reconciliations), owners and seats.
  - Members.
  - Activity: people and settings events only, never client work.
  - Plan and seats.
  - Deactivate or reactivate the firm.
- **Users** and **Admin log**, as below. Users adds status chips with counts, sortable columns, paging, multi-select bulk actions (sign out, deactivate, reactivate; a firm's only owner is skipped and reported) and CSV export. CSV cells that start like a spreadsheet formula are made safe.

Confirmations use a dialog that names the person and the effect. A one-time password is shown once, with a copy button.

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
