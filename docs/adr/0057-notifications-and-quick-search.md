# ADR 0057: In-app notifications and workspace quick search

Status: accepted (v0.52.0)

## Context

Work in a firm moves between people: a manager assigns a task, a reviewer leaves a note,
a preparer sends a return for approval, the platform team answers a ticket. Until now the
only way to notice was to open each list and look. As firms grew, people also lost time
finding a client or task in long lists.

## Decision

### Notifications (the bell)

- A `notifications` table (one row per person per event): org, recipient, actor, kind,
  title, body, a link such as `task:12`, `read_at`, `created_at`. Indexed on
  (user, read_at) so the unread count is cheap. Migration 0025.
- `workspace/notify.py` writes them in the same transaction as the change that caused
  them, so a rolled-back change sends nothing. It never notifies the person who acted,
  and drops recipients who are inactive or in another firm.
- Events:
  - task assigned (on create or reassignment), task sent for review (to managers,
    admins and owners), task marked done (to the assignee), task comment (to the
    assignee, the creator and earlier commenters);
  - notice assigned;
  - filing prepared (to reviewers), approved, reopened, or given a review note (to the
    preparer);
  - support ticket answered by the platform team (to whoever opened it).
- API: `GET /notifications?limit=&unread_only=` returns `{unread, items}`;
  `POST /notifications/read` with `{ids}` marks those, or all when `ids` is left out.
  Only the caller's own rows are touched.
- Retention deletes notifications after 90 days.
- UI: a bell in the top bar with an unread badge. It checks every minute while the tab
  is visible and at once when the tab comes back. A new arrival rings the bell. The
  panel has All and Unread views and "Mark all as read". A click marks the item read
  and opens the task, filing or ticket in its drawer.

Polling rather than a socket: one cheap indexed query a minute per open tab is well
within the free plan, needs no extra service, and survives Render's restarts.

### Quick search (Ctrl+K)

- `GET /search?q=` (2 to 80 characters) returns up to six clients (name, trade name,
  GSTIN), six tasks (title) and six notices (form, reference number, DIN, client name).
- The same access rules as the lists (ADR 0032): with "assigned clients only", staff
  find only their clients and their own tasks. Another firm's data never matches.
- `%` and `_` in the query are searched for literally.
- UI: Ctrl+K (or Cmd+K, or `/` outside a text field) opens a palette. It also lists the
  workspace sections by name, so it doubles as navigation. Arrow keys move, Enter opens,
  Escape closes and returns focus.

## Consequences

- One extra request a minute per open tab.
- Notifications are in-app only; email digests can build on the same rows later.
- Search uses `LIKE` on lowercased columns. For firms with tens of thousands of clients a
  trigram index would be the next step; at current sizes it is not needed.
