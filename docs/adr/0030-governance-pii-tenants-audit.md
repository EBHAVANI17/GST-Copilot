# 30. Governance: PII masking, tenant isolation and a tamper-evident audit trail

Date: 2026-12-11
Status: Accepted

## Context

GST Copilot handles a business's purchase register, its suppliers' GSTINs and free-text
questions that can carry a PAN, an Aadhaar number, a phone number or a bank account.
Before a firm (or a CA practice serving many firms) can use it, three questions need a
yes: does personal data stay out of models and logs, can one client see another's
records, and can we prove after the fact what was run on which data?

## Decision

**PII masking** (`governance/pii.py`). Questions and feedback notes are masked before
they reach the retriever, the LLM, `ask_logs` or the audit trail. Masked: e-mail, PAN,
Aadhaar (only when the Verhoeff check digit is valid), Indian mobile numbers, card
numbers (only when the Luhn check digit is valid) and bank account numbers written next
to "account" or "A/c". GSTINs are kept on purpose: they identify a business and many
questions are about one. Check digits keep amounts from being masked by mistake. The
response reports what was masked (`pii_masked`), never the values. Switch:
`PII_MASKING` (default on).

**Tenants** (`governance/tenant.py`). The `X-Tenant-ID` header names the business or
firm; it defaults to `DEFAULT_TENANT`. Its shape is checked (`[a-z0-9][a-z0-9_-]{0,62}`)
so it is safe in SQL, logs and hash input. `ask_logs` gained `tenant_id`, and feedback
can only change an ask of the same tenant. The header is trusted as given: in production
an authenticating gateway sets it from the caller's token.

**Audit trail** (`governance/audit.py`, table `audit_events`, migration 0006). Every
question, reconciliation, invoice check and month-end close appends one entry per
tenant. Each entry's SHA-256 hash covers its fields and the previous entry's hash, so
editing, inserting or deleting a past row breaks the chain from that row on.
`GET /audit/verify` recomputes the chain and names the first bad entry; its `head_hash`
can be kept elsewhere to pin the trail. Entries hold counts and SHA-256 digests of the
uploaded files and the question, never the data itself. Appends take a per-tenant
Postgres advisory lock, so concurrent requests get consecutive sequence numbers. A
failed write is logged and never fails the request (the ask_logs rule, ADR 0012).
Switch: `AUDIT_LOG_ENABLED` (default on; the API returns 503 on `/audit` when off).

## Consequences

- Personal data in a question no longer reaches the model provider or the logs.
- A CA firm can serve many clients from one deployment with separated records.
- An auditor can prove which file was reconciled on which day by hashing their copy.
- The hash chain is tamper-evident, not tamper-proof: someone with write access to the
  database can rewrite the whole chain. Publishing `head_hash` (e.g. in a monthly
  report) closes that, and is left to the operator.
- Tenant isolation depends on the gateway; without one, any caller can name any tenant.
