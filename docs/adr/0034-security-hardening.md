# 34. Two-factor sign-in, cookie sessions and rate limits

Date: 2026-12-15
Status: Accepted

## Context

A tax firm's workspace holds client GSTINs, task notes and the activity of every
employee. M7 shipped password sign-in with lockout. The UI kept its bearer token in
localStorage, where any injected script could read it. Nothing limited how fast a caller
could hit the API.

## Decision

**Two-factor sign-in (TOTP, RFC 6238)**, with the standard library only:

- 6-digit codes, 30-second steps, SHA-1. This is what every authenticator app uses.
- One step of clock drift is allowed either side. A step is never accepted twice
  (`users.totp_last_step`).
- The secret is sealed at rest:
  - An HMAC-SHA256 keystream in counter mode, with a random 16-byte nonce.
  - An HMAC tag, under keys derived from `SECRET_KEY`.
  - A database dump alone does not reveal it. Rotating `SECRET_KEY` forces everyone to
    enrol again.
- 10 single-use recovery codes, stored as SHA-256 hashes.
- Sign-in with 2FA on takes two steps:
  1. `POST /auth/login` returns a 5-minute `mfa` purpose token, which cannot be used as
     a session.
  2. `POST /auth/login/2fa` takes a code or a recovery code.
  - Wrong codes count toward the login lockout.
- Firms can require 2FA (`organizations.require_2fa`, owner only):
  - The owner must have it on first.
  - Members without it get only `/auth/*` until they enrol.
  - `/auth/me` returns `must_enroll_2fa` and the UI opens the setup at once.
- An admin can reset a member's 2FA when the member loses their phone. This also signs
  the member out everywhere.

**Cookie sessions with CSRF protection:**

- Sign-in sets two cookies:
  - `gstc_session`: the token. HttpOnly, SameSite=Lax, and Secure in staging/production
    (`COOKIE_SECURE` overrides).
  - `gstc_csrf`: a random value the page can read.
- Requests signed by the cookie must echo `gstc_csrf` in `X-CSRF-Token` on every
  POST/PATCH/PUT/DELETE (double submit). Another site can neither read it nor set it.
- `Authorization: Bearer` still works for API clients and needs no CSRF token.
- The UI no longer stores the token. localStorage holds only a "signed in" flag.
  `POST /auth/logout` clears the cookies.

**Rate limits** (`workspace/ratelimit.py`, middleware):

- Fixed one-minute windows:
  - Sign-in endpoints: 10 per client IP.
  - Heavy tools (ask, reconcile, returns, invoice upload): 30 per user, or per IP when
    anonymous.
  - Everything else: 240.
- `/health`, `/ready`, the UI and the docs are exempt.
- Counts live in Redis when it answers, so they are shared by every API process.
  Otherwise each process counts in memory, and Redis is retried after a minute.
- 429 answers carry `Retry-After`.
- `TRUST_PROXY_HEADERS=true` reads the client IP from `X-Forwarded-For`. Use it only
  behind your own proxy.

## Consequences

- Existing UI sessions (tokens in localStorage) are ignored after upgrade. Users sign in
  once more.
- No QR code is drawn: there is no QR library, and we don't want a third-party script.
  The UI shows the key to type in and an `otpauth://` link, which phones open directly.
- In-memory rate counts are per process. Multi-process deployments should keep Redis up.
- Migration 0009 adds the 2FA columns and the firm setting.
