# 46. A test email for admins, and daily jobs from GitHub

Date: 2026-12-25
Status: Accepted

## Context

Email was supported (SMTP), but on the free deployment it was off. Two things stood in
the way of turning it on:
- A firm could only find out whether its settings worked by inviting someone and
  waiting. A wrong setting was logged on the server, which the firm cannot see.
- The daily due-date reminders and the retention purge need a worker or a scheduler.
  Render's free plan has neither. The HTTP job routes (`/internal/jobs/*`, ADR for
  Cloud Run) existed, but nothing called them.

## Decision

- `POST /org/test-email` (admin) sends a test email to the caller and returns whether
  it was sent. If not, it says which setting is wrong: email off, refused login,
  refused sender, refused recipient, or server not reachable. It never echoes the
  password. If `APP_BASE_URL` still points to localhost, it says so. A "Send me a test
  email" button on the Team tab calls it.
- A `daily-jobs` GitHub workflow calls both job routes at 07:47 IST with the
  `JOBS_TOKEN` secret. It runs only when the `APP_URL` variable is set, and it wakes
  the service first. The repository is public, so scheduled runs cost nothing.
- `docs/deploy/email.md` gives the Render values for Brevo and for a Gmail app password.
  It explains why Microsoft accounts are not a good fit.

## Consequences

- The firm needs two values in GitHub (`APP_URL`, `JOBS_TOKEN`) and the same
  `JOBS_TOKEN` in Render. GitHub may start scheduled runs some minutes late.
