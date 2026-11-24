# GST Copilot 2.0 — Complete UI/UX Specification

| Field | Value |
|---|---|
| Document state | DESIGN DELIVERABLE — no screen, component or route is implemented |
| Prepared | 2026-11-05 |
| Applies to | Public pages, onboarding, authenticated shell, 57 application destinations |
| Companion documents | `GST_COPILOT_PAGE_AND_NAVIGATION_MAP.md` (page-by-page), `GST_COPILOT_DESIGN_SYSTEM.md` (tokens), `GST_COPILOT_FEATURE_WORKFLOWS.md` (states) |
| Current UI | One static four-tab page at `/ui`; no shell, router, login or role experience |
| Standard | WCAG 2.2 AA; keyboard complete; 320 px reflow; reduced motion |

This document defines how the product behaves, not what each page contains. Page contents are in the page map; component appearance is in the design system; workflow states are in the workflow document.

---

## 1. UX principles

| ID | Principle | Practical test |
|---|---|---|
| UX-1 | The screen tells the truth about what the system can do | Every unavailable capability has a named reason; no dead buttons, no fake data |
| UX-2 | Money is never ambiguous | Every figure has a period, GSTIN, basis and source; exact values are reachable |
| UX-3 | Evidence is one action away | Every AI claim, exception and draft row can open its evidence without losing context |
| UX-4 | Decisions are deliberate | Approvals, sign-offs and destructive actions require evidence review and confirmation |
| UX-5 | The user always knows where they are | Breadcrumb, context bar, page title and active navigation agree |
| UX-6 | Errors are recoverable | Entered data is preserved; the failed action is named; retry is possible |
| UX-7 | The interface is quiet | One primary action per region; colour reserved for meaning; no decorative charts |
| UX-8 | Speed is honest | Streaming reflects real stages; progress reflects real work; no simulated percentages |
| UX-9 | Accessibility is structural | Keyboard, focus, labels and status messages are designed in, not retrofitted |
| UX-10 | Nothing is claimed without proof | No benchmark, certification, customer or accuracy claim in product copy |

---

## 2. Page templates

Nine templates cover all destinations. A page must declare its template; a page that fits none is a design smell.

### T1 — Dashboard

Used by OV-01, REC-01, GC-01, GV-01, AD-01, SI-01, KI-01.

```text
Page header (title, description, status chips, primary action)
KPI row (3–5 cards, equal height)
Primary region (2/3): work queue or main table
Secondary rail (1/3): alerts, freshness, next actions
Optional trend region (full width, below fold)
```

Rules: KPIs never exceed five; each KPI states period and basis; the primary region is actionable, not decorative; the rail never repeats KPI content.

### T2 — Index and detail

Used by DOC-01/05, REC-06/07, AI-02, GV-02/03, AD-04/05, KI-02/03.

```text
Page header
Filter bar (search, filters, view controls)
Split: list 55–60% | detail panel 40–45%
```

Rules: selecting a row updates the detail without a page reload; the URL reflects the selection; below 1024 px the detail becomes a route; selection is keyboard operable (arrow keys move, Enter opens); the detail panel has its own loading and error states.

### T3 — Wizard

Used by REC-02, AD-03 add, onboarding.

```text
Page header (step x of y)
Step indicator
Step content (max 760 px for forms)
Sticky footer: Back | Save and exit | Continue
```

Rules: validation occurs on continue and on blur; the step indicator is not clickable ahead; save-and-exit preserves progress when the backend supports drafts, otherwise it warns; the final step is a review before a single committing action.

### T4 — Workspace

Used by REC-04, REC-08, GC-04, GV-05, AI-01, DOC-04.

```text
Page header with context
Toolbar
Primary canvas (table, editor, preview or conversation)
Right evidence/context panel
Bottom decision bar (when a decision is possible)
```

Rules: the canvas owns scroll; panels scroll independently; the decision bar is sticky and states what will change; the evidence panel is never hidden behind a tab when a decision depends on it.

### T5 — Record detail

Used by DOC-05, REC-03, GC-05, AD-05, KI-03, SI-04.

```text
Header: title, id, status, primary contextual action
Tabs or anchored sections
Metadata rail
Audit/history section
```

