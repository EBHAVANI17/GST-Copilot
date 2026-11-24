# GST Copilot 2.0 — Design System

| Field | Value |
|---|---|
| Document state | DESIGN DELIVERABLE — tokens and rules; no component is implemented |
| Prepared | 2026-11-05 |
| Direction | Navy and charcoal chrome, white working surfaces, indigo/violet action, cyan for intelligence, emerald/amber/red for status |
| Typeface | Inter (UI), JetBrains Mono (identifiers and traces) |
| Target | WCAG 2.2 AA, keyboard complete, reduced-motion safe, 44 px touch targets |
| Existing UI | The four-tab `/ui` page uses its own small CSS file; it is not this design system and is not required to adopt it before `/app` parity |

The design system must make a financial operations system feel calm and controlled. Colour carries meaning, not decoration. Every visual signal maps to a state the backend actually owns.

---

## 1. Colour

### 1.1 Primitive palette

| Token | Hex | Use |
|---|---|---|
| `navy-950` | `#070C1A` | Sidebar deepest background, public hero |
| `navy-900` | `#0B1224` | Sidebar background, primary chrome |
| `navy-800` | `#111B33` | Sidebar hover, dark surfaces |
| `charcoal-900` | `#14181F` | Text on light, public footer |
| `charcoal-700` | `#2A323F` | Secondary dark chrome |
| `slate-950` | `#0F172A` | Primary text |
| `slate-700` | `#334155` | Strong secondary text |
| `slate-600` | `#475569` | Secondary text |
| `slate-500` | `#64748B` | Tertiary text, placeholders |
| `slate-400` | `#94A3B8` | Disabled icons, muted borders |
| `slate-300` | `#CBD5E1` | Strong borders, dividers |
| `slate-200` | `#E2E8F0` | Default borders |
| `slate-100` | `#F1F5F9` | Subtle fill, table header |
| `slate-50` | `#F8FAFC` | App canvas |
| `white` | `#FFFFFF` | Cards, working surfaces |
| `indigo-700` | `#4338CA` | Primary hover |
| `indigo-600` | `#4F46E5` | Primary action |
| `indigo-500` | `#6366F1` | Focus ring, active accent |
| `indigo-100` | `#E0E7FF` | Selected row, subtle brand fill |
| `indigo-50` | `#EEF2FF` | Brand wash |
| `violet-600` | `#7C3AED` | Intelligence gradient end, AI accents |
| `violet-50` | `#F5F3FF` | AI surface wash |
| `cyan-600` | `#0891B2` | Intelligence signal text |
| `cyan-500` | `#06B6D4` | Intelligence signal |
| `cyan-50` | `#ECFEFF` | Intelligence wash |
| `emerald-700` | `#047857` | Success text on wash |
| `emerald-600` | `#059669` | Success icon and bar |
| `emerald-50` | `#ECFDF5` | Success background |
| `amber-700` | `#B45309` | Warning text on wash |
| `amber-500` | `#F59E0B` | Warning icon and bar |
| `amber-50` | `#FFFBEB` | Warning background |
| `red-700` | `#B91C1C` | Danger text on wash |
| `red-600` | `#DC2626` | Danger icon and bar |
| `red-50` | `#FEF2F2` | Danger background |

Contrast requirements:

- `slate-950` on white: 17.9:1.
- `slate-600` on white: 7.5:1.
- `slate-500` on white: 4.8:1 (minimum for body small text).
- `white` on `indigo-600`: 7.0:1.
- `white` on `red-600`: 4.8:1; use `red-700` for text on light, `white` for text on solid.
- Never use `slate-400` for text; it is for disabled icons and borders only.
- Status is never encoded by colour alone: every chip has a label and icon.

### 1.2 Semantic tokens

