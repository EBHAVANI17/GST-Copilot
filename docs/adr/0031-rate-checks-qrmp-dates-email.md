# 31. Invoice rate checks, state-wise QRMP dates, email invites and reminders

Date: 2026-12-15
Status: Accepted

## Context

After M7 (ADR 0030) three gaps were the quickest to close:

1. The invoice checker said "tax rates are not checked".
2. Quarterly GSTR-3B tasks used the 22nd for every client, but states differ.
3. Admins had to hand out one-time passwords, forgotten passwords needed an admin, and
   nobody was reminded of due work.

## Decision

### Rate checks (three new rules)

- `rate_slab` (hint, `verified=False`): total tax / taxable value must be a GST rate in
  use on the invoice date (0.1, 0.25, 1, 1.5, 3, 5, 6, 7.5, 12, 18, 28 %, and 40 % from
  22-09-2025), within the rupee tolerance. It catches typos and wrong rates, but an
  invoice with lines at different rates has a blended rate, so a miss is a hint, not a
  finding. The rate list in `invoice/check.py` is marked for the owner to verify against
  the rate notifications, as ADR 0023 did for `tax_type`.
- `rate_hsn` (finding): when the invoice gives an HSN/SAC and the caller is signed in,
  the tax must equal the rate in **the firm's own rate list** (`rate_entries`, migration
  0007) in force on the invoice date. The longest matching code wins, so "8471" covers
  "84713010"; entries have optional `effective_from`/`effective_to` and a source.
- `cgst_equals_sgst` (finding): CGST and SGST are each half the rate.

We do **not** ship an HSN rate table. Rates change by notification, and a wrong
built-in rate presented as a finding is worse than no check. Firms keep their list
(add, CSV import, remove) for the codes their clients use.

### QRMP GSTR-3B by state

Quarterly GSTR-3B is due on the 22nd in Chhattisgarh, Madhya Pradesh, Gujarat, Dadra and
Nagar Haveli and Daman and Diu, Maharashtra, Karnataka, Goa, Lakshadweep, Kerala, Tamil
Nadu, Puducherry, Andaman and Nicobar Islands, Telangana and Andhra Pradesh, and on the
24th elsewhere (state code from the client's GSTIN). Unknown codes get the earlier date.

### Email

- `EMAIL_BACKEND` = `none` (default: behaviour as in M7), `console` (log), `smtp`, or
  `memory` (tests). Sending happens after the database commit and never fails a request.
- Invites: a new employee gets a link `APP_BASE_URL/ui/#setpw=<token>` (72 h). The random
  password is never shown. If the email fails, the API falls back to a one-time password.
- Forgot password: `POST /auth/forgot` emails a 60-minute link. It answers 202 for every
  email (no enumeration), and 503 when email is not set up.
- Link tokens carry `pur=setpw` and cannot sign in; access tokens cannot set passwords.
  Using a link bumps `token_version`, so each link works once and older sessions end.
  The token is in the URL fragment, which browsers do not send to servers or in Referer.
- Daily reminders: the worker (arq cron, 09:01 IST) emails each active employee their
  overdue tasks and those due within `REMINDER_DAYS_AHEAD` (3) days. Employees can turn
  it off (`PATCH /auth/me`, account menu).

## Consequences

- Firms get exact rate checks for the codes they maintain, and a plausibility check for
  all others.
- Real email needs SMTP settings and `APP_BASE_URL`. Without them, nothing changes.
- Not done: rich HTML emails, per-firm sender addresses, a shipped HSN table.