Rules: the status chip is the server state; the primary action changes with state and permission; history is append-only and chronological; no editable calculated fields.

### T6 — Settings

Used by AD-02, AD-06, AD-08.

```text
Section navigation (left, 240 px)
Settings form (max 760 px)
Save bar (sticky bottom or top-right)
Change history (collapsible)
```

Rules: each section saves independently or the page declares a single save; leaving with unsaved changes prompts; sensitive changes require re-authentication; system bounds are shown beside each control.

### T7 — Report / export

Used by RA-02, RA-03, GC-05 export, GV-03 evidence pack.

```text
Configuration bar (source, period, options)
Preview canvas (document-like)
Provenance rail
Generate/Export action
```

Rules: preview is clearly a preview; watermarks are visible before export; export options state inclusions and permissions; no "share public link".

### T8 — Auth and transitional

Used by login, register, verify, reset, invite, no-access, 404, 500.

```text
Centred card (max 440 px)
Brand mark
Form or message
Secondary links
```

Rules: no app navigation; no tenant data; errors announced; password managers supported; back/forward safe; no autofocus that moves the page unexpectedly on mobile.

### T9 — Public marketing

Used by landing, product, security, architecture, legal.

```text
Public navbar (logo, links, Sign in, Start free)
Hero
Sections with honest capability status
Footer (legal, status, contact)
```

Rules: no invented logos, testimonials, metrics or badges; capability chips must come from a server manifest or be clearly static; the corpus freshness widget is optional and shows "unavailable" rather than a guess.

---

## 3. Page anatomy

### 3.1 Header

| Element | Rule |
|---|---|
| Title | One `h1`; sentence case; the object name for detail pages |
| Description | One sentence explaining the job; no marketing |
| Status chips | Server state only; maximum three; overflow into a "More" popover |
| Primary action | One; right-aligned; disabled state explains why |
| Secondary actions | In a menu when more than two |
| Meta | Period, GSTIN, run id, updated time in the context bar, not the title |

### 3.2 Context bar

Visible on Reconciliation, Compliance, Reports, and any page whose values depend on period or GSTIN.

Contents: period selector, GSTIN selector (or "All GSTINs" where valid), draft state, data-as-of time, and a "Why this context?" help affordance. Changing context:

1. Updates the URL.
2. Refetches the page data.
3. Resets selection.
4. Warns if there are unsaved edits.

It never changes context silently and never mixes periods in one view.

### 3.3 Section structure

- Sections are separated by 24–32 px and an optional `h2`.
- A section may have a description, an action, and a body.
- Cards inside a section share height per row.
- Long pages use anchored sections with a sticky in-page nav only when there are more than four sections.

---

## 4. State catalogue

Every data region must implement all applicable states. "Happy path only" is not acceptable.

### 4.1 Empty

| Type | Copy pattern | Action |
|---|---|---|
| First use | "No reconciliations yet. Import GSTR-2B and a purchase register to start." | Primary action to create |
| Filtered empty | "No exceptions match these filters." | Clear filters |
| Genuine zero | "No exceptions in this run." | Link to summary |
| Not permitted | "You do not have access to documents." | Request access |
| Not retained | "This result was processed in memory and is no longer available." | Start a new run |

Never render `0` as a value when the truth is "no data".

### 4.2 Loading

- Skeletons match the final layout and count.
- Region-level skeletons, not a full-page spinner.
- A skeleton persists for at least 300 ms to avoid flash, but never delays real content.
- Streaming uses stage labels: "Retrieving sources", "Reading sections", "Generating answer", "Checking citations". Labels map to real backend stages.
- No fake percentage.

### 4.3 Error

Anatomy: what failed, what it means, what to do, request id, retry.

| Error | Copy |
|---|---|
| Network | "Could not reach the server. Check your connection and try again." |
| 401 | "Your session expired. Sign in to continue." Preserve non-sensitive draft. |
| 403 | "You do not have permission to do this. Required: Reviewer role." |
| 404 | "We could not find that record. It may have been removed or you may not have access." |
| 409 | "This record changed while you were working. Reload to see the latest version." |
| 422 | Field errors plus "Check the highlighted fields." |
| 429 | "Too many requests. Try again in {n} seconds." |
| 502 model | "The language model is unavailable. Your question was not answered." |
| 503 dependency | "A required service is unavailable. Try again shortly." |
| 500 | "Something went wrong. Reference {request id}." |

