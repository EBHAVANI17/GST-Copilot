# Free hosting: Render + Neon

> Recommended instead: [Google Cloud Run + Neon](cloud-run.md). It has more memory,
> starts faster, and runs the daily jobs. It needs a card, but a small firm normally
> stays inside the free allowances. Render below needs no card.

This runs GST Copilot for a firm at no cost:

- **Render** (free web service) runs the Docker image from this repository.
- **Neon** (free Postgres) keeps the data. It includes pgvector and does not expire.
  Render's own free Postgres is deleted after 30 days, so it is not used.

Neither needs a card for the free plans at the time of writing. Check their current
limits before relying on them.

## Why not Cloudflare?

Cloudflare Workers and Pages run JavaScript or Pyodide Python. They cannot run this
FastAPI app with its native Postgres driver and ONNX embedding model. Cloudflare
Containers can, but needs the paid Workers plan.

You can still put a domain on Cloudflare and point it (DNS, proxied or not) at the
Render URL.

## Steps (about 15 minutes)

1. **Database (Neon)**
   1. Sign up at neon.tech and create a project (region: Singapore or Mumbai, closest
      to India).
   2. Copy the connection string. It looks like
      `postgresql://user:password@ep-....aws.neon.tech/neondb?sslmode=require`.
      The app accepts it as is.
2. **App (Render)**
   1. Sign up at render.com with GitHub and allow it to read this repository.
   2. Go to New, then Blueprint, and pick this repository. Render reads `render.yaml`.
      **Put the service in the same region as the Neon database** (Singapore for
      both). `render.yaml` names no region, and Render's default is Oregon, USA: every
      database query then crosses the Pacific, and a page that needs 8 queries takes
      2 seconds or more. Render cannot move a service to another region later; to fix
      it, create a new web service in Singapore from the same repository with the same
      environment variables, check it works, then delete the old one.
   3. When asked for `DATABASE_URL`, paste the Neon string. Then Apply.
   4. The first build takes about 5 to 10 minutes. Database migrations run on every
      start (`RUN_MIGRATIONS=true`).
3. **Open the URL** Render shows (`https://gst-copilot-xxxx.onrender.com`).
   1. Sign up: this creates your firm and you are its owner.
   2. Add employees from the Team tab.
   3. Then set `ALLOW_SIGNUP=false` in Render (Environment), so strangers cannot
      create firms on your instance.
4. **Optional settings** (Render, then Environment):
   - `PLATFORM_ADMIN_EMAILS=you@example.com`: opens the admin console for you, at
     `/ui/admin.html` or from the Platform tab. You must turn on 2FA (account menu,
     Two-factor sign-in) before it appears.
     - **Overview:** growth, active users and a "needs attention" list.
     - **Support:** tickets firms raise from the Support tab in their workspace. With
       email set up, you are emailed about new tickets and replies.
     - **Announcements:** banners in every firm's workspace, for maintenance or news.
     - **System status:** which of these settings are working, and how to fix the rest.
       Open it after changing environment variables.
     - Press Ctrl+K anywhere in the console to find a firm, user or ticket. Each firm has a
       private Notes tab for your own records.
     - Set up what you sell under Plans (seats, price shown, free trial days, which plan
       new sign-ups get). Give or extend a firm's trial on its Plan and seats tab.
     - Email log shows every email sent, and why one failed; failures are retried by
       themselves (needs JOBS_TOKEN). System status lists the background jobs' last runs
       and any server errors with their request IDs.
     - On the live site /metrics and the API docs are closed: set METRICS_TOKEN to read
       metrics, API_DOCS_ENABLED=true for the docs.
     - **Firms:** every firm, its plan, seats and activity.
     - **Users:** every user of every firm, with search and filters. Manage a user to
       reset their password, unlock them, sign them out, turn off two-factor or
       deactivate them.
     - **Admin log:** what you changed.
   - Email invites and password resets: `EMAIL_BACKEND=smtp`, `SMTP_HOST`,
     `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `EMAIL_FROM` and `APP_BASE_URL`
     (your Render URL). A free SMTP service such as Brevo works: step by step in
     [email.md](email.md), with the test button and the daily reminder job. Without
     email, admins share the temporary passwords the app shows.
   - Sign in with Google or Microsoft: `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`,
     `MICROSOFT_CLIENT_ID`, `MICROSOFT_CLIENT_SECRET`, `MICROSOFT_TENANT` and
     `APP_BASE_URL`. Step by step in
     [sign-in-with-google-microsoft.md](sign-in-with-google-microsoft.md).
   - Written answers in Ask Law: `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL` for any
     OpenAI-compatible endpoint. Without them Ask Law returns the matching law
     passages (retrieval-only mode).

## Loading the law into Ask Law

The repository does not include the law PDFs (see `corpus/README.md`). To fill the
index, run the ingest once from your own computer against the Neon database:

```bash
pip install -e .
# put the PDFs listed in corpus/manifest.csv into corpus/raw/
DATABASE_URL='postgresql://...neon.tech/neondb?sslmode=require' \
  python -m gst_copilot.ingest corpus/manifest.csv
```

Everything else works without the law index: firm workspace, clients, tasks, Notice
Desk, ITC reconciliation, invoice checks and return drafts. Ask Law and the law quotes
in notice replies need it.

## What the free plan changes

| Limit | Effect | Way round it |
|---|---|---|
| The service sleeps after about 15 minutes idle | The first visit after a pause takes 30 to 60 seconds | The `keep-awake` GitHub workflow calls `/health` every 10 minutes during Indian office hours: set the repository variable `APP_URL` to the Render URL (Settings, Secrets and variables, Actions, Variables). Or a paid instance |
| 0.1 CPU | Signing in takes about half a second for the password check | Password hashing runs in a worker thread, so it does not hold up other users. A paid instance is faster |
| Small memory | Models are not loaded at start (`WARMUP_ENABLED=false`) and the reranker is off (`RERANKER=none`). The first Ask Law question loads the embedding model (about 250 MB more) | A larger instance, with `WARMUP_ENABLED=true` and `RERANKER=cross-encoder` |
| No Redis and no background worker | Rate limits count in memory. The daily reminder emails and retention purge run from the `daily-jobs` GitHub workflow instead (see [email.md](email.md)) | Add Redis (for example Upstash) as `REDIS_URL`, plus a worker service running `arq gst_copilot.worker.WorkerSettings` |
| The disk is wiped on every restart | Only the downloaded model is lost (it downloads again). Data lives in Neon | - |
| Neon free storage (0.5 GB at the time of writing) | Enough for many firms' tasks and notices. The law index needs about 100 MB | Neon paid plan |

## Checked before shipping

The free-plan settings were run locally against a fresh Postgres 16 database:

- Given a `postgres://...?sslmode=...` URL, `PORT=10000`, no Redis and
  `APP_ENV=production`, all 11 migrations ran.
- `/health` and `/ready` answered ok, and sign-up worked.
- The server used about 115 MB of memory before Ask Law loads its model.

The Render and Neon accounts themselves could not be exercised from the build
environment.
