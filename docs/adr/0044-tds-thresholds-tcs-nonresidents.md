# 44. TDS thresholds, the firm's own rates, Form 143 (TCS) and Form 144 (non-residents)

Date: 2026-12-21
Status: Accepted

## Context

The first TDS pack (ADR 0043) treated every payment as liable, and only covered Form 140.
That raises false alarms. For example, a Rs 25,000 contractor bill below Rs 30,000 is
flagged as short deducted. It also leaves out two statements firms file every quarter:
TCS by sellers of scrap, timber, minerals and vehicles, and TDS on payments to
non-residents. The rates also change with each Finance Act, so a firm should not have
to wait for a new release to use a new rate.

## Decision

- **One engine, three schedules** (`tds/statement.py`). A `Schedule` holds a form's
  natures of payment, due dates, the no-PAN rule, interest rates, the March deposit day
  and any cess:
  - Form 140 (TDS, residents): no PAN means 20%. Interest is 1% / 1.5% a month. Due 31
    Jul / Oct / Jan / May.
  - Form 144 (TDS, non-residents): the rate in force plus 4% cess, or the treaty rate
    where the payee has a tax residency certificate (column `trc`, with `dtaa_rate`). The
    no-PAN rate does not apply where the payee gives a certificate and a foreign tax
    number. Surcharge is not added.
  - Form 143 (TCS): no PAN means twice the rate or 5%. Interest is 1% a month on both
    counts. The March deposit is due 7 April. Due 15 Jul / Oct / Jan / May.
- **Thresholds**: each nature can have a per-payment threshold, a yearly threshold, or
  tax only on the part above the yearly threshold (purchase of goods). The yearly total
  is kept per party and nature within the register, starting from the optional
  `paid_earlier_in_year` column. Rows below the threshold are counted and expect no tax.
  When the yearly threshold is crossed, earlier payments are not re-checked. This is
  stated as an assumption.
- **The firm's own rates** (migration 0016, `organizations.tds_rates`, JSON). Everyone
  can read the effective table at `GET /tds-rates`. An admin can change a nature's rate,
  holder rate or thresholds (`PUT /tds-rates/{form}/{code}`) or reset it (`DELETE`).
  Each change goes in the activity log with the built-in value. A statement prepared
  with an override names it in a warning, in its summary and in the working paper.
- **Filing**: `POST /filings/tds144` and `/filings/tcs143` run the same workflow as Form
  140: TAN required, quarters before 2026-27 refused (naming 27Q or 27EQ), approval,
  review points, working paper and token number. Form 143 JSON lists `collectees`.
- **UI**: one "Prepare TDS / TCS" drawer with the statement chosen at the top, and a
  sample register for each form. A rate table below the returns list marks the firm's
  own values with a badge that shows the built-in value.

## Consequences

- No calendar tasks for Forms 143 and 144 yet: a client has no flag saying whether it
  collects TCS or pays non-residents.
- Still not covered: salary (Form 138), TCS on overseas tour packages and LRS
  remittances, lower-deduction certificates, inoperative PANs, surcharge for
  non-residents, and the bank threshold for interest (Rs 50,000).