Rules: no stack traces, no internal hostnames, no raw exception text in the UI; errors are announced with `role="alert"`; retry preserves inputs; repeated failure offers a support path with the request id.

### 4.4 Permission denied

- In-shell page, not a blank screen.
- Names the missing permission in human terms and the current role.
- Offers "Request access" only when a real request mechanism exists; otherwise "Contact your administrator".
- Fetches no data and shows no counts.
- Cross-tenant resources return 404 instead.

### 4.5 Success

- Inline confirmation near the action, plus an audit reference when a decision was recorded.
- Toasts are supplementary; the page itself shows the new state.
- No confetti, no celebratory animation for financial actions.
- A success message never claims more than occurred ("Draft saved", not "Return filed").

### 4.6 Partial and stale

- Partial batch: per-item results table; summary states succeeded and failed counts.
- Stale data: banner "Last updated {time}. Live updates paused." with refresh.
- Stale evidence: approval blocked with "Evidence changed since review".
- Degraded dependency: navbar chip plus the affected page's inline notice.

---

## 5. Interaction rules

### 5.1 Navigation

- Sidebar click navigates without full reload; the content region shows a top progress bar only after 300 ms.
- Browser back restores scroll and filters where the URL encodes them.
- The active sidebar item is derived from the route, not click state.
- An unsaved-changes guard applies to forms and wizards; it never blocks read-only navigation.
- External links open in a new tab with an accessible warning; internal links stay in the app.
- The logo goes to Overview (authenticated) or landing (public).

### 5.2 Search and filters

- Filters apply immediately for selects and chips; text search applies on Enter or 300 ms debounce.
- Active filters are visible as removable chips.
- "Clear all" is always available when any filter is active.
- Filters persist in the URL and across back navigation.
- Filter options that the user cannot access are not shown.
- Search results never include amounts in the result row.
- Global search is disabled with an explanation when the server endpoint is absent.

### 5.3 Selection and bulk actions

- Checkbox selection is explicit; select-all applies to the current page, with a link to select all matching the filter only when the server supports it.
- The bulk bar replaces the page header actions and states the count.
- Destructive bulk actions require typed confirmation and report per-item outcomes.
- Selection clears on filter change and on navigation.

### 5.4 Forms

- Validate on blur and on submit; never on every keystroke.
- Show an error summary at the top with links to fields when there are more than two errors.
- Focus the first invalid field on submit.
- Preserve values on failure.
- Disable submit only for invalid or in-flight states, and explain why.
- Autosave is used only in long-form workspaces and must indicate saved time; financial decisions never autosave.
- "Cancel" returns to the prior state after confirmation if there are changes.

### 5.5 Destructive actions

| Action | Confirmation |
|---|---|
| Delete a saved answer | Modal naming the answer |
| Revoke an export link | Modal naming the export and recipients |
| Supersede a run | Reason required; states old run becomes read-only |
| Deactivate a GSTIN | States effect on period selectors; history remains |
| Suspend a user | States immediate access loss |
| Discard a draft | Reason required; audited |
| Remove a member | Last-Owner protection; states reassignment needs |

Approval and sign-off use attestation modals, not generic confirmations.

### 5.6 Streaming AI

- Passages render before or with the first token.
- A visible "Stop" control cancels the stream; partial text is labelled incomplete.
- The composer stays enabled for a new question only after the stream ends or is stopped.
- Citation chips appear as soon as the audit completes; during streaming, citations may be pending and are labelled so.
- If the stream fails, the partial text remains with an error banner and retry; it is never presented as complete.
- Auto-scroll follows tokens only while the user is at the bottom; scrolling up pauses it and shows "Jump to latest".

### 5.7 Live updates

- Allowed on processing queues, jobs and activity.
- Polling interval ≥ 5 s while active; stops when the tab is hidden.
- A "Live" indicator is textual and shows last update time.
- Updates never reorder a table under the user's cursor; new rows are announced with a count and an option to show them.
- No live updates on financial totals without an explicit refresh, to avoid mid-review changes.

### 5.8 Keyboard

