# ADR 0056: App shell redesign: collapsible sidebar and motion

Status: accepted (December 2026).

## Decision

The workspace's 12 sections were a row of pill tabs above the page, which wrapped
or scrolled sideways on smaller screens. They are now a left sidebar, grouped into
Workspace (Dashboard, Tasks, Clients, Notices), Tools (Research, Reconciliation,
Returns, Invoices) and Firm (Team, Audit Trail, Support, Platform).

- **Collapse:** the sidebar shrinks to icons (256 px to 76 px) with the button at its
  foot or Ctrl+B. The choice is remembered in the browser. Each item's label is its
  tooltip when collapsed.
- **Phones and tablets (under 1024 px):** the sidebar is a drawer opened from a menu
  button in the top bar, over a dimmed page; it closes on a choice, a tap outside or
  Escape. The account and status chips scroll sideways instead of overflowing.
- **Top bar:** sticky, translucent, with a hairline once the page scrolls.
- **Admin console:** its sidebar collapses the same way (68 px, Ctrl+B, remembered),
  with a dot for counts, and its phone drawer gains a dimmed backdrop.

## Motion

Pages rise in with their sections staggered; stat cards count in one after another;
the banner's text and picture replay their entrance when the section changes; cards
lift on hover; buttons press down and ripple from where they were pressed; the open
section's marker grows in. Durations are 0.2 to 0.5 s with an ease-out curve.
Everything is turned off when the device asks for reduced motion.

## Constraints kept

- No inline script or style attribute that the Content-Security-Policy (ADR 0053)
  would block: the behaviour is in `shell.js`, the styles in `shell.css`.
- Every element ID and the `nav-tab` / `data-tab` contract are unchanged, so the
  tab code, other scripts and the browser tests work as before.
- A browser test covers collapsing, remembering it after a reload, the phone drawer
  and the console's collapse.
