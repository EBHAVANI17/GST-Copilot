# ADR 0055: Files on support tickets; console overview counted in SQL

Status: accepted (December 2026). Closes audit gaps G9 and G8.

## Files on tickets (G9)

A firm, and the platform, can attach a file to a ticket: a screenshot of a portal
error, a PDF, an Excel sheet or a CSV. Each attachment is a message in the thread
("Attached portal-error.png", or the note typed with it), so it shows in order.

- Stored in Postgres (`ticket_attachments`), not on disk: Render's free disk is wiped
  on every deploy, and the database is already backed up. At most 5 MB a file and 10
  a ticket, so a firm can add at most 50 MB to its 50 open tickets.
- The type is judged from the file's first bytes: PDF, PNG, JPEG, XLSX (a zip named
  .xlsx), or CSV / text that decodes as UTF-8 and does not start with markup. HTML,
  SVG, scripts and programs are refused whatever their name.
- Downloads are always `Content-Disposition: attachment` with `nosniff` and
  `no-store`, so an uploaded file never opens inside the app's pages.
- Access is the ticket's: the person who raised it, the firm's admins and owners, and
  platform admins. A file id is only served through its own ticket.
- A firm's data export lists its files (name, type, size) without their contents.
- Files go when the ticket, or the firm, is deleted.

## Overview counts in SQL (G8)

The console's Overview loaded every user and every activity row from the last 12
weeks into Python to count them. Users are now counted in one aggregate query,
weekly active users come from one row per person per day, and the attention lists
fetch a count and the first five names. Firms are still loaded: there are few, and
the seat, quiet and trial checks need each one. A test covers older weeks and lists
longer than five on SQLite and Postgres.