| Shortcut | Action |
|---|---|
| `⌘K` / `Ctrl+K` | Global search |
| `G` then `O` | Go to Overview |
| `G` then `R` | Go to Reconciliation |
| `G` then `D` | Go to Documents |
| `?` | Shortcut help |
| `Esc` | Close overlay, cancel selection |
| `↑` / `↓` | Move list selection |
| `Enter` | Open selected |
| `Space` | Toggle selection |
| `Alt+←` | Back within app history |

Shortcuts are disabled while typing in inputs and are documented in the help drawer. They never trigger a destructive action.

### 5.9 Notifications

- The bell shows unread count; opening the drawer does not mark all read.
- Each item states the event, object and time; clicking navigates to the object if permission still holds.
- Email notifications are opt-in per category and never contain amounts or invoice numbers.
- A notification failure is visible in System jobs, not silently dropped.

### 5.10 Session

- Warning at 25 minutes idle with "Stay signed in" and "Sign out".
- At 30 minutes, the session ends and the login page states why.
- Unsaved non-sensitive form data may be preserved in session storage; sensitive data is not.
- Organisation switch flushes cached data and closes drawers.
- Role change mid-session re-evaluates permissions on the next request and may show a permission notice.

---

## 6. Data display rules

| Data | Rule |
|---|---|
| Money | Decimal string; two decimals; Indian grouping; unit stated; never abbreviated in tables; KPI may abbreviate with exact value on focus |
| Percentages | One decimal; denominator visible; no percentage without a sample size |
| Dates | Display `DD MMM YYYY`; timestamps `DD MMM YYYY, HH:mm IST`; API in UTC; effective dates show "in force" state |
| Period | `YYYY-MM` with a human label ("April 2026"); financial year `2026-27` |
| GSTIN | Full in detail views for permitted roles; masked in lists for non-admin roles; never in URLs |
| Invoice numbers | Masked by default in lists; full in detail with permission; never in logs |
| Status | Chip with text and icon; server state; no inferred status |
| Evidence | Source title, section, effective dates, hash, verification state |
| Calculation | Trace with inputs, operation and output; read-only |
| Missing | Em dash plus "Not computed" or "Not available"; never zero |
| Masked | `••••••` plus accessible "hidden by permissions" |
| Draft | Persistent amber chip and watermark; export filename includes `DRAFT` |

### 6.1 Tables

Column rules:

- First column is the object identity; last column is actions.
- Sort indicator and `aria-sort` match.
- Numeric alignment right; text left; status centre-left with text.
- Row height 44 px; compact 36 px only for dense audit/job lists.
- Hover reveals row actions but focus also reveals them.
- Long text truncates with a tooltip that is keyboard accessible.
- No nested scrolling inside a page scroll.
- Virtualise above 200 rows; preserve selection across virtualisation.

### 6.2 Charts

- Every chart names its period, basis and source beneath it.
- No chart of a single data point.
- No dual axes.
- Threshold lines are labelled.
- Missing periods are gaps, not zero.
- Hover and focus show exact values; a table alternative exists.

---

## 7. Responsive behaviour

| Width | Shell | Tables | Detail | Forms | Charts |
|---|---|---|---|---|---|
| ≥ 1440 | Sidebar 264 | Full | Side panel 420 | Two-column where logical | Full |
| 1280–1439 | Sidebar 264, tighter gutters | Full | Panel 400 | Two-column | Full |
| 1024–1279 | Rail 72 | Priority columns | Panel 360 or route | Two-column | Full, legend below |
| 768–1023 | Drawer | Cards | Route | One column | Horizontal scroll for matrices only |
| < 768 | Drawer + sticky context | Cards | Route | One column, 16 px gutter | Stacked, direct labels |

Rules:

- Primary actions remain reachable without scrolling horizontally.
- The sticky decision bar respects the safe area on iOS.
- Modals become full-screen sheets below 768 px.
- The sidebar drawer is a dialog with a focus trap; closing returns focus to the hamburger.
- The context bar remains visible on scroll for financial pages.
- Print and PDF exports use the report template, not the responsive shell.

---

## 8. Accessibility specification

### 8.1 Structure

- Skip link to `#main`.
- One `h1`, ordered headings, landmarks.
- Page title updates on route change and announces once.
- Route changes move focus to the `h1` or main region without scrolling unexpectedly.
- Breadcrumb is a `nav` with `aria-label="Breadcrumb"`.

