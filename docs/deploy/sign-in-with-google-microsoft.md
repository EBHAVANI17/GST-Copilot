# Sign in with Google or Microsoft

Staff can sign in with their Google or Microsoft account instead of a password. Their
existing password keeps working.

Only people your firm has already added can sign in this way. The Google or Microsoft
account must give the same email address as the one on Team. The first sign-in links
that account to the user. After that it is matched by the account itself, not by email,
so a stranger who later gets that email address cannot use it. If a user has two-factor
sign-in on, they are still asked for their code.

Each provider appears on the sign-in page once its two values are set in Render. Set
`APP_BASE_URL` too (your site's address, no trailing slash): the providers send people
back to it.

## Google (free, no billing needed)

1. Open console.cloud.google.com and create a project (top bar, Select a project, New
   project), e.g. "GST Copilot sign-in". This does not need billing or a card.
2. Open **Google Auth Platform** (in older consoles, **APIs and Services, OAuth consent
   screen**) and click Get started:
   - **Branding:** app name (your firm or "GST Copilot") and a support email.
   - **Audience:** External.
   - **Data access:** the default `openid`, `email` and `profile` scopes are enough.
     They need no Google review.
3. Under **Audience**, click **Publish app** (status "In production"). While it says
   "Testing", only the test users listed there can sign in.
4. Under **Clients**, click **Create client**:
   - Application type: **Web application**.
   - Authorized redirect URIs: `https://YOUR-SITE/auth/sso/google/callback`, e.g.
     `https://gst-copilot-l7pz.onrender.com/auth/sso/google/callback`.
   - Create, then copy the **Client ID** and **Client secret**.
5. In Render, Environment: `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, and `APP_BASE_URL`.
   Save; the "Continue with Google" button appears once the app restarts.

## Microsoft (work and personal accounts)

The app registration is free. If you have no Microsoft 365 or Azure account yet,
creating one may ask for a card for identity checks.

1. Open entra.microsoft.com, then **Applications, App registrations, New registration**:
   - Name: e.g. "GST Copilot sign-in".
   - Supported account types:
     - **Accounts in any organizational directory and personal Microsoft accounts**
       to let anyone with a Microsoft account sign in (`MICROSOFT_TENANT=common`); or
     - **Accounts in this organizational directory only** to allow only your firm's
       Microsoft 365. Then set `MICROSOFT_TENANT` to the **Directory (tenant) ID** from
       the Overview page.
   - Redirect URI: platform **Web**, `https://YOUR-SITE/auth/sso/microsoft/callback`.
2. From **Overview**, copy the **Application (client) ID**.
3. **Certificates and secrets, New client secret.** Copy the **Value** (not the Secret
   ID); it is shown once. Note the expiry date: make a new secret before it expires.
4. **Token configuration, Add optional claim**, token type **ID**, tick `email` and
   `xms_edov`, then Add. Accept the prompt to add the Microsoft Graph email permission.
   - Why: in a work account, the email can be anything its administrator typed.
     `xms_edov` tells the app that Microsoft has verified that the organisation owns
     the email's domain. Without it, work-account sign-ins are refused with "did not
     give a verified email address". Personal accounts (Outlook.com, Hotmail) don't
     need it.
5. In Render, Environment: `MICROSOFT_CLIENT_ID`, `MICROSOFT_CLIENT_SECRET`,
   `MICROSOFT_TENANT` (`common`, or your tenant ID), and `APP_BASE_URL`.

## What staff see

- **"No one with that email address is on a firm here":** add them on Team first, with
  the email their Google or Microsoft account uses.
- **"Already linked to a different account":** they first signed in with another
  Google or Microsoft account. They can use that one or their password. Erasing the
  user removes the link.
- Each new link and each sign-in shows in the firm's activity feed ("linked their Google
  account", "signed in with Google").