| Token | Light value | Dark value | Meaning |
|---|---|---|---|
| `bg.canvas` | `slate-50` | `#0A0F1C` | Application background |
| `bg.surface` | `white` | `#111827` | Cards, panels |
| `bg.subtle` | `slate-100` | `#1A2233` | Table headers, inset areas |
| `bg.raised` | `white` | `#172033` | Popovers and modals |
| `bg.inset` | `#F8FAFC` (with border) | `#0D1424` | Read-only fields, code |
| `bg.overlay` | `rgba(7,12,26,0.48)` | `rgba(0,0,0,0.64)` | Scrim |
| `border.default` | `slate-200` | `#243047` | Card and input borders |
| `border.subtle` | `#EEF2F7` | `#1C2638` | Row dividers |
| `border.strong` | `slate-300` | `#33415C` | Hover, selected inputs |
| `text.primary` | `slate-950` | `#F1F5F9` | Headings, values |
| `text.secondary` | `slate-600` | `#CBD5E1` | Descriptions |
| `text.tertiary` | `slate-500` | `#94A3B8` | Metadata, help |
| `text.inverse` | `white` | `#0F172A` | On dark/solid |
| `text.disabled` | `#94A3B8` | `#64748B` | Disabled labels |
| `brand.primary` | `indigo-600` | `#818CF8` | Primary action |
| `brand.hover` | `indigo-700` | `#A5B4FC` | Hover |
| `brand.subtle` | `indigo-50` | `#1E1B4B` | Selected nav, wash |
| `brand.on` | `white` | `#0B1224` | Text on brand |
| `intelligence.signal` | `cyan-500` | `#22D3EE` | AI/retrieval signal |
| `intelligence.wash` | `cyan-50` | `#083344` | AI panels |
| `status.success` | `emerald-600` | `#34D399` | Verified, matched, approved |
| `status.success.bg` | `emerald-50` | `#052E22` | Success chip |
| `status.warning` | `amber-500` | `#FBBF24` | Needs attention |
| `status.warning.bg` | `amber-50` | `#3A2503` | Warning chip |
| `status.danger` | `red-600` | `#F87171` | Blocking, failed, denied |
| `status.danger.bg` | `red-50` | `#3B0A0A` | Danger chip |
| `status.info` | `#2563EB` | `#60A5FA` | Neutral information |
| `status.info.bg` | `#EFF6FF` | `#0B2447` | Info chip |
| `focus.ring` | `indigo-500` | `#A5B4FC` | Focus outline |
| `overlay.scrim` | `bg.overlay` | `bg.overlay` | Modal/drawer scrim |

Dark mode is specified but not required for the first release. If it ships, it must be verified for contrast; the current `/ui` theme toggle is not evidence that `/app` supports dark mode.

### 1.3 Colour usage rules

| Surface | Rule |
|---|---|
| Sidebar | Navy, white text, indigo active indicator, no gradients except the intelligence group marker |
| Page canvas | `slate-50`; cards white; never more than two neutral levels per screen |
| Primary button | Indigo solid; one per page region |
| Secondary button | White with border; neutral text |
| Destructive button | Red solid only for irreversible actions; otherwise red outline |
| AI surfaces | Cyan wash and cyan left rule; the AI label is textual, not colour-only |
| Money | Never coloured by sign; use explicit minus and parentheses only in exports; variance may use emerald/red with a label |
| Status chip | Wash background, dark text, 16 px icon, text label |
| Charts | Brand indigo for primary series; cyan for AI/retrieval; slate for context; status colours reserved for status |
| Draft | Amber chip plus diagonal watermark; not red, because a draft is normal, not an error |

---

## 2. Typography

### 2.1 Families

```css
--font-sans: "Inter", ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
--font-mono: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
```

- Inter is self-hosted with `font-display: swap`; no third-party font request in production.
- Financial figures use `font-variant-numeric: tabular-nums lining-nums`.
- Identifiers, hashes, trace ids and code use the mono family at 12–13 px.
- No decorative display typeface.

### 2.2 Scale

| Token | Size / line-height | Weight | Use |
|---|---|---|---|
| `text.display` | 40 / 48 | 600 | Public hero only |
| `text.h1` | 32 / 40 | 600 | Page title |
| `text.h2` | 24 / 32 | 600 | Section title |
| `text.h3` | 20 / 28 | 600 | Card title, modal title |
| `text.h4` | 16 / 24 | 600 | Subsection, table group |
| `text.body-lg` | 16 / 26 | 400 | Long-form public copy |
| `text.body` | 14 / 22 | 400 | Default UI |
| `text.body-strong` | 14 / 22 | 600 | Emphasis, values |
| `text.small` | 13 / 20 | 400 | Secondary metadata |
| `text.caption` | 12 / 16 | 500 | Chips, labels, table meta |
| `text.micro` | 11 / 16 | 600 | Uppercase group labels; never for content |
| `text.money-lg` | 28 / 36 | 600 | KPI value |
| `text.money` | 14 / 22 | 500 | Table amounts |

Letter spacing: `-0.02em` for display and h1, `-0.01em` for h2–h4, `0` for body, `0.04em` uppercase for micro labels. Never justify text.

### 2.3 Numeric presentation

