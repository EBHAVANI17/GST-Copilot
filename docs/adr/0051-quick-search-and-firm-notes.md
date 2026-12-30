# 51. Admin console: quick search and firm notes

Date: 2026-12-27
Status: Accepted

## Context

With more firms, finding one firm, person or ticket means opening the right page and then
searching it. The platform owner also keeps facts about customers somewhere: renewal
dates, calls, promises. Until now those lived outside the product.

## Decision

**Quick search.**

- Ctrl+K (Cmd+K on a Mac), the `/` key, or clicking the top search box opens a search
  dialog.
- It matches console pages at once. As you type, it asks `GET /platform/search` for up to
  six each of firms (name, workspace ID), users (name, email) and support tickets
  (subject, `#number`), grouped by kind.
- Arrow keys move, Enter opens, Esc closes.
- `%` and `_` in the query are treated as text, not as wildcards. A slow answer is dropped
  if a newer search has started.

**Firm notes.**

- A Notes tab on each firm's page, kept in the `firm_notes` table (migration 0020).
- Platform admins add notes, pin them to the top, and delete them.
- Notes are never shown to the firm and are not in its data export: they are the
  platform's records, like a ticket's internal notes.
- Deleting the firm deletes its notes.

## Consequences

- Search uses `LIKE` matching, which is fine for thousands of rows. A full-text index can
  come later if it gets slow.
- Notes are plain text, with no editing history. Delete and re-add to change one.
