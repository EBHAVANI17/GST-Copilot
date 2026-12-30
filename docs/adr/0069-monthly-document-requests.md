# ADR 0069: Monthly document requests

Status: accepted (v0.64.0)

## Context

Most of a GST practice's document collection repeats every month: last month's
purchase and sales invoices, bank statement and expense bills, for every client, before
the GSTR-1 and GSTR-3B dates. Making the same request by hand for fifty clients every
month is the work this product should take away.

## Decision

- **Setting it up.** Per client, staff set up **Ask every month**:
  - what is needed, where `{month}` becomes last month, as in "Purchase and sales
    invoices, {month}" → "…, Nov 2026";
  - an optional note;
  - the day (1st to 28th, so that it happens in every month);
  - how long the link stays open;
  - whether reminders (ADR 0068) follow.
  - It can be changed, paused, resumed or stopped.
- **On that day**, the daily job (`/internal/jobs/document-reminders`, which now makes
  monthly requests before sending reminders):
  - makes the request;
  - if the client has an email address, emails them the link: a first ask, not a
    reminder;
  - tells the client's lead and the person who set it up in the bell, saying whether
    it was emailed or needs sending.
  - **Each month once:** `last_run_month` makes repeated runs safe. A day missed
    (the job didn't run) is caught up on the next run in the same month.
  - **No duplicates:** an open request with the same title, such as one made by hand,
    is not duplicated.
  - **Starting late in the month:** a schedule set up after this month's day starts
    next month.
- **Send link.** Staff can show an open request's link again to copy it or send it on
  WhatsApp. This was needed for monthly requests made without an email address, and
  for clients who lost the link without needing a new one.
- **History and export:** set-up, changes, pauses, stops and automatic requests are in
  the audit trail. The firm export includes schedules.

## Security

- **Showing a link again** uses the sealed copy from ADR 0068, and only staff who can
  see the client may do it.
  - It is the same link, so it does not widen access; New link still replaces a link
    that went to the wrong person.
  - The page now says "anyone with it can upload, so send it only to them" rather than
    "shown only once".
- **The link's address:** "Send link" builds the link from the address the site is
  opened on, as when the link was first made. Emailed links use `APP_BASE_URL`, which
  must be set on the server for any email (invites, resets, reminders).
- **Who gets the email:** only the client's recorded address.

## Tests

- `tests/test_document_schedule.py` (6):
  - month naming across the year end;
  - a schedule making and emailing a request, with the link working and matching
    "Send link";
  - the bell notification;
  - once per month, and the next month's title;
  - no email address: the team is told;
  - the duplicate skip, pause, an archived client, and stop;
  - a schedule set up after the day starting next month;
  - access from another firm, a closed request's link, and day validation.
- A browser test: Send link with WhatsApp, setting up, pausing and stopping a monthly
  request.
- Migration 0029 up, down and up on Postgres 16.