- Group with Indian digit grouping for display (`12,34,567.89`) and state the format in exports.
- Always two decimals for money.
- Negative values use a leading minus for display and parentheses in accounting exports, never both.
- Percentages show one decimal and the denominator in the tooltip or adjacent caption.
- Ratios show numerator and denominator in the caption, for example "900 of 1,200 invoices".
- Never round a value in a way that changes a decision; if abridged, show the exact value on focus or in the detail panel.

---

## 3. Spacing, sizing and layout

### 3.1 Spacing scale

`0, 1=4, 2=8, 3=12, 4=16, 5=20, 6=24, 8=32, 10=40, 12=48, 16=64, 20=80, 24=96` px.

Rules: 4 px grid; component padding 12–16; card padding 20–24; section gap 24–32; page gutter 32 (desktop) / 24 (tablet) / 16 (mobile); form field vertical gap 20; label-to-input 6.

### 3.2 Fixed sizes

| Token | Value |
|---|---|
| Navbar height | 64 px |
| Context bar height | 44 px |
| Sidebar expanded | 264 px |
| Sidebar rail | 72 px |
| Page max width | 1440 px |
| Reading column max | 760 px |
| Detail panel | 420 px (desktop), 360 px (tablet) |
| Drawer | 480 px (default), 640 px (wide) |
| Modal | 480 / 640 / 800 px |
| Button heights | 28 (xs), 32 (sm), 36 (md), 40 (lg) |
| Input height | 36 px default, 40 px on auth pages |
| Table row | 44 px default, 36 px compact |
| Icon sizes | 16, 20, 24 px; 1.5 px stroke |
| Touch target | 44 × 44 px minimum on touch |
| Avatar | 28 / 32 / 40 px |

### 3.3 Radius

`radius-sm 6`, `radius-md 8`, `radius-lg 12`, `radius-xl 16`, `radius-2xl 24`, `radius-full 9999`.

Use: inputs and buttons 8; cards 12; modals 16; chips 999; tables use 12 on the container and 0 on rows; images 8.

### 3.4 Borders

- Default 1 px `border.default`.
- Emphasis 1 px `border.strong`.
- Focus 2 px `focus.ring` with 2 px offset.
- Selected row uses a 3 px indigo inset bar plus `brand.subtle`; never colour alone.
- No heavy shadows as borders.

---

## 4. Elevation and shadow

| Level | Token | CSS | Use |
|---|---|---|---|
| 0 | `shadow-none` | none | Flat table rows, inline sections |
| 1 | `shadow-xs` | `0 1px 2px rgba(15,23,42,.06)` | Inputs, chips |
| 2 | `shadow-sm` | `0 1px 3px rgba(15,23,42,.08), 0 1px 2px rgba(15,23,42,.04)` | Cards |
| 3 | `shadow-md` | `0 4px 12px rgba(15,23,42,.08)` | Dropdowns, popovers |
| 4 | `shadow-lg` | `0 12px 24px -8px rgba(15,23,42,.16)` | Drawers, modals |
| 5 | `shadow-xl` | `0 24px 48px -12px rgba(15,23,42,.24)` | Command palette, onboarding |
| Focus | `shadow-focus` | `0 0 0 2px #fff, 0 0 0 4px #6366F1` | Keyboard focus |

Elevation communicates layering, not importance. A KPI card never uses level 4.

---

## 5. Breakpoints and grid

| Name | Min width | Columns | Gutter | Margin |
|---|---|---|---|---|
| `xs` | 0 | 4 | 16 | 16 |
| `sm` | 640 | 4 | 16 | 20 |
| `md` | 768 | 8 | 20 | 24 |
| `lg` | 1024 | 12 | 24 | 24 |
| `xl` | 1280 | 12 | 24 | 32 |
| `2xl` | 1440 | 12 | 32 | 32 |
| `3xl` | 1728 | 12 | 32 | 48 |

Container: max 1440 with centred content; dashboards may use the full width; reading views cap at 760 for prose (public legal pages, documentation).

Grid rules: KPI cards 4-up ≥ 1280, 2-up 768–1279, 2-up on mobile with compact type; list-detail splits 60/40 at ≥ 1280, 55/45 at 1024–1279, single column below 1024 with detail as a route.

---

## 6. Motion

| Token | Value | Use |
|---|---|---|
| `duration-fast` | 120 ms | Hover, focus, chip |
| `duration-base` | 180 ms | Drawer, dropdown, tab |
| `duration-slow` | 240 ms | Modal, page transition |
| `ease-standard` | `cubic-bezier(.2,0,0,1)` | Default |
| `ease-exit` | `cubic-bezier(.4,0,1,1)` | Dismissal |

