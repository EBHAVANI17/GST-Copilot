# 31. Month-end close: a traced workflow from two files to a reviewed close pack

Date: 2026-12-11
Status: Accepted

## Context

Reconciliation (ADR 0020), explanations (ADR 0026) and the Table 4 draft (ADR 0027)
answer separate questions. An accountant's month-end ITC work strings them together and
adds what the endpoints did not: how much ITC is at risk, which suppliers to chase, what
is due when, and a summary the business owner can read.

## Decision

`agent/close.py` runs the close as six named steps and yields each as it finishes:

1. **validate**: row counts, return period, GSTIN check characters, duplicates
2. **reconcile**: the deterministic matcher (ADR 0020)
3. **assess**: ITC in books, net ITC (Table 4(C)), ITC at risk and its share, the
   statutory dates (GSTR-1 on the 11th, GSTR-2B on the 14th, GSTR-3B on the 20th of the
   next month, and the s.16(4) time limit of 30 November after the financial year)
4. **draft**: GSTR-3B Table 4 (ADR 0027)
5. **plan**: prioritised actions with the GSTR-3B row, the citation and who acts
   (supplier, books or review), plus one follow-up note per supplier listing its
   invoices and the tax at stake
6. **summarise**: a short summary for the owner

The LLM only writes step 6, and its text is kept only if every number in it is one the
code computed; otherwise a template summary is used and the reason is returned
(`narrative_rejected`). "Deterministic rules decide; a model only explains" (ADR 0019).

Endpoints: `POST /close` (JSON), `POST /close/stream` (server-sent events: one `step`
per finished step, then `done`), and `POST /close/demo` on generated data with hard
cases, so the workflow can be shown without real books. Each run is audited with the
file digests (ADR 0030). The UI gained a Month-end Close tab that shows the steps live.

Nothing is filed or sent. Supplier notes are drafts for the user to send.

## Consequences

- One call produces what an accountant needs for the month, with each figure traceable
  to a step and an invoice.
- Due dates are the defaults for monthly filers; extensions notified by CBIC override
  them and are not read yet (the response says so).
- The number check rejects a correct summary that rounds or reformats a figure; the
  template takes over, which is the safe failure.
