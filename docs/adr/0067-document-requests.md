# ADR 0067: Document requests (secure upload links for clients)

Status: accepted (v0.62.0)

## Context

A large share of a CA firm's month goes on chasing clients for papers: purchase and
sales invoices, bank statements, notice replies. They arrive by WhatsApp, email and
pen drive, and get lost between staff. Clients will not create accounts for this.

## Decision

- Staff open a client and choose **Ask for documents**: what they need (with suggestions
  such as "Purchase invoices, Nov 2026"), an optional note, and how long the link stays
  open (7, 14 or 30 days).
- The answer is a link, `/ui/upload.html#gdr_<256-bit token>`, shown once, with
  **Copy**, **Send on WhatsApp** (to the client's phone number, if one is recorded) and
  **Send by email**.
- **The client's page:** it works on a phone, needs no account, and shows the firm,
  the client name, what is needed and the note. The client chooses files or takes a
  photo, adds their name and an optional message, and sees a progress bar. They can come
  back to send more. They see only how many files were received, never the files.
- **When files arrive:**
  - they land on the client's record, with the request, who sent them and their message;
  - the person who asked and the client's lead get a bell notification that opens the
    client;
  - the audit trail records each request, upload, new link, closing and deletion.
- **Request states:** Open, Expired or Closed. **New link** replaces a lost link (the old
  one stops working) and reopens the request for 14 days.

## Security

- **Token:** 256 bits, and only its SHA-256 is stored.
- **No token in URLs the server sees:** the token sits after `#`, which browsers never
  send to a server. The page sends it in an `X-Upload-Token` header, so it is not in a
  URL path, a server log or a `Referer`. The page also sets `referrer: no-referrer` and
  `noindex`.
- **The link ends** on expiry, on closing, on a new link, when the client is archived and
  when the firm is disabled.
- **Files are judged by their first bytes, not their names:** PDF, JPEG, PNG, WebP, XLSX
  and CSV only. HTML, SVG, scripts and anything shaped like markup are refused.
  - One bad file refuses the whole upload, so nothing is half stored.
  - A file already received on the request is skipped (SHA-256).
  - Paths are stripped from file names.
- **Caps:**
  - 10 MB a file and 10 files an upload, with oversized bodies refused from
    `Content-Length` before they are read;
  - 50 files and 150 MB a request;
  - a firm-wide total of `CLIENT_DOCUMENTS_MAX_MB`, default 400, because files live in
    the database and Neon's free plan is 0.5 GB;
  - public routes are rate-limited per IP (the tools limit).
- **Downloads:** only signed-in staff who can see the client (`staff_client_scope`
  applies) can download. Files are always saved as attachments, never shown in the page
  (`nosniff`, `no-store`). Only managers and up can delete.
- **Data governance:**
  - The firm export lists requests (without hashes) and files (without contents).
  - Deleting the firm deletes everything.
  - Files follow the firm's own retention setting if it set one. There is no platform
    default, because GST records must be kept for six years.
  - Requests that ended over a year ago are removed; their files stay.

## Not done

- **Virus scanning:** there is no free scanner that suits the free hosting plan.
  Mitigated by the type allowlist and by never rendering files in the browser.
- **Automatic sorting with CLIP (ADR 0061) on arrival:** staff can still sort files
  from the Invoices tab.
- **Object storage (S3 or R2)** for firms with many gigabytes: the `data` column would
  become a storage key.

## Tests

- `tests/test_document_requests.py` (7):
  - the full round trip: details, upload, duplicate skipped, sender details, download
    headers, bell, hash-only storage, delete rights;
  - file checks: HTML, SVG disguised as a PDF, markup in a CSV, empty files, files over
    10 MB, a mixed upload, more than 10 files;
  - endings: unknown, closed, renewed (old link dead), expired, archived client;
  - other firms and hidden clients;
  - the storage cap;
  - export and retention.
- Browser test: staff make a request (WhatsApp link with +91), the client uploads in a
  separate, signed-out browser, a broken link explains itself, and staff see and
  download the file.