Rules:

- `prefers-reduced-motion: reduce` removes transforms and streaming cursor animation; opacity changes remain at ≤ 120 ms.
- No looping animation except a processing indicator that represents a real active job.
- Skeleton shimmer is subtle and stops under reduced motion.
- Streaming text must not shift layout; reserve height or use a scroll container.
- Never animate monetary values counting up.

---

## 7. Iconography and imagery

- Lucide icons, 1.5 px stroke, currentColor.
- Icons always accompany a text label in navigation and status; icon-only controls require `aria-label` and a tooltip.
- Group icons: Overview `layout-dashboard`, AI `sparkles`, Documents `files`, Reconciliation `git-compare-arrows`, Compliance `landmark`, Reports `chart-no-axes-combined`, Knowledge `library`, Governance `shield-check`, Administration `settings`, System `activity`.
- No emojis anywhere in the product UI, emails or exports. The current UI test enforces this for `/ui`.
- No stock photography of handshakes, generic offices or fake dashboards. Public pages may use abstract geometric line art derived from the dual-engine concept.
- Logos and customer marks are never fabricated.

---

## 8. Core components

### 8.1 Buttons

| Variant | Appearance | Use | Rules |
|---|---|---|---|
| Primary | Indigo solid | One dominant action per region | Never two primaries side by side |
| Secondary | White, border | Supporting actions | Default for most actions |
| Ghost | Transparent | Toolbar, table row actions | Hover fill only |
| Destructive | Red solid | Irreversible delete/revoke | Requires confirmation |
| Destructive outline | Red border | Reversible-but-risky | Confirmation still required |
| Link | Indigo text | Navigation inside prose | Underline on hover and focus |

States: default, hover, active, focus-visible, loading, disabled. Loading keeps the label width and shows a spinner plus "Working…"; it never changes to an icon-only button. Disabled buttons expose the reason via tooltip and adjacent text.

### 8.2 Form controls

- Label above input, 6 px gap; required marker is the word "Required" in the label's assistive text, not an asterisk alone.
- Help text below, `text.small`; error replaces help text and uses `role="alert"`, with `aria-describedby`.
- Inputs 36 px high, 8 px radius, 1 px border; focus 2 px indigo ring.
- Currency and quantity fields are read-only in financial contexts unless the field is a human-entered source value (for example a correction). Calculated values are never editable.
- Selects use a searchable combobox above 8 options.
- Date inputs accept `DD/MM/YYYY` display with an ISO value; the effective-date field states the timezone.
- Toggles are used only for immediate-effect settings; forms that need Save use checkboxes.
- Never use placeholder as the only label.

### 8.3 Status chip

Anatomy: 8 px dot or 16 px icon + label + optional count. Variants: neutral, info, success, warning, danger, intelligence, draft. Sizes: 20 / 24 px height. Rules: text is always present; chips are not buttons unless they open a filter, in which case they get a focus ring and a chevron.

### 8.4 Money display

- Component receives a decimal string and a currency; it never formats a float.
- Variants: `inline` (table), `kpi` (large), `delta` (with explicit sign and label), `masked` (permission), `unavailable` (em dash plus "Not computed").
- Masked values render `••••••` with a lock icon and an accessible label "Amount hidden by permissions".
- Unavailable renders "—" plus a caption, never `0.00`.

### 8.5 Tables

- Sticky header; sortable columns with `aria-sort`; row hover; selected row with inset bar.
- Column priority: identity, status, money, dates, actions.
- Numeric columns right-aligned with tabular numerals; headers right-aligned too.
- Row actions appear on hover and on focus; they are always reachable by keyboard.
- Pagination is cursor-based with "Load more" for activity and numbered pages only where the server supports totals.
- Empty, loading, error and permission states are part of the table component, not separate pages.
- Below 768 px, tables convert to a stacked definition list; no horizontal scroll for primary data. Wide financial matrices may scroll horizontally with a frozen first column and a visible scroll hint.

### 8.6 Cards and KPIs

KPI card: label, value, unit, denominator caption, optional delta with direction and comparison period, optional sparkline. Rules:

- No delta without a real comparison value.
- No sparkline with fewer than two points.
- No red/green delta without a text label ("up 4", "down 2").
- Loading shows a skeleton with the same dimensions.
- A KPI that cannot load shows "Unavailable" and a retry, not zero.

