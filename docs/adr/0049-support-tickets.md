# 49. Support tickets

Date: 2026-12-27
Status: Accepted

## Context

Firms using GST Copilot need a way to ask the people who run it for help: a question, a
bug, a sign-in problem, a plan change. Until now that meant email outside the product,
with no record and no way for the platform owner to see what is waiting.

## Decision

Tickets live in the product, in two new tables: `support_tickets` and `ticket_messages`
(migration 0018).

**Firm side** (`/support`, Support tab in the workspace):

- Anyone can raise a ticket. It has a subject, a topic, a priority and a first message.
- Staff and managers see the tickets they raised. Admins and owners see all of the firm's.
- They reply, which reopens a resolved ticket, or mark it solved. A closed ticket takes no
  more replies.
- A firm can have at most 50 open tickets.

**Platform side** (`/platform/tickets`, Support in the admin console):

- A queue with views: all open, unassigned, assigned to me, high and urgent, over 24 hours,
  waiting on customer, resolved, all. Search by subject, firm or `#number`. CSV export.
- The ticket page shows the conversation, a reply box and properties (status, priority,
  topic, assignee). The reply box can switch to an internal note.
- **Internal notes** are never shown to the firm, emailed, put in its activity trail or
  included in its data export.
- A public reply sets the ticket to "waiting on customer" unless another status is chosen.
  Whoever answers an unassigned ticket first becomes its assignee. Only platform admins
  can be assigned.
- The sidebar shows how many tickets are waiting on the platform. The Overview has an
  "open support tickets" figure. Its Needs attention list puts urgent tickets, and those
  unanswered for 24 hours, first.

**Email**, when it is set up:

- Platform admins are emailed about a new ticket.
- The assignee, or every admin if no one is assigned, is emailed when the firm replies.
- The requester is emailed when support replies.

Emails are sent after the response, so a slow mail server never delays the page.

**The firm's record:** opening, public replies and resolution appear in its activity
trail, without the message text. Tickets and public messages are part of the owner's data
export. Deleting the firm deletes its tickets.

## Consequences

- A ticket's text is written by the firm, and the composer asks people not to paste
  passwords or clients' bank details. Platform admins see only what the firm chose to
  write. This keeps the rule that the console never shows clients' data.
- There are no attachments yet. People describe the problem in text. Uploads can come
  later, behind the same retention rules as other files.
- There is no SLA policy per plan. "Over 24 hours" is a fixed view.
