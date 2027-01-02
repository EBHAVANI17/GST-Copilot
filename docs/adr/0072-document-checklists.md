# ADR 0072: Checklists in document requests

Status: accepted (v0.67.0)

## Context

A firm rarely needs one thing from a client. Month-end GST work needs sales invoices,
purchase invoices and a bank statement, usually at once. A request had one title, so
staff either made several links for one client or could not tell what was still
missing. Reminders repeated the whole request even after most of it had arrived.

## Decision

- **Checklist.** A request can carry up to 20 items (`document_requests.items`, JSON,
  migration 0031), such as "Sales invoices", "Purchase invoices" and "Bank statement".
  - Items are tidied: spaces squeezed, blanks and repeats (case-insensitive) dropped,
    each item cut to 120 characters.
  - No checklist works as before.
- **Where it can be set:** a single request, a bulk request (ADR 0070), and monthly
  requests (ADR 0069, `document_schedules.items`). Each month's request copies the
  schedule's checklist.
- **Client upload page:**
  - It shows the checklist, with a tick and a file count for what has arrived and
    "Needed" for the rest.
  - "These files are for" picks the item, starting with the first missing one and moving
    on after each upload. "Something else" sends files that aren't on the list.
  - The upload records the item (`client_documents.item`); a name not on the list is
    refused.
- **Staff side:**
  - Each request shows "2 of 4 items received", with a chip per item.
  - Files show which item they were sent for.
  - The "Waiting on clients" card counts items, and "New from clients" shows the item.
  - The API adds `items` (name, files) and `missing` to requests, and `item` to files.
- **Reminders:**
  - A first ask lists the whole checklist.
  - A reminder lists only what is still needed, and thanks the client for what arrived.
  - Automatic reminders stop once every item has at least one file. Remind now is still
    allowed.

## Security

- **Client input:** the client can only choose an item the firm wrote. Other text is
  refused, so nothing the client types becomes a label staff see as if the firm had
  written it.
- **Checklist text:** written by staff. It's shown to the client as plain text (set with
  `textContent`) and escaped in staff views.
- **Limits:** up to 20 items of 120 characters each.

## Tests

- `tests/test_document_checklist.py` (4):
  - tidying items;
  - the checklist on the request, the public page and per-item counts;
  - the "something else" option and refusal of items not on the list;
  - the item on files and in both dashboard lists;
  - the limits;
  - reminders listing the missing items, and stopping when all have arrived;
  - checklists in bulk and monthly requests, and the monthly run copying them.
- A browser test: staff make a three-item request, the client page shows it, picks the
  first missing item, moves to the next after an upload, and staff see 1 of 3 received.