### 8.7 Navigation components

Sidebar item: 36 px height, 12 px horizontal padding, 20 px icon, 8 px gap, active state with indigo inset bar and `brand.subtle` background. Group label: 11 px uppercase, `text.tertiary`, 24 px top margin. Badge: 18 px pill, neutral or amber; count capped at "99+".

Navbar: 64 px, white surface, 1 px bottom border, breadcrumb left, search centre (max 480 px), context controls right. On scroll, a subtle shadow appears only after 8 px.

Breadcrumb: 13 px, separators as chevrons, last item `text.primary` and `aria-current="page"`, middle items truncate with a menu.

### 8.8 Overlays

| Component | Width | Behaviour |
|---|---|---|
| Dropdown | 240–320 | Anchored, closes on outside click and `Esc`, focus returns to trigger |
| Popover | 320–480 | Used for filters and quick detail; not for forms longer than 3 fields |
| Drawer | 480/640 | Right side, scrim, focus trap, `Esc`, unsaved-changes guard |
| Modal | 480/640/800 | Centred, max height 90vh, internal scroll, sticky footer |
| Command palette | 640 | `⌘K`, search input, grouped results, keyboard navigation, no financial values |
| Toast | 360 | Bottom-right, 5 s default, pauses on hover/focus, max 3 stacked, `role="status"` |

Destructive confirmation pattern: title names the object, body states the consequence and reversibility, primary button repeats the verb ("Revoke export link"), cancel is focused by default. Typed confirmation is reserved for irreversible bulk actions.

### 8.9 Data visualisation

- Bar, line, area, scatter and stacked bar only. No pie or donut charts.
- Direct labels on bars; legends only when more than three series.
- Zero baseline for bars; line charts may omit zero only when stated.
- Comparison periods use a dashed line with a legend.
- Every chart has a table alternative available via "View as table".
- Status colours follow the semantic tokens; series colours come from a categorical palette (indigo, cyan, violet, slate, emerald, amber).
- Empty chart state explains the missing data; never renders a flat zero line as if measured.
- Tooltips show exact values and denominators.

### 8.10 Specialised components

| Component | Purpose | Rules |
|---|---|---|
| Citation chip | Inline reference in an AI answer | Shows `[S1]` plus short section; opens source panel; verified/invalid icon with text |
| Passage card | Retrieval evidence | Title, section, effective dates, in-force chip, excerpt, "Open source" |
| Draft watermark | GSTR-3B and exports | Diagonal 8% amber "DRAFT — NOT FILED" plus a persistent chip |
| Calculation trace | Deterministic audit | Numbered steps, inputs, operation, output; no editable values |
| Confidence badge | Extraction fields | Band plus numeric score only when the backend supplies one; never invented |
| Evidence checklist | Approval | Item, state, source; incomplete items block the action |
| Decision timeline | Governance | Actor, role, action, time, reason; immutable |
| Diff view | Corrections and versions | Side-by-side or inline; old value struck through; reason attached |
| File dropzone | Upload | Drag and keyboard browse; per-file validation; no fake progress |
| Log viewer | System | Monospace, structured fields, level filter, virtualised |
| Step indicator | Onboarding and wizards | Step names, current, complete, error; clickable only for completed or current steps |
| Permission notice | 403 and restricted pages | Names the missing permission and current role; no data |

---

## 9. Content and voice

| Principle | Rule |
|---|---|
| Precise | "Draft — not filed", not "Almost done" |
| Honest | "Not available in this build", never a disabled button with no explanation |
| Calm | No exclamation marks, no urgency theatre |
| Specific | Name the object and consequence: "Sign off the April 2026 reconciliation for 27AAPFU0939F1ZV" |
| Non-advisory | "Information, not tax advice" on AI surfaces |
| No invented proof | No "trusted by", uptime, customer counts or benchmark claims without measured data |
| Sentence case | Buttons, headings, labels; avoid title case |
| Consistent verbs | Ask, Upload, Run, Review, Sign off, Approve, Export, Revoke |
| Errors | What happened, what it means, what to do next; include request id |
| Numbers | Indian grouping, two decimals, unit and period stated |

Forbidden copy: "AI-powered magic", "100% accurate", "bank-grade security" (unless evidenced and approved), "zero risk", "guaranteed", "filed" for a draft, "verified" for a format-only GSTIN, "real-time" when polling, "seamless".

---

## 10. Accessibility standard

Target WCAG 2.2 AA.

