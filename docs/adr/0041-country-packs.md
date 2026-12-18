# 41. Country packs, starting with UAE VAT

Date: 2026-12-18
Status: Accepted

## Context

Firms that serve Indian businesses often also serve their Gulf entities, and every
country files a different return in a different format: India files GSTR-1 and GSTR-3B
against a GSTIN, and the UAE files VAT 201 against a TRN, by emirate, through EmaraTax.
The firm workspace (clients, tasks, maker-checker, audit trail) is the same everywhere;
the tax rules are not.

## Decision

- **Country pack** (`countries/`): one place per country for the tax and taxpayer-number
  names, how the number is checked, the currency, which returns are prepared and when
  they are due. Packs: India GST (`IN`) and UAE VAT (`AE`).
- **Clients** get a `country` (migration 0013, default `IN`, checked `IN` or `AE`). The
  `gstin` column holds the registration number for any country (a TRN for the UAE), so
  nothing else in the schema changes. The UI and API say GSTIN or TRN by country.
- **Tasks**: the calendar uses the client's pack: VAT 201 is due on the 28th day after
  the tax period, monthly or quarterly. Quarterly periods are taken to end in Mar, Jun,
  Sep and Dec; the FTA assigns each business its own stagger, which is not modelled yet.
- **VAT 201** (`countries/ae/vat201.py`, `POST /filings/vat201`):
  - Boxes 1a to 1g (standard-rated sales by emirate), 3 (reverse charge), 4 (zero
    rated), 5 (exempt), 6 (imports), 8 (totals); 9 to 11 for inputs, leaving out blocked
    input tax; 12 to 14 for net VAT, with excess credit shown as carried forward.
  - Checks: VAT not 5% of the amount, VAT on zero-rated or exempt sales, foreign TRNs.
  - Penalty estimates: AED 1,000 for a late return (AED 2,000 for a repeat within 24
    months) and 14% a year on unpaid tax for each month or part month, as Cabinet
    Decision 129 of 2025 (in force 14 April 2026) is commonly reported. Secondary sources
    disagree on details, so these are listed as assumptions with every return.
- **Shared workflow**: VAT 201 uses the same filings, approval and audit trail. There is
  no GSP for EmaraTax: the return is submitted on the portal and its reference recorded.
  Each pack refuses the other's returns.

## Consequences

- A firm manages Indian and UAE clients in one workspace, with the right return for each.
- Adding a country means a pack and a return engine; the workspace does not change.
- Not covered yet: tourist refunds (box 2), import adjustments (box 7), profit-margin
  scheme, tax groups, voluntary disclosures, and FTA staggers.
