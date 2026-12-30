# ADR 0065: Task calendar and calendar-file download

Status: accepted (v0.60.0)

## Context

GST work runs on due dates: GSTR-1 on the 11th, GSTR-3B on the 20th (22nd or 24th
under QRMP), notice replies on their own deadlines. The task register was a list, which
makes it hard to see that, for example, four returns fall on the same Friday. Staff also
live in Google Calendar or Outlook, not only in GST Copilot.

## Decision

- The Tasks tab gets a **List / Calendar** switch. The calendar is a month grid
  (Monday to Sunday). Each task appears on its due date, coloured by state: open, in
  review, overdue or done, with a mark for high priority. A day shows three tasks, then
  "+N more". Clicking a task opens the usual task drawer. On a phone it becomes a list
  of the days that have tasks. The choice is remembered in the browser.
- The list's filters (assignee, status, overdue) drive the calendar too. The list API
  gains `due_from` / `due_to`, so a month loads in one request.
- **Add to my calendar** downloads `GET /tasks/calendar.ics`, built with the same
  filters and the same visibility rules as the list. It is an RFC 5545 file:
  - one all-day event per dated task;
  - a stable UID per task, so importing again updates events instead of duplicating them;
  - a reminder at 09:00 the day before, for open tasks;
  - text escaped and lines folded to 75 octets.

## Not done: a live calendar subscription

A subscribed URL (webcal://) would keep Google or Outlook in step automatically, but
those servers fetch it without signing in. That needs a long-lived secret in the URL,
which can leak and then expose client names. It needs its own design (per-user tokens
with rotation and revocation), so it is left for later. The download needs no new secret.

## Tests

- `tests/test_task_calendar.py`: escaping and folding (including multi-byte text),
  the event contents, the date-range filter, the file following the list's filters and
  visibility, and refusal when signed out.
- Browser test: the month grid, today marked, "+1 more", moving to the next month,
  opening a task, the downloaded file, and the remembered view.
