# ADR 0054: Email verification and signed-in devices

Status: accepted (December 2026). Closes audit gaps G7 and G10.

## Email verification (G7)

A firm owner who signs up with a password now confirms the address with a link, when
the server can send email. Until then the workspace shows a reminder that cannot be
dismissed, with a button to send the link again. Nothing is blocked: the owner can
work at once, but the console lists them under "Email not confirmed", so a fake or
mistyped address is visible.

- The link is a signed blob (purpose `verify-email`, 3 days) holding the user id and
  the address. It is refused if the address has changed since.
- An invite or reset link, and Google or Microsoft sign-in with the same address,
  count as verification: each proves the person reads that mailbox.
- Migration 0023 marks every existing account verified: they were created by an
  admin or by email, so no one is asked to confirm.
- Without email (EMAIL_BACKEND=none) sign-ups are verified on creation, since no link
  could reach them.

## Signed-in devices (G10)

Each sign-in records a `user_sessions` row and puts its random id (`sid`) in the
token. The request check joins it in the same query as the user and the firm, so it
costs no extra round trip, and refuses a token whose session was ended. From the
account menu a person sees where they are signed in and signs out any one device.

- Sign out now also ends the session on the server, so a copied token stops working.
- "Sign out on all devices" and setting a password from a link end every session.
- Only the browser and system (e.g. "Chrome on Windows") and the first three parts of
  the IP address are kept, never the full user agent or address.
- `last_seen_at` is written at most every 5 minutes.
- Tokens issued before this change carry no `sid` and keep working until they expire
  (at most the token lifetime), so no one is signed out by the deploy.
- Ended and expired sessions are purged 30 days after they expire.