### 8.2 Components

| Component | Requirement |
|---|---|
| Sidebar | `nav` with group labels; current item `aria-current="page"`; collapsible state announced |
| Tabs | Roving tabindex; arrow keys; `aria-selected`; panel association |
| Combobox | `aria-expanded`, `aria-controls`, `aria-activedescendant`; type-ahead |
| Table | Caption, header scope, sort state, row selection checkboxes labelled |
| Dialog | `role="dialog"`, `aria-modal`, labelled title, focus trap, return focus |
| Drawer | Same as dialog when modal; non-modal drawers do not trap |
| Toast | `role="status"` for success, `alert` for errors; not the only notification |
| Citation chip | Button with accessible name "Source S1, section 16"; opens panel |
| Money | Accessible label includes currency and whether masked |
| Status chip | Text label included, not colour-only |
| Chart | Figure with caption and table alternative |
| Stepper | `aria-current="step"`; completed steps announced |
| File upload | Native input reachable; drag is an enhancement |

### 8.3 Forms and errors

- Labels are programmatically associated.
- Required is conveyed in text and `aria-required`.
- Help text linked via `aria-describedby`.
- Errors linked to fields and summarised at the top.
- Error summary receives focus after submit.
- No CAPTCHA in the first release; honeypot and rate limiting are invisible to users.

### 8.4 Motion and timing

- Honour reduced motion.
- No time limit on reading an answer or completing a review, except session expiry with a warning.
- Streaming can be stopped.
- Auto-dismiss toasts pause on hover and focus; errors do not auto-dismiss.

### 8.5 Session and authentication accessibility

- Password fields allow paste and password managers.
- MFA codes accept spaces and are not time-pressured beyond token validity; an expired code has a clear retry.
- Session warning is announced and keyboard operable.
- Sign-out is reachable from the profile menu by keyboard.

---

## 9. Performance and perceived performance

| Budget | Target | Note |
|---|---|---|
| First contentful paint (app shell) | ≤ 1.5 s on a mid-tier device and warm cache | No hero images in the app |
| Route chunk load | ≤ 300 ms p75 | Route-level code splitting |
| Interaction to next paint | ≤ 200 ms p75 | Avoid heavy re-renders in tables |
| Table first page | ≤ 500 ms after API response | Virtualise large sets |
| AI first token | Backend dependent; UI shows stages | No fabricated progress |
| Layout shift | CLS ≤ 0.05 | Skeleton dimensions fixed |
| Bundle | Initial JS ≤ 250 KB gzip | Exclude chart library from initial route |

Rules:

- Skeletons reserve space.
- Prefetch only the routes the user is likely to open (next tab in a wizard, detail on row hover after 150 ms).
- Images are lazy; there are no decorative hero images in the app.
- No blocking third-party scripts in the app; analytics, if any, is consent-aware and never receives financial content.

---

## 10. Role experience

Role profiles are PROPOSED until the authorisation model exists. Each description below is the intended experience, and each is enforced server-side, not by hiding UI.

### 10.1 Owner

- **Lands on:** Overview, organisation-wide, all GSTINs.
- **Primary jobs:** governance configuration, approval oversight, risk.
- **Navigation emphasis:** Overview, Governance, Administration; System read-only.
- **Can:** configure organisation, roles and policy; approve when not preparer or reviewer; view all periods.
- **Cannot:** approve own work; bypass separation of duties; edit calculated amounts.
- **Home widgets:** approvals overdue, controls failing, members without MFA, GSTIN verification gaps.

### 10.2 Administrator

- **Lands on:** Overview or Administration.
- **Primary jobs:** users, roles, GSTINs, integrations, retention.
- **Navigation emphasis:** Administration, Overview.
- **Can:** invite and suspend users, assign roles within policy, configure integrations and retention.
- **Cannot:** approve returns by default; view financial detail unless separately granted; remove the last Owner.
- **Home widgets:** pending invitations, MFA coverage, integration failures, last-Owner warning.

### 10.3 Finance Manager

