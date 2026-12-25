# Email: invites, password resets and due-date reminders

Without email the app still works: an admin shares the temporary password the app
shows when adding an employee. With email:
- employees get an invite link;
- anyone can reset a forgotten password;
- everyone gets a morning email listing their overdue and due-soon tasks.

The app sends through any SMTP service. You set six values in Render
(Dashboard, your service, Environment), save, and Render restarts the app.

## Option A: Brevo (recommended, free)

Brevo's free plan sends up to 300 emails a day at the time of writing. That is enough
for a firm of 50 to 100 people. Check the current limits on their site.

1. Sign up at brevo.com.
2. Add and verify the sender address the emails will come from, for example
   `office@yourfirm.in` or your Gmail address. Brevo emails it a confirmation link. In
   Brevo this is under Senders, Domains and Dedicated IPs, then Senders.
3. Open SMTP and API, then the SMTP tab. Note the **SMTP server**, the **port** and the
   **login**. The login is an address Brevo gives you, not necessarily your own email.
   Generate an **SMTP key** and copy it: that is the password.
4. In Render, Environment, add:

   | Key | Value |
   |---|---|
   | `EMAIL_BACKEND` | `smtp` |
   | `SMTP_HOST` | `smtp-relay.brevo.com` (the server Brevo shows) |
   | `SMTP_PORT` | `587` |
   | `SMTP_USERNAME` | the SMTP login from step 3 |
   | `SMTP_PASSWORD` | the SMTP key from step 3 |
   | `EMAIL_FROM` | `Your Firm <office@yourfirm.in>` (the verified sender from step 2) |
   | `APP_BASE_URL` | your site's address, e.g. `https://gst-copilot-xxxx.onrender.com` |

5. Save. When the app is back, sign in as an admin, open **Team**, and click **Send me
   a test email**. It either confirms the email was sent, or names the setting that is
   wrong (password, sender, server or port).

For better delivery, verify your own domain in Brevo (it shows DNS records to add), so
mail from `@yourfirm.in` is signed and less likely to land in spam.

## Option B: a Gmail account

This works for a small firm. Google limits a personal account to about 500 recipients
a day.

1. In the Google account, turn on 2-Step Verification.
2. Create an **app password** (Google Account, Security, App passwords) and copy the
   16 characters.
3. In Render: `EMAIL_BACKEND=smtp`, `SMTP_HOST=smtp.gmail.com`, `SMTP_PORT=587`,
   `SMTP_USERNAME=` the Gmail address, `SMTP_PASSWORD=` the app password, `EMAIL_FROM=`
   `Your Firm <the same Gmail address>`, and `APP_BASE_URL`.
4. Send the test email from Team.

Microsoft (Outlook.com, Microsoft 365) is not a good fit. Microsoft has been switching
off password-based SMTP sign-in, which is what these settings use. Use Brevo or Gmail.

## Daily reminders on the free plan

Render's free plan has no background worker. The `daily-jobs` GitHub workflow calls
the app every morning (07:47 IST) to send the reminders and clear old history:

1. Make a long random token:
   `python -c "import secrets; print(secrets.token_urlsafe(32))"`
2. Render, Environment: `JOBS_TOKEN` = that token.
3. GitHub, Settings, Secrets and variables, Actions:
   - Secrets: `JOBS_TOKEN` = the same token.
   - Variables: `APP_URL` = your site's address. The same variable turns on the
     `keep-awake` workflow.
4. To try it at once: GitHub, Actions, daily-jobs, Run workflow.

Each employee can turn their own reminders off from their account menu.
