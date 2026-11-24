# GST Copilot 2.0 — Complete User Journey

| Field | Value |
|---|---|
| Document state | DESIGN DELIVERABLE — describes a target journey; nothing here is implemented unless marked |
| Prepared | 2026-11-05 |
| Current entry point | `GET /` → `307 /ui` (static four-tab app, no authentication) |
| Target entry point | `GET /` → public landing for anonymous users; `GET /app` for authenticated users |

Status codes used below: **LIVE** (exists today), **PROP** (proposed, not built), **PARTIAL** (subset exists).

---

## 1. Journey overview

```text
Anonymous
  └─ Landing ──> Login ──> Organisation selection ──> /app
       │           │
       │           └─ Forgot password ─> Reset ─> Login
       └─ Register ─> Verify email ─> Create organisation ─> Onboarding ─> /app

Authenticated /app
  ├─ Overview (daily triage)
  ├─ AI Intelligence (research, saved work)
  ├─ Documents (upload → extract → review → approve)
  ├─ Reconciliation (import → match → exceptions → report)
  ├─ GST Compliance (ITC position → GSTR-3B draft → review → approval)
  ├─ Reports, Knowledge, Governance, Administration, System Intelligence
  └─ Session expiry / permission denied / organisation switch
```

Two hard rules throughout:

1. **No fake progress.** A step that depends on a missing backend (GSTIN integration, email delivery, portal filing) shows a labelled unavailable state and does not pretend to succeed.
2. **No client-side authority.** Hiding a navigation item or button is a usability measure; the server must reject the action regardless.

---

# Stage A — Public application

## A1. Landing page — PROP

| Element | Content | Action |
|---|---|---|
| Hero | Category statement, dual-engine explanation, primary CTA "Start free" / "Sign in" | `/register`, `/login` |
| Capability strip | Statutory Q&A with citations; ITC reconciliation; invoice checks; GSTR-3B Table 4 draft | Anchor links to detail sections |
| Trust strip | "Information, not tax advice", "Drafts only — never files", "Documents processed in memory", corpus freshness from `/ready` when available | Link to `/security` |
| How it works | Engine A / Engine B / Governance, three columns | Link to `/architecture` |
| Security & privacy | Ephemeral processing, tenant isolation goal, retention controls | `/security` |
| Footer | Terms, privacy, status, documentation, contact | `/legal/*` |

**States**

- Loading: skeleton for the corpus date only; static copy renders immediately.
- Degraded: if `/ready` is unavailable, the corpus strip reads "Corpus status unavailable" — never a guessed date.
- No fabricated logos, customer counts, uptime percentages or benchmark numbers.

## A2. Product introduction and capabilities — PROP

Sections: statutory intelligence, deterministic reconciliation, document intelligence (labelled "planned"), governance, reports. Each capability card carries an honest status chip: **Available**, **Planned**, or **Requires integration**. The status comes from a server-provided capability manifest, not hardcoded marketing copy.

## A3. Security and privacy page — PROP

Must state exactly:

- Current reconciliation is processed in memory; uploads ≤ 1 MB stay in RAM and larger uploads (up to 5 MB) may spool to the host temporary directory (`api/reconcile.py:97-104`). Production requires tmpfs.
- Ask logs store questions, answers and retrieved references; thumbs feedback is attached to them.
- Tenant isolation is a design requirement; today the service has no authentication, so no tenant claim is made in marketing copy until D-03 is implemented and verified.
- No filing integration exists.

## A4. Architecture overview page — PROP

Read-only explanation of the dual-engine design, with the same diagrams used in `GST_COPILOT_SYSTEM_ARCHITECTURE.md`. Available without login. Never exposes internal hostnames, keys or model endpoints.

## A5. Login — PROP

