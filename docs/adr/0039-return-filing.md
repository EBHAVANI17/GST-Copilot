# 39. Return filing: GSTR-1 JSON, maker-checker and a GSP connection

Date: 2026-12-17
Status: Accepted

## Context

GST Copilot drafted GSTR-1 tables (ADR 0033) but the firm still re-keyed them into the
portal. Firms asked for filing itself. Filing with GSTN directly needs API access
through a GST Suvidha Provider (GSP): a contract, per-call fees, and the taxpayer's OTP
for every session. We do not have a GSP contract yet.

## Decision

- **Portal JSON** (`returns/portal_json.py`): the draft becomes GSTR-1 JSON in the
  GSTN schema (`b2b`, `b2cl`, `b2cs`, `exp`, `cdnr`, `cdnur`, `nil`, `hsn` with
  `hsn_b2b`/`hsn_b2c`, `doc_issue`). The portal's "Prepare offline" upload accepts this
  file, so firms can file without retyping today, at no cost. Assumptions about the
  schema are listed with every filing.
- **Filings** (`/filings`, table `filings`, migration 0012): one GSTR-1 per client and
  month, `prepared -> approved -> uploaded -> filed`. The return JSON is kept so it can be
  downloaded again or uploaded through a GSP; the sales register is not.
- **Maker-checker**: managers approve, and not their own work, unless the firm has a
  single active member. Every step is in the audit trail.
- **ARN**: a return filed on the portal is recorded with its ARN; the client's GSTR-1
  task for that month is marked done. A filed return cannot be replaced or deleted.
- **GSP layer** (`filing/gsp.py`): the steps every GSP shares (OTP session, save, status,
  EVC OTP, file) behind one interface. `GSP_MODE=off` (default) hides it, `sandbox`
  walks through it without contacting GSTN (OTP 575757) and marks the result a practice
  run, never closing tasks. A live adapter is added per provider once the firm has a
  contract and sandbox keys to test against; GSP sessions are held in memory.

## Consequences

- Filing works today through the portal upload, with approval and ARN on record.
- Direct filing needs one adapter and the provider's keys; the screens, statuses and
  audit trail do not change.
- GSTR-3B filing, amendments (B2BA and others) and DSC signing are not covered yet.
