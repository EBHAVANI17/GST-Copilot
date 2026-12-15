# Deploy on Google Cloud Run + Neon (recommended)

- **Cloud Run** runs the app container. It starts it when someone visits and stops it
  when nobody does, so you pay nothing while idle.
- **Neon** holds the data: free Postgres with pgvector, no expiry.

This beats Render's free plan for this app:

- 1 GB of memory, enough for Ask Law with both AI models.
- The models are built into the image, so a cold start takes seconds, not a minute.
- Google Cloud Scheduler runs the daily reminder email and the retention clean-up, so
  nothing is lost for want of a background worker.

## Cost

Google needs a billing account (a card), but a small firm normally stays inside the
monthly free allowances:

- Cloud Run requests, CPU and memory time;
- 3 Cloud Scheduler jobs (this uses 2);
- a few Secret Manager secrets;
- Cloud Build minutes;
- 0.5 GB of Artifact Registry storage.

The image is about 0.6 GB, so storage may cost a few rupees a month. Delete old images
to avoid it. Check Google's current free tier, and set a budget alert:
Billing, then Budgets & alerts, for example Rs 100.

## Steps (about 20 minutes, all in the browser)

1. **Neon:**
   1. Sign up at neon.tech and create a project in AWS Asia Pacific (Mumbai) or
      Singapore.
   2. Copy the connection string (`postgresql://...neon.tech/neondb?sslmode=require`).
2. **Google Cloud:**
   1. At console.cloud.google.com, create a project, for example `gst-copilot-prod`,
      and link a billing account.
   2. Note the project ID.
3. **Deploy:** open Cloud Shell (the `>_` button at the top of the console) and run:

   ```bash
   git clone https://github.com/EBHAVANI17/GST-Copilot && cd GST-Copilot
   gcloud config set project YOUR_PROJECT_ID
   ./scripts/deploy-cloudrun.sh
   ```

   When asked, paste the Neon connection string. The script:
   1. turns on the Google services it needs;
   2. stores three secrets in Secret Manager: the database link, a generated
      sign-in key and a generated job token;
   3. builds the image with the models inside;
   4. applies the database migrations once, as a Cloud Run job;
   5. deploys the service in Mumbai (`asia-south1`): 1 GB, scales from 0 to 2
      instances;
   6. schedules the daily jobs at 09:01 IST (reminders) and 03:17 IST (clean-up).
4. **Open the URL it prints** and sign up: that creates your firm and makes you its
   owner. Then stop others creating firms:

   ```bash
   gcloud run services update gst-copilot --region asia-south1 --update-env-vars ALLOW_SIGNUP=false
   ```

To deploy a newer version later, run `git pull`, then `./scripts/deploy-cloudrun.sh`
again. Secrets and schedules are kept.

## Optional settings

Set these with
`gcloud run services update gst-copilot --region asia-south1 --update-env-vars KEY=value`:

- `PLATFORM_ADMIN_EMAILS=you@example.com`: shows the Platform tab (needs 2FA on).
- Email for invites, password resets and the daily reminder: `EMAIL_BACKEND=smtp`,
  `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `EMAIL_FROM`. Put `SMTP_PASSWORD` in
  Secret Manager and add it with `--update-secrets SMTP_PASSWORD=smtp-password:latest`.
- Written answers in Ask Law: `LLM_BASE_URL`, `LLM_MODEL`, and `LLM_API_KEY` as a
  secret.
- Your own domain: in Cloud Run, Manage custom domains. Or put Cloudflare in front of
  the URL.

## Loading the law into Ask Law

The same as for any host: see "Loading the law into Ask Law" in
[free-hosting.md](free-hosting.md). Run the ingest once with `DATABASE_URL` set to the
Neon string.

## If something fails

- **The build cannot push the image (permission denied):** some new projects give
  Cloud Build's account no rights. Grant the project's default compute service account
  the roles Artifact Registry Writer and Logs Writer, then run the script again.
- **The service starts but the database fails:** check the Neon string, which is
  stored as the `database-url` secret. To change it:
  `printf '%s' 'postgresql://...' | gcloud secrets versions add database-url --data-file=-`
  then run the script again.
- **Logs:** Cloud Run, then gst-copilot, then Logs. They are JSON lines with request
  IDs.

## What was checked

These parts were tested locally:

- The free-hosting settings, on a fresh Postgres 16 database with no Redis.
- The job endpoint, by the test suite.
- Every `gcloud` flag the script uses, against the gcloud help.

These were not:

- The Docker build with the models inside (Docker is not available where this was
  built).
- A run in a real Google project.

The first run of the script is the real test, and its output says which step failed.
