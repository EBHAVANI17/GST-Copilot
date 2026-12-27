# 47. Sign in with Google and Microsoft

Date: 2026-12-27
Status: Accepted

## Context

CA firms' staff already have Google Workspace or Microsoft 365 accounts. A separate
password means resets, and an employee who leaves keeps working sign-in details until
an admin deactivates them here. Firms asked for "Sign in with Google / Microsoft".

## Decision

- OpenID Connect authorization code flow with PKCE (S256), `state` and `nonce`. They
  are kept in a signed, HttpOnly, SameSite=Lax cookie scoped to `/auth/sso`, valid for
  10 minutes.
- The ID token is read from the token endpoint's TLS response. Per OIDC Core 3.1.3.7
  its signature is not checked; issuer, audience, expiry and nonce are. This needs no
  crypto library or key fetching.
- **Sign-in only, not sign-up.** The provider's email must be verified and must match
  an existing active user:
  - Google: `email_verified`.
  - Microsoft: personal accounts, or work accounts with `xms_edov`. This avoids the
    "nOAuth" problem, where a work account's email is unverified.
- The first sign-in stores (provider, subject) in `user_identities`. Later sign-ins
  match the subject, not the email. A second account at the same provider claiming
  the same email is refused.
- Two-factor sign-in still applies: the browser returns to `/ui/#mfa=<token>` for the
  code.
- Deactivated or locked users are refused. Erasing a user deletes the link.
- `MICROSOFT_TENANT` can limit sign-in to one Microsoft 365 organisation.
- Failures return to `/ui/#sso-error=<code>`, a fixed list of codes the sign-in page
  explains. Provider error text is never shown.

## Consequences

- Each deployment registers its own Google and Microsoft apps (docs/deploy).
  Microsoft client secrets expire, at most after 24 months.
- No per-firm "require SSO" switch yet: passwords keep working alongside.