| Step | System behaviour |
|---|---|
| 1. User enters email + password | Rate-limited, generic error ("Email or password is incorrect") to avoid account enumeration |
| 2. Credentials valid, email unverified | Redirect to "Verify your email" with resend; no session issued |
| 3. Credentials valid, MFA enrolled | Challenge step (TOTP or recovery code); 5-minute challenge window |
| 4. Credentials valid, one organisation | Create session, redirect to `next` or `/app` |
| 5. Credentials valid, multiple organisations | Organisation chooser; session scoped to one organisation at a time |
| 6. Account suspended | "This account is suspended. Contact your administrator." No session |
| 7. Session already active | Rotate session ID on login; optional "sign out other sessions" |

Error states: network failure (retry), rate limited (retry-after), locked (support path), expired challenge (restart login). All errors are announced to screen readers via `role="alert"`.

## A6. Registration — PROP

Fields: full name, work email, password, organisation name (optional at this step), acceptance of terms and privacy.

Validation:

- Email format and uniqueness (server response must not reveal whether the email exists; use "If this email is available, we sent a verification link" semantics).
- Password policy: minimum 12 characters, no composition theatre, checked against a breached-password list server-side (PROP).
- Terms acceptance timestamp and version recorded (PROP).
- Honeypot + rate limit; no CAPTCHA claim unless implemented.

Outcome: account created in `PENDING_VERIFICATION`; verification email queued. If email delivery is not configured, the screen shows the verification link only in development environments and labels it "Email delivery not configured"; production must fail closed.

## A7. Email verification and activation — PROP

- Link contains a single-use, expiring token (24 h).
- States: valid → activate → continue to onboarding; expired → resend; already used → login; tampered → generic error.
- Activation creates the user record state `ACTIVE` and an audit event.

## A8. Forgot / reset password — PROP

- Request always returns the same neutral confirmation (no enumeration).
- Reset token single-use, 30-minute expiry, invalidated on password change.
- Reset revokes all existing sessions.
- Success state: "Password updated. Sign in." with the email prefilled.

## A9. Terms and privacy acceptance — PROP

Versioned legal documents; acceptance recorded per user with timestamp, version and IP hash. Re-acceptance required when the version changes; the app shows a blocking modal only for material changes.

---

# Stage B — Organisation onboarding

Entry: first successful verification, or an invited user with no organisation membership. Progress is persistent and resumable; the user may leave and return.

| Step | Screen | Required | Validation | Why we ask (shown in UI) |
|---|---|---|---|---|
| B1 | Welcome | — | — | Sets expectations: 4 steps, about 5 minutes |
| B2 | Organisation profile | Yes | Name 2–120 chars, unique per tenant registry (PROP) | Appears on exports and audit records |
| B3 | Business details | Yes | Legal name, trade name, entity type, address state | Determines place-of-supply defaults and report headers |
| B4 | GSTINs | Yes, at least one | Format + mod-36 check character locally; state code must match address state | Scopes purchases, returns and reports |
| B5 | GSTIN verification | Optional | If an authorised integration exists: `VERIFIED_ACTIVE`; otherwise `FORMAT_ONLY` or `INTEGRATION_UNAVAILABLE` | Never display "verified" without an integration response |
| B6 | Financial year | Yes | Start month; default April; cannot overlap an approved return period | Period selectors and return drafts |
| B7 | Reporting preferences | Yes | Rounding display (statutory rounding is not changed), default tolerance (from server config), draft naming | Consistency across reports |
| B8 | Invite team | Optional | Emails, role selection; invitations expire in 7 days | Separation of duties |
| B9 | Roles | Optional | At least one Owner; cannot remove the last Owner | Four-eyes requires ≥ 2 active members |
| B10 | Notifications | Optional | Email/in-app toggles | Approval and processing alerts |
| B11 | Review | Yes | Summary of all steps; explicit "Create organisation" | Confirms what will be created |
| B12 | Checklist completion | — | Shows remaining optional items | Avoids dead ends |

**Onboarding states**

- `IN_PROGRESS`: progress bar with step names, back navigation, save-and-exit.
- `BLOCKED`: GSTIN duplicate across the tenant, invalid check character, or missing state match; inline error with correction guidance.
- `INTEGRATION_UNAVAILABLE`: shown when validation integration is absent; the GSTIN is saved as `FORMAT_ONLY` and the copy says so.
- `COMPLETE`: redirect to `/app/overview` with a first-run checklist.

