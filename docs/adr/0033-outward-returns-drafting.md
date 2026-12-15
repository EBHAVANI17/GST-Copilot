# 33. Drafting GSTR-1 and GSTR-3B 3.1 from a sales register

Date: 2026-12-15
Status: Accepted

## Context

The reconciliation tool (M3) drafts the input tax credit side of GSTR-3B (Table 4). Firms
also spend much of each month building GSTR-1 and the outward rows of GSTR-3B from a
client's sales register. Both are mechanical sorting and summing that is easy to get
wrong by hand. The firm then keys them into the portal or its offline tool.

## Decision

- New module `returns/`. It reads one sales register CSV (template at
  `GET /returns/sales-template`) with one row per document line. Invoices, credit notes
  and debit notes all go in that one file.
- `POST /returns/outward` returns:
  - GSTR-1: B2B (with SEZ, deemed export and reverse charge flags), B2CL, B2CS (by state
    and rate), exports, credit and debit notes (registered and unregistered), nil-rated,
    exempt and non-GST, the HSN summary split into B2B and B2C, and the document summary.
  - GSTR-3B: Table 3.1 rows (a), (b), (c) and (e), and Table 3.2.
- Row (d) is inward reverse charge, so it comes from the purchase side and stays zero
  here. The response says so.
- Supplier state comes from the selected client's GSTIN, or from `supplier_state`.
- Credit notes reduce the same table as their invoice. A note against a B2CL invoice goes
  to CDNUR. A note against a B2CS supply nets into B2CS.
- Checks are warnings, never silent fixes:
  - IGST on an intra-state supply, or CGST/SGST on an inter-state one.
  - CGST that differs from SGST.
  - Tax on exempt supplies, or on exports without payment.
  - Missing HSN.
  - Gaps in a document series.
- **Unverified assumptions are parameters, listed in every response with
  `verified: false`:**
  - The B2CL invoice value limit: Rs 2,50,000, and Rs 1,00,000 from 1 August 2024, as we
    read the rule 59 amendment. A firm can override it with `b2cl_limit`.
  - The B2B/B2C split of the HSN summary.
  - Leaving outward reverse charge supplies out of 3.1(a).
- The file is processed in memory and never stored. Activity logs keep counts only.
- We do not emit the portal's offline-tool JSON. We have no verified copy of its
  schema, and a file that looks official but is wrong is worse than a CSV per table.

## Consequences

- Firms get the month's outward return draft from the file they already keep. Every
  figure traces back to `row_ids`.
- The draft is only as good as the register: wrong place of supply or supply type flows
  through. The warnings catch the common cases.
- If the B2CL limit or HSN reporting rules change, the parameters must be updated and
  re-verified.
