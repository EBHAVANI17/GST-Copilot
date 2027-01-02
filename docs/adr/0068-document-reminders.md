# ADR 0068: Reminders for document requests

Status: accepted (v0.63.0)

## Context

Document requests (ADR 0067) made asking easy, but staff still had to remember who
had not replied and chase them one by one. Most clients answer the second or third
nudge, not the first.

## Decision

- **Automatic reminders.**
  - **Who gets one:** a client with an email address, on an open request, after
    **3 quiet days** (no upload and no reminder).
  - **What it says:** a short email from GST Copilot on the firm's behalf, with the
    upload link, the note, the closing date, and thanks for any files already sent.
  - **Limits:** up to **3 automatic reminders** per request. They stop at once when the
    request closes or expires, when the client is archived, or when the firm is
    disabled. Turning them off for a request also stops them.
  - **Schedule:** a daily job (`POST /internal/jobs/document-reminders`, the worker at
    10:13 IST, or the GitHub daily-jobs workflow).
  - **Default:** on when a request is made, with a checkbox to turn it off then or later.
- **Remind now:** a button on each open request. It sends one email at once, at most
  once in 12 hours.
- **New link** starts a fresh round of reminders. Earlier emails' links stop working.
- **Waiting on clients:** a dashboard card lists open requests across the clients the
  user can see, the longest waiting first. Each shows what was received, how long it
  has been waiting, the days left and the reminders sent; it opens the client.
- **The audit trail** records every reminder (by whom, or "automatic") and every change
  to the setting.

## Security

- **The link is kept sealed.** A reminder must carry the link, but only its hash was
  stored before. The token is now also kept sealed with `SECRET_KEY` (the same
  authenticated encryption as the 2FA secrets, `twofactor.seal`).
  - The hash stays the lookup key, and the sealed copy is never returned by the API.
  - A database leak alone does not reveal working links.
  - Rotating `SECRET_KEY` makes old links unrecoverable for reminders (they still work
    for uploads); staff are told to make a new link.
- **Older links:** requests made before this change have no sealed copy, so reminders
  are skipped for them until a new link is made.
- **Who receives reminders:** only the client's recorded email address. Staff cannot
  type another address here, so reminders cannot be aimed at strangers.
- **Volume:** reminders can't flood a client: 3 automatic, then 1 per 12 hours by hand.

## Tests

- `tests/test_document_reminders.py` (6):
  - remind now: the email's contents and working link, the 12-hour limit, the audit
    trail;
  - refusals: no email address, a closed request, email not set up;
  - the daily schedule: the quiet period, an upload resetting it, the cap, and a new
    link starting a fresh round while the old link dies;
  - every stop condition;
  - the waiting list's scope (firm, staff limited to their own clients, another firm);
  - the job route's token.
- A browser test of the dashboard card, opening the client, Remind now and its
  12-hour refusal, and turning automatic reminders off.
- Migration 0028 up, down and up on Postgres 16.
