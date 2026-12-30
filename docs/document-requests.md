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

**Accepted files:** PDF, JPEG, PNG, WebP, Excel (.xlsx) and CSV. Up to 10 MB a file,
10 files at a time and 50 files a request.

**Storage:** files are kept in the database. Each firm may store up to
`CLIENT_DOCUMENTS_MAX_MB` (default 400 MB, which suits Neon's free plan). To keep files
for less time, set a retention period under data settings; otherwise they are kept until
deleted, as GST records must be kept for six years.
