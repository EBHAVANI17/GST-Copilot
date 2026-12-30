# ADR 0066: Private calendar links (live subscription)

Status: accepted (v0.61.0)

## Context

ADR 0065 added a one-time `.ics` download. Staff want their GST Copilot due dates to
stay current in Google, Outlook or Apple Calendar without importing again. Those
services fetch a subscribed calendar from their own servers, without signing in, so the
URL itself has to be the key.

## Decision

- Each person may have **one private link**,
  `/calendar/feed/gcf_<43 random characters>.ics` (256 bits from `secrets`).
- **Only the SHA-256 of the token is stored** (`calendar_feeds.token_hash`). A copy of
  the database or a backup gives no working link. The link is shown once, when made.
- **The link ends** (404 from then on) when:
  - the person turns it off;
  - the person makes a new one;
  - their `token_version` changes: "sign out everywhere", a password reset, a role
    change or deactivation by an admin;
  - the person is deactivated, or the firm is disabled.
- **Every fetch re-checks visibility** with the same query as the task list, so a client
  taken away from someone drops out of their calendar at the next refresh.
- **Scope:** the person chooses "Tasks assigned to me" (default) or "All tasks I can
  see".
- **Window:** tasks due from 90 days ago to 400 days ahead.
- **The feed:**
  - suggests an hourly refresh (`REFRESH-INTERVAL`, `X-PUBLISHED-TTL`);
  - is served `Cache-Control: private` with `X-Robots-Tag: noindex`;
  - writes `last_used_at` at most hourly, so the person can see that their calendar
    app is fetching it.
- **Audit:** making and turning off a link go in the firm's audit trail.
- **The panel** ("Add to my calendar" on Tasks) offers:
  - **Copy**;
  - **Add to Google Calendar** (`calendar.google.com/calendar/r?cid=webcal://...`);
  - **Open in Outlook or Apple Calendar** (`webcal://`);
  - a plain warning that anyone with the link can see task titles and client names;
  - the one-time download.

## Trade-offs

- A link in a URL can leak: in a shared screenshot, a forwarded invite or a proxy log.
  The panel says so, and making a new link ends the old one at once. The feed holds
  only task titles, client names, dates and status; it holds no GSTINs, amounts or
  documents.
- Google refreshes subscribed calendars on its own schedule (often several hours),
  whatever the hint says.
- Firms cannot yet switch the feature off for everyone. If a firm asks, that is an
  `organizations` setting checked in `feed()`.

## Tests

- `tests/test_calendar_feed.py`:
  - the whole lifecycle: off, made, fetched signed out, "mine" against "all", the link
    shown once, only the hash stored, a new link ending the old, turning it off, and
    guessed tokens;
  - the link ending on "sign out everywhere" and on deactivation;
  - a client taken away dropping out of the feed.
- Browser test: making the link, the Google and webcal buttons, fetching the link,
  the link not shown on reopening, and turning it off.
