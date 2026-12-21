# 43. TDS pack: TAN, PAN and the Form 140 statement

Date: 2026-12-21
Status: Accepted

## Context

Firms that file GST for a business usually also run its TDS: deducting tax on payments
to contractors, professionals and landlords, depositing it by the 7th of the next month,
and filing a quarterly statement. The Income-tax Act, 2025 took effect on 1 April 2026.
TDS is now in section 393, and the quarterly statements were renumbered: Form 140
replaces Form 26Q for non-salary payments to residents, starting with Q1 of tax year
2026-27. Most mistakes in a TDS statement are the same few: a wrong rate, a missing PAN,
late deposit and late filing. Each one costs interest or a fee.

## Decision

- **TAN and PAN** (migration 0015): clients get `tan` and `pan`. A TAN is checked as
  four letters, five digits and a letter. For Indian clients the PAN is taken from the
  GSTIN (characters 3 to 12) and shown read-only. The TAN is optional and Indian only. A
  client with a TAN gets TDS tasks on the calendar.
- **Tasks**: a deposit task for the 7th of every month (30 April for March), and a
  statement task after each quarter (31 Jul, 31 Oct, 31 Jan, 31 May).
- **Form 140** (`tds/statement.py`, `POST /filings/tds140`), from a deductee register
  CSV:
  - The expected TDS for each row is worked out from the nature of the payment
    (contractor, professional or technical fees, rent, commission, interest, purchase of
    goods). The contractor rate depends on the PAN's holder type. A missing or invalid
    PAN means 20%.
  - Flags: short deduction (with 1% a month interest), deposit after the due date (1.5% a
    month), deducted but not deposited, and missing PANs. Rates and the late-filing fee
    (Rs 200 a day, capped at the TDS) are listed as assumptions on the filing.
  - The prepared JSON lists challans and deductee rows (`PANNOTAVBL` where there is no
    PAN), ready to key into the return preparation utility.
  - Quarters before Q1 2026-27 are refused, because those use Form 26Q.
- The same workflow applies as for other returns: maker-checker approval, review
  points, the working paper, the filed task closed with the token number. The GSP path
  is GST-only, so it is not offered.

## Consequences

- TDS is not filed directly: the firm prepares the file in the RPU, validates it with the
  FVU and uploads it.
- Not covered yet: salary TDS (Form 138), non-residents (Form 144), TCS (Form 143),
  thresholds, lower-deduction certificates, inoperative PANs, and Form 16A certificates.
- The rates and due dates come from secondary sources (professional firms' summaries of
  the 2025 Act). A CA should check them against the Act and the CBDT notifications
  before relying on them.
