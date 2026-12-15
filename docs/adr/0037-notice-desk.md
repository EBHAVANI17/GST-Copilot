# 37. Notice Desk: read GST notices, track reply dates, draft replies

Date: 2026-12-15
Status: Accepted

## Context

Department notices are the most stressful work in a GST practice:

- A missed reply date in ASMT-10, DRC-01 or REG-17 can lead to a demand order or a
  cancelled registration.
- The facts a firm needs are buried in the notice text: form, reference, DIN, dates,
  period, sections, rules and amounts.
- Every reply starts the same way: heading, references, the law cited, a point-wise
  reply, a documents list and a prayer.

Most practice tools only track due dates for returns. Reading the notice and starting
the reply is left to the person.

## Decision

Add a Notice Desk (`/notices`, tab "Notices"):

- **Read** (`POST /notices/read`): takes a PDF (text layer, read with pypdf) or pasted
  text and stores nothing. It extracts, by pattern matching (no model, no paid API):
  - the form, from a catalogue of 13 common forms;
  - reference number, DIN, GSTIN, issue date and period;
  - sections, rules and amounts.

  It works out the reply date in this order:
  1. a date the notice states ("on or before 12-12-2026");
  2. "within N (working) days" of the issue date;
  3. the catalogue's usual period for the form, with a warning to check it.

  It also matches the GSTIN to one of the firm's visible clients.
- **Save** (`POST /notices`):
  - Stores only the facts the person confirms, their summary and later the reply draft.
    The uploaded file is never stored.
  - Opens a high-priority compliance task of kind `notice`, due on the reply date.
  - The task goes to the chosen person, else the client lead, else the creator. Staff
    may only assign it to themselves.
- **Track:**
  - Changing the reply date moves the task.
  - Replied or closed marks the task done, and reopening reopens it.
  - The dashboard shows open notices and how many are past their reply date.
- **Draft** (`POST /notices/{id}/draft`):
  - Builds a plain-text reply skeleton and quotes the cited sections and rules from the
    indexed law corpus, as of the notice date.
  - Lists provisions the index does not hold, so they are quoted by hand.
  - Bracketed placeholders mark what a person must write.
- **Access:** the same as clients. Another firm's notice, or a client hidden from staff
  (M8), answers 404. Only managers and up delete. Every change goes to the activity
  trail. Notices are included in the firm export and deleted with the firm.
- `/notices/read` is rate limited like the other tool endpoints.
- Migration 0011 adds the `notices` table.

## Honesty about the catalogue

The form descriptions, reply forms and usual periods in `notices/forms.py` are written
from our reading of the CGST Act and Rules. They are not checked against an official
source in this repository, so every entry has `verified=False` and the UI shows them as
hints. A date written in the notice always wins over the catalogue.

## Consequences

- Firms see every notice with its days left, and an overdue reply shows up red on the
  dashboard and in the task list.
- A scanned notice with no text layer cannot be read. The person pastes its text (OCR is
  out of scope: it would need a heavy dependency or a paid service).
- The draft is a starting point, not advice. It never argues the merits; that remains
  the professional's job.