**Invited user journey**: invitation link → set password (if new) → verify email → accept invitation → organisation context → role-specific home. An expired invitation shows a request-new-invitation path; it never silently creates a different role.

**Never do**: prefill a GSTIN, synthesise a "valid" integration response, or mark an organisation verified because the format passed.

---

# Stage C — Authentication and access

## C1. Session lifecycle — PROP

| Event | Behaviour |
|---|---|
| Idle timeout | 30 minutes (server-enforced, configurable) → warning at 25 minutes → sign out |
| Absolute session | 12 hours → re-authentication |
| Refresh | Rotate refresh token on use; reuse detection revokes the family |
| Password change | Revoke all other sessions |
| Role change | Session permissions re-evaluated on the next request; sensitive actions re-authorise |
| Organisation switch | New tenant context; no cached data from the previous organisation may remain on screen |
| Logout | Server-side session revoke; clear client cache; redirect to `/login` |

## C2. Unauthorized and permission-denied

- Anonymous request to `/app/*` → `302 /login?next=<path>`; after login, return to `next` only if it is an allow-listed internal path.
- Authenticated but no membership → `/no-access` with "Ask your administrator for an invitation".
- Authenticated but lacking a permission → the page renders a permission-denied state (not a blank screen), with the required role named and no data fetched.
- API response `403` → global handler shows a toast and keeps the user on the page; it never retries automatically.

## C3. Profile and security settings — PROP

Profile (name, email change with re-verification), password, MFA enrolment and recovery codes, active sessions with revoke, notification preferences, theme preference, delete-account request path (retention rules apply; Owner transfer required).

## C4. Role-based experience

Role profiles are **proposed** until the authorisation model is implemented and verified. The navigation map defines visibility per role, but the server remains authoritative. See `GST_COPILOT_PAGE_AND_NAVIGATION_MAP.md` §7.

---

# Stage D — Main application journeys

## D1. First-run (authenticated, onboarding complete)

1. Land on **Overview** with a first-run checklist: upload a purchase register, import GSTR-2B, run reconciliation, open the Table 4 draft, invite an approver.
2. Each checklist item links to its workspace; completion is derived from real records, not clicks.
3. Empty widgets use instructional empty states, not zeros that imply activity.

## D2. Daily triage — Finance Manager

1. Overview shows period, open exceptions, pending approvals, document queue, corpus freshness.
2. Click an exception count → Exception Management filtered to that category.
3. Resolve or assign; every action writes an audit event.
4. Pending approvals → Approval Centre; reviewer sees evidence and prior decisions.

## D3. Legal research — GST Practitioner

1. Open **GST AI Assistant**; suggested questions come from real indexed coverage, not hardcoded legal topics unless they map to corpus sections.
2. Ask a question; passages appear before tokens stream.
3. Read answer with inline citation chips; open a citation → right-hand source panel with section text, document metadata, effective dates and "in force on" indicator.
4. If evidence is insufficient: refusal state with explanation and the nearest retrieved sections, never a confident guess.
5. Save research (PROP), export (PROP), or open the audit record (PROP).

## D4. Document intake — Accountant

1. Upload one or many files (PROP) → validation (type, size 5 MB, non-empty).
2. Processing queue shows per-file state: queued, extracting, needs review, failed, complete.
3. Extraction review: PDF preview left, fields right; low-confidence fields highlighted (threshold from server config).
4. Correct a field → reason required → correction history appended; the original extraction is never overwritten.
5. Submit for review; reviewer signs off; approved records become eligible for reconciliation.
6. File rejected: reason recorded; retry only when safe.

## D5. Period close and reconciliation — Finance Manager