| Requirement | Implementation |
|---|---|
| Keyboard | Every action reachable; logical order; no keyboard trap; `Esc` closes overlays |
| Focus | Visible 2 px ring with offset; never removed; focus restored after overlay close |
| Skip link | First focusable element links to main content |
| Landmarks | `header`, `nav`, `main`, `aside`, `footer`; one `h1` per page |
| Forms | Programmatic labels, error association, error summary with links |
| Tables | Captions, `scope`, sortable `aria-sort`, row headers where meaningful |
| Status messages | `aria-live="polite"` for async results; `assertive` only for errors that block |
| Motion | Reduced-motion support; no autoplay |
| Target size | 24×24 minimum (2.2), 44×44 preferred on touch |
| Contrast | 4.5:1 text, 3:1 large text and UI boundaries |
| Colour | Never the sole carrier of meaning |
| Authentication | No cognitive puzzles; paste allowed; password managers supported; MFA alternatives |
| Timeouts | Warn before session expiry; extend option; no data loss on expiry |
| Reflow | Usable at 320 px width and 200% zoom |
| Text spacing | Survives increased line height and letter spacing |
| Charts | Text alternative and table view |
| Drag | Upload supports keyboard and file picker; no drag-only action |
| Consistent help | Help available in the same navbar position on every page |

---

## 11. Token delivery

```
src/app/design/tokens.css        CSS custom properties (source of truth)
src/app/design/tokens.ts         Typed token map for TS consumers
src/app/design/theme.css         Semantic mappings for light (and dark if approved)
tailwind.config.ts               Consumes CSS variables; no raw hex in components
```

Rules:

- Components reference semantic tokens, never primitives directly.
- No inline hex values in feature code.
- Tokens are versioned; a change to a semantic token requires a visual regression check.
- The legacy `/ui` stylesheet is not migrated into this system; the new design system applies to `/app` only.

### 11.1 Example token block

```css
:root {
  --color-bg-canvas: #F8FAFC;
  --color-bg-surface: #FFFFFF;
  --color-bg-subtle: #F1F5F9;
  --color-border-default: #E2E8F0;
  --color-text-primary: #0F172A;
  --color-text-secondary: #475569;
  --color-text-tertiary: #64748B;
  --color-brand: #4F46E5;
  --color-brand-hover: #4338CA;
  --color-intelligence: #06B6D4;
  --color-success: #059669;
  --color-warning: #F59E0B;
  --color-danger: #DC2626;

  --font-sans: "Inter", ui-sans-serif, system-ui, sans-serif;
  --font-mono: "JetBrains Mono", ui-monospace, monospace;

  --space-1: 4px;
  --space-2: 8px;
  --space-3: 12px;
  --space-4: 16px;
  --space-6: 24px;
  --space-8: 32px;

  --radius-sm: 6px;
  --radius-md: 8px;
  --radius-lg: 12px;
  --radius-xl: 16px;

  --shadow-sm: 0 1px 3px rgba(15, 23, 42, .08), 0 1px 2px rgba(15, 23, 42, .04);
  --shadow-md: 0 4px 12px rgba(15, 23, 42, .08);
  --shadow-lg: 0 12px 24px -8px rgba(15, 23, 42, .16);
  --shadow-focus: 0 0 0 2px #fff, 0 0 0 4px #6366F1;

  --navbar-height: 64px;
  --context-bar-height: 44px;
  --sidebar-width: 264px;
  --sidebar-rail: 72px;
  --page-max: 1440px;

  --duration-fast: 120ms;
  --duration-base: 180ms;
  --duration-slow: 240ms;
  --ease-standard: cubic-bezier(.2, 0, 0, 1);
}
```

---

## 12. Component acceptance criteria

1. Every component has default, hover, focus-visible, active, disabled, loading, error and empty states where meaningful.
2. No component displays a financial value as a float or a culturally ambiguous format.
3. No status is encoded by colour alone.
4. Keyboard operation is complete for tables, menus, dialogs and the command palette.
5. Reduced-motion mode removes non-essential motion and stops looping indicators.
6. Focus is never lost when an overlay closes or a row is removed.
7. Skeletons match final layout dimensions to prevent shift.
8. All copy follows the content rules and contains no fabricated proof.
9. The design tokens are the only source of colour in `/app`; a raw hex outside tokens fails review.
10. A visual regression suite covers every component in light mode before the first page ships.

---

*End of design system. No token or component is implemented; the current `/ui` remains governed by its existing stylesheet.*