- **Lands on:** Overview filtered to their GSTINs.
- **Primary jobs:** period close, reconciliation ownership, exception resolution, draft preparation.
- **Navigation emphasis:** Reconciliation, GST Compliance, Reports, Documents.
- **Can:** run reconciliation, resolve exceptions, prepare drafts, export within policy.
- **Cannot:** sign off their own run; approve their own draft; change roles.
- **Home widgets:** open exceptions, runs awaiting review, drafts due, documents awaiting review.

### 10.4 GST Practitioner

- **Lands on:** AI Assistant or Overview.
- **Primary jobs:** legal research, cited positions, ITC eligibility interpretation.
- **Navigation emphasis:** AI Intelligence, Knowledge Intelligence, GST Compliance (read).
- **Can:** ask, save research, inspect sources and retrieval, read compliance.
- **Cannot:** run reconciliation, approve, or change financial data unless also granted those roles.
- **Home widgets:** recent research, corpus freshness, unanswered questions, saved answers.

### 10.5 Accountant

- **Lands on:** Documents or Reconciliation.
- **Primary jobs:** upload, correct extraction, import registers, resolve data exceptions.
- **Navigation emphasis:** Documents, Reconciliation, AI Assistant.
- **Can:** upload, correct fields with reasons, start runs, resolve data-level exceptions.
- **Cannot:** sign off, approve, export raw data without permission, change roles.
- **Home widgets:** processing queue, review queue, assigned exceptions, failed imports.

### 10.6 Reviewer

- **Lands on:** My Tasks or Approval Centre.
- **Primary jobs:** verify evidence, sign off runs and drafts, return for correction.
- **Navigation emphasis:** Overview, Governance, Reconciliation review, Compliance review.
- **Can:** review, sign off, request correction, read evidence.
- **Cannot:** approve the same artefact they reviewed where policy forbids; prepare and sign off the same artefact.
- **Home widgets:** awaiting review, overdue, returned items, evidence gaps.

### 10.7 Approver

- **Lands on:** Approval Centre.
- **Primary jobs:** final four-eyes approval, rejection with reason.
- **Navigation emphasis:** Governance, Compliance.
- **Can:** approve or reject artefacts where not preparer or reviewer.
- **Cannot:** approve own preparation; edit amounts; bypass evidence checks.
- **Home widgets:** pending approvals, overdue, recent decisions, separation-of-duties warnings.

### 10.8 Read-only Auditor

- **Lands on:** Governance Overview or Audit Log.
- **Primary jobs:** inspect decisions, evidence, traces and exports without altering anything.
- **Navigation emphasis:** Governance and Audit, Reports (read), Knowledge (read), System health/evaluation (read).
- **Can:** read audit events, decisions, traces, reports and health.
- **Cannot:** create, edit, approve, run jobs, export raw invoice rows unless policy explicitly allows, or download identity data.
- **Home widgets:** recent decisions, audit coverage, exports, access anomalies.
- **Special rule:** every action control is absent or disabled with a reason; the server rejects writes.

### 10.9 Platform Operator (deployment role, not an organisation role)

- **Lands on:** System Overview.
- **Primary jobs:** health, ingestion, evaluation, model configuration, jobs.
- **Can:** operate the deployment, run ingestion and evaluation, inspect logs and configuration.
- **Cannot:** read tenant financial content; approve tenant artefacts; change tenant roles.
- **Home widgets:** readiness, queue depth, evaluation gate, corpus freshness, failed jobs.

### 10.10 Role-switch and multi-role users

- A user may hold different roles in different organisations; the organisation switcher changes the experience completely.
- A user may hold more than one role in one organisation only if the authorisation model supports it; the union of permissions applies, except separation-of-duties rules, which are never waived by holding more roles.
- The profile menu always shows the current role set; the UI never lets a user "preview" another role without an audited impersonation feature (not proposed).

---

## 11. Public site UX

### 11.1 Landing

- Hero states the category and the dual-engine distinction in one sentence.
- Primary call to action: "Start free" or "Sign in"; no "Book a demo" unless a real scheduling path exists.
- Capability section uses status chips: Available, Planned, Requires integration.
- Trust section: "Information, not tax advice", "Drafts only, never files", "Documents processed in memory" with the spooling caveat, "No filing integration".
- Corpus freshness comes from `/ready` when reachable; otherwise "Corpus status unavailable".
- No fabricated customer logos, counts, uptime or benchmark numbers.
- Footer: Product, Security, Architecture, Legal, Status, Contact. Status link is shown only if a status page exists.

