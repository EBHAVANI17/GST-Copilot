# ADR 0071: New from clients

Status: accepted (v0.66.0)

## Context

Bulk and monthly requests (ADR 0069, 0070) mean files now arrive from many clients at
once. Staff could only see them by opening each client, so nobody knew which files had
been looked at and which were still waiting.

## Decision

- **Checked state.** Each file a client sends records when it was checked, and by whom
  (`client_documents.reviewed_at` and `reviewed_by`, migration 0030).
  - A new upload arrives unchecked.
  - Files that arrived before this change are set as checked, so the inbox doesn't open
    full of old files.
- **Dashboard card "New from clients".** It lists unchecked files, oldest first: the
  client, the file (download link), the request and the client's note. Each row has
  **Mark checked**, and the card has **Mark all checked** (with a confirmation). The
  client's name opens the client. The card is hidden when there is nothing new.
- **Client panel.** Unchecked files have a "New" tag, and the heading says how many are
  new.
  - **Mark checked** on a file; a checked file shows who checked it and when.
  - **Mark as new** undoes a mistaken check.
- **API:**
  - `GET /client-documents` returns unchecked files, or `?reviewed=true` for the most
    recently checked; 200 at most.
  - `POST /client-documents/reviewed` takes `{ids, reviewed}`: up to 500 ids, and
    returns how many changed.
  - Files already in the requested state are left alone.
- **Audit trail:** one entry per client ("Checked bill.pdf, sent by the client").
- **Data export:** it includes the checked state.

## Security

- **Visibility:** the same rules as the rest of the client data.
  - Staff limited to their own clients see and can check only those clients' files.
  - Ids of other clients' files, or another firm's, are ignored: not revealed, not
    changed.
- **Downloads:** unchanged. Files are always saved, never opened in the page.

## Tests

- `tests/test_document_review.py` (2):
  - the oldest-first firm-wide list;
  - staff scope, and checks by staff on files they can't see;
  - the checked list and who checked each file;
  - checking twice, marking as new again, and new uploads arriving unchecked;
  - audit entries, firm isolation, size limits, and signed-out access.
- A browser test: the dashboard card, checking from the card, the "New" tag in the
  client panel, and checking there.