1. Select financial period and GSTIN (PROP).
2. Import purchase register and GSTR-2B; schema validation errors list row and column.
3. Run reconciliation as a persisted job (PROP); progress is streamed from the job queue.
4. Review summary and ratio bar; drill into each of the ten categories.
5. Each exception shows: books row, GSTR-2B row, difference (Decimal), explanation, statutory citation, recommended action, reviewer assignment.
6. Human review marks each exception resolved/held/disputed with a reason.
7. Generate the reconciliation report; export CSV/Excel; the run is immutable once approved.

## D6. GSTR-3B preparation — Finance Manager → Reviewer → Approver

1. Select a completed, reviewed reconciliation run.
2. System compiles Table 4 rows (4(A)(5), 4(B)(1), 4(B)(2), 4(C), 4(D)(1), 4(D)(2)) from deterministic results only.
3. Validation panel lists blocking errors and warnings; blocking errors prevent submission for review.
4. Reviewer checks evidence, signs off (`SIGNED_OFF`); approver approves (`APPROVED`), distinct from the preparer.
5. Export the draft with a permanent "DRAFT — NOT FILED" watermark and an evidence appendix.
6. Filing is absent. If an integration is later approved, it is a separate, explicitly authorised action.

## D7. Governance review — Reviewer / Approver

1. Approval Centre lists assigned items by priority and due date.
2. Detail shows the submitted artefact, evidence, calculation trace, previous decisions and comments.
3. Actions: approve, reject, request correction. Rejection and correction require a reason.
4. Decision is recorded with actor, role, timestamp, request ID and evidence version; the record is immutable.
5. Notification is sent to the preparer.

## D8. Administration — Owner / Administrator

1. Users: invite, change role, suspend, remove (last-Owner protection).
2. Roles: view permission matrix; custom roles are PROP.
3. GSTINs: add, verify, deactivate; historical returns remain readable.
4. Integrations: connection status; unavailable integrations are labelled, never simulated.
5. Retention: configure ask-log and document retention within policy bounds.
6. Security: MFA enforcement, session policy, allowed domains (PROP).

## D9. System intelligence — Platform Operator

1. Health: API readiness, database, Redis, model status, corpus freshness.
2. Evaluation: latest run, gate results, failures with question IDs.
3. Retrieval analytics: hit/MRR trends from stored evaluation runs, not invented dashboards.
4. Reconciliation evaluation: label distribution and synthetic-truth accuracy from `recon/synth.py` runs.
5. Model configuration: read-only view of model, prompt version, thresholds; changes require an audited admin action (PROP).

---

## 2. Cross-journey state rules

| Situation | Required behaviour |
|---|---|
| Backend feature missing | Show an "Unavailable in this build" panel with the missing capability named; no mock data |
| Network error | Inline retry with the failed action named; retain entered data |
| 401 | Redirect to login with `next`; preserve unsaved form draft locally only if non-sensitive |
| 403 | Permission-denied page or toast; no data leak in the error |
| 409 conflict | Show both versions and ask the user to reload; never overwrite silently |
| 422 validation | Field-level errors plus a summary; focus the first invalid field |
| 429 | Show retry-after; disable submit until the window passes |
| 5xx | Generic message with request ID; log correlation; no stack traces in UI |
| Partial success (bulk) | Per-item results; never report "all succeeded" |
| Empty vs zero | Distinguish "no records yet" from "zero amount"; both have distinct copy |

## 3. Journey acceptance criteria

1. A new user can register, verify, create an organisation with one GSTIN and reach an empty Overview without encountering invented data.
2. An invited Reviewer can sign in, see only assigned reviews, and cannot approve their own work.
3. An unauthenticated API call to any `/api/v1/*` endpoint returns `401`, regardless of the UI.
4. A user removed from an organisation loses access on the next request, not at the next login.
5. A reconciliation exception always exposes explanation, evidence and action before it can be resolved.
6. A GSTR-3B draft cannot be exported without the draft marker.
7. Every destructive or approval action is confirmed, audited, and reversible only by a new compensating action.

These criteria become end-to-end tests in the implementation plan (Stage 10).