### 11.2 Security and privacy

Must state the current truth, not the target:

- Reconciliation is per-request and ephemeral.
- Uploads up to about 1 MB stay in memory; larger files up to 5 MB may spool to host temp; production requires tmpfs.
- Ask logs store questions, answers and retrieved references; feedback attaches to them.
- There is no authentication in the current build, so no tenant claim is made until the identity gate ships.
- Tenant isolation is a design requirement and is not yet implemented.
- There is no filing integration.

### 11.3 Architecture page

Read-only explanation of the dual engines, with the same diagrams as the architecture document. Public version omits internal hostnames, model endpoints, keys and operational details.

### 11.4 Legal

Versioned terms and privacy with an effective date and a change log. Acceptance is recorded at registration and re-requested on material change.

---

## 12. Onboarding UX

Twelve steps (journey B1–B12) using template T3.

| Concern | Rule |
|---|---|
| Progress | "Step {n} of 12" plus step names; resumable |
| Validation | Inline on blur; blocking on continue; server-side on save |
| GSTIN | Format and mod-36 check locally; never labelled verified without an integration |
| Verification unavailable | `FORMAT_ONLY` chip plus explanation; no simulated success |
| Financial year | Defaults to April; cannot overlap approved periods |
| Team | Optional; explains that four-eyes needs at least two active members |
| Roles | At least one Owner; cannot remove the last Owner |
| Review | Summary of every step with edit links |
| Completion | Creates organisation, redirects to Overview with a first-run checklist |
| Abandonment | Progress saved; email reminder only if email is configured and opted in |

First-run checklist items are derived from real records, not clicks: upload a register, import GSTR-2B, run reconciliation, open the draft, invite an approver.

---

## 13. Error and empty copy catalogue

| Context | Copy |
|---|---|
| No documents | "No documents yet. Upload a PDF or CSV to start extraction." |
| Scanned PDF | "This PDF has no text layer. OCR is not available in this build." |
| Oversized upload | "This file is larger than 5 MB. Reduce it and try again." |
| No reconciliation | "No reconciliation for April 2026. Import GSTR-2B and your purchase register to start." |
| Run unsigned | "This run is not signed off. A reviewer must sign it off before a GSTR-3B draft can use it." |
| Blocking validation | "This draft cannot be submitted. {n} blocking errors need attention." |
| Self-approval | "You prepared this artefact, so you cannot approve it. Separation of duties requires a different approver." |
| Model unavailable | "The language model is unavailable. Your question was not answered. Reference {id}." |
| Insufficient evidence | "The indexed sources do not support an answer to this question. Closest sections are shown below." |
| Permission | "This page requires the Reviewer role. Your current role is Accountant." |
| Cross-tenant | "We could not find that record." |
| Retention | "This result was processed in memory and is no longer available." |
| Export expiry | "This download link expired. Generate a new export." |
| Filing | "Filing is not available. Export the draft and file it on the GST portal." |

Forbidden: "Oops", "Something went wrong" without a reference, "Contact support" without a path, "Try again later" as the only guidance.

---

## 14. UX acceptance criteria

1. A first-time user can identify every available capability and every unavailable one without opening a menu.
2. No screen displays a financial value that cannot be traced to a deterministic source.
3. Every destructive or approval action names the object and the consequence before confirmation.
4. Every async region has empty, loading, error and permission states.
5. Keyboard-only operation completes the primary task on every page template.
6. A 320 px viewport remains usable for every page, with no horizontal scroll for primary content.
7. Reduced-motion and 200% zoom do not hide content or actions.
8. A session expiry never loses a financial decision in progress without warning.
9. An API outage produces a named, actionable error and preserves entered data.
10. No page contains an invented metric, logo, testimonial, benchmark or statutory rate.
11. Role experiences match the permission matrix, and the server rejects actions hidden by the UI.
12. The Auditor can read the full evidence chain and cannot mutate anything.

---

*End of UI/UX specification. All templates, states and role experiences are PROPOSED; the running product is the four-tab `/ui` page described in the blueprint.*
