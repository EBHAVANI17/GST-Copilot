# 50. Announcements and system status

Date: 2026-12-27
Status: Accepted

## Context

The person running GST Copilot needs two things the console did not have. First, a way to
tell customers about planned maintenance or a change before it happens. Second, a way to
see, without reading server logs, whether the deployment is set up properly: email,
Google and Microsoft sign-in, the daily jobs, and two-factor sign-in for platform admins.
Several of these depend on environment variables in Render that are easy to miss.

## Decision

**Announcements** live in the `announcements` table (migration 0019).

- Each has a title, optional details, a type (news, important, maintenance) and an
  audience: every firm, or one firm.
- It starts now or at a set time, and ends at an optional time.
- Platform admins create, edit, end and delete them under Platform, Announcements in the
  console. The form shows a live preview.
- `GET /announcements/current` returns up to five that apply to the signed-in person's
  firm right now. The workspace shows them as banners above the header.
- Closing a banner hides it on that browser only. The closed ids are kept in local
  storage, so nothing about who read what is stored on the server.

**System status** (`GET /platform/system`, Platform, System status in the console):

- Checks the database and its schema version, the site address used in email links,
  outgoing email, Google and Microsoft sign-in, open sign-up, the daily jobs token, rate
  limits, the metrics endpoint, and platform admins' two-factor sign-in.
- Each check is working, needs attention, a problem, or optional, with the setting to
  change.
- Problems come first. The sidebar shows how many checks need attention.
- It reports only whether a setting is present, never a value: no passwords, secrets or
  client IDs.
- From this page, the admin can send a test email to themselves, using the existing
  firm-admin endpoint.

## Consequences

- There is no history of who changed an announcement, beyond its author. Announcements
  are public notices, not records about a firm.
- System status reads settings each time the page opens. It does not watch them or send
  alerts.
