# Asking clients for documents

1. Open **Clients**, click the client, and scroll to **Documents from the client**.
2. Click **Ask for documents**, say what you need ("Purchase invoices, Nov 2026"), add a
   note if useful, and choose how long the link stays open.
3. Click **Make upload link**, then **Send on WhatsApp**, **Send by email** or **Copy**.
   The link is shown only once. If it is lost, click **New link** on the request; the
   old one stops working.
4. The client opens the link on their phone or computer, chooses files or takes photos,
   and taps **Send**. No account is needed, and they can come back to send more.
5. You get a bell notification. The files appear under **Files received** on the client;
   click one to download it.

Close a request when you have everything: the link then stops working.

## Every month

**Ask every month** on the client sets up a monthly request: say what you need
(`{month}` becomes last month, such as "Nov 2026") and the day (1st to 28th). On that
day GST Copilot makes the request and emails the client the link. If the client has no
email address, you get a bell notification to send it yourself. Change, pause or stop
it at any time.

**Send link** on an open request shows its link again, to copy or send on WhatsApp.
**New link** replaces it if it went to the wrong person.

## Checklists

Instead of one request per document, list everything you need in **Checklist**, one
item per line, such as Sales invoices, Purchase invoices and Bank statement. The client
sees the list, picks what each upload is for, and watches items get ticked off. You see
"2 of 3 items received" on the request. Reminders name only what is still missing, and
automatic reminders stop once everything has arrived. Checklists work for single,
bulk and monthly requests.

## New from clients

Files that no one has checked yet show on the dashboard under **New from clients**,
oldest first. Click **Mark checked** when you have looked at a file, or **Mark all
checked**. In the client's panel, unchecked files have a **New** tag, and checked files
show who checked them and when. **Mark as new** undoes a mistaken check.

## Many clients at once

On the **Clients** tab, tick the clients (or the box at the top to select all shown) and
click **Ask for documents**. Choose **Once, now** to send each client its own link now,
or **Every month** to set the same monthly request for all of them. The result lists
what happened for each client, such as emailed, not emailed (no address) or already
asked. Up to 100 clients at a time.

## Reminders

If the client has an email address, GST Copilot emails them a reminder with the same
link after 3 days with nothing new, up to 3 times. The tick box on each request turns
this off. **Remind now** sends one at once, at most once in 12 hours. Every reminder is
in the client's history.

The dashboard's **Waiting on clients** card lists every open request, the longest
waiting first, with what has arrived and how many days the link has left. Click one to
open the client.

Reminders need email set up on the server (SMTP settings) and the daily job running
(`JOBS_TOKEN`, see the README).

**Accepted files:** PDF, JPEG, PNG, WebP, Excel (.xlsx) and CSV. Up to 10 MB a file,
10 files at a time and 50 files a request.

**Storage:** files are kept in the database. Each firm may store up to
`CLIENT_DOCUMENTS_MAX_MB` (default 400 MB, which suits Neon's free plan). To keep files
for less time, set a retention period under data settings; otherwise they are kept until
deleted, as GST records must be kept for six years.
