# ADR 0070: Document requests for many clients at once

Status: accepted (v0.65.0)

## Context

Document requests (ADR 0067), reminders (ADR 0068) and monthly requests (ADR 0069) were
all set up one client at a time. A firm with fifty clients asking for annual-return
papers, or starting monthly collection, would open fifty client panels.

## Decision

- **Selecting clients.** The Clients tab gets a tick box on each row and a "select all
  shown" box. A bar shows how many are selected, with **Ask for documents** and **Clear
  selection**. Ticking a box doesn't open the client.
- **Ask for documents** opens one form with two modes:
  - **Once, now** (`POST /document-requests/bulk`).
    - Each client gets its own request and its own link.
    - Clients with an email address are emailed theirs, unless that box is unticked.
    - A client that already has an open request with the same title is skipped, so
      nobody is asked twice.
  - **Every month** (`PUT /document-schedules/bulk`). The same monthly request is set
    for every selected client: new ones are made, and earlier ones replaced (and
    resumed).
- **Results.** The answer lists every client with what happened: emailed; made but not
  emailed (send the link yourself); already asked; archived; not found.
- **Limits:** up to 100 clients per call.
- **Audit trail:** one entry per client request (as before), plus one summary entry.

## Security

- **Visibility:** the same rules as one client at a time.
  - Clients of another firm, or clients that a staff member limited to their own
    clients cannot see, read as "Not found". Their existence isn't revealed.
  - Archived clients are refused.
- **Links:** every client gets a separate 256-bit link, never a shared one.
- **Volume:** one email per client per call (the first ask). After that, the reminder
  caps from ADR 0068 apply.

## Tests

- `tests/test_document_bulk.py` (3):
  - the mixed result of email, no email, already asked, not found and a repeated id;
  - separate links per client;
  - not emailing when told not to;
  - visibility by staff scope and by firm, archived clients, and the size limits;
  - bulk monthly requests replacing and creating schedules.
- A browser test: ticking clients (without opening them), the one-off request,
  select all, and monthly requests for everyone.
