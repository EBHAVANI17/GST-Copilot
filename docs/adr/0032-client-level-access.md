# 32. Client-level access for staff

Date: 2026-12-15
Status: Accepted

## Context

In M7 (ADR 0030) every member of a firm could see every client of the firm. Larger firms
want staff to see only the clients they work on: fewer mistakes, and less exposure of
client data if an account is misused.

## Decision

- New firm setting `organizations.staff_client_scope` (migration 0008):
  - `all` (default, the M7 behaviour): everyone sees every client of the firm.
  - `assigned`: **staff** see only clients they lead (`clients.assigned_to`) or are members
    of (`client_members`). Managers, admins and owners always see every client.
- Only owners change the setting (`PATCH /org`); managers add and remove client members
  (`POST/DELETE /clients/{id}/members`).
- One rule, applied everywhere a client or its data is reached (`workspace/access.py`):
  client list and detail, task list, task detail and comments, task creation, the
  dashboard counts, and the `client_id` of Ask Law, Reconcile ITC and Check Invoice.
- A task assigned to someone stays visible to them even on a client they cannot see, so
  work is never hidden from the person who must do it; the client page itself stays
  closed.
- A client someone may not see answers **404**, as for another firm's client, so ids
  cannot be probed.

## Consequences

- Firms can run least-privilege access without changing how managers work.
- Existing firms keep `all`, so nothing changes until an owner turns it on.
- Not done: read-only members, restrictions for managers, per-client access to the
  activity trail beyond the existing "staff see their own activity" rule.
