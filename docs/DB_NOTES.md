# Database Operations & Schema Architecture Notes

## 1. Local Database Setup & Testing Quickstart

### Starting the pgvector Container
Run a PostgreSQL 16 container with the `pgvector` extension enabled:
```bash
docker run -d \
  --name gst-copilot-mig-db \
  -p 5435:5432 \
  -e POSTGRES_USER=gst \
  -e POSTGRES_PASSWORD=gst \
  -e POSTGRES_DB=gst_copilot \
  pgvector/pgvector:pg16
```

### Running Migrations to Head
Migrations use `psycopg` (synchronous driver) to reliably execute multi-statement DDL and trigger scripts.

> [!IMPORTANT]
> **Migration Credential Privilege Requirement:**
> Migration 0001 executes `CREATE EXTENSION vector` and Migration 0006 executes `CREATE ROLE` / `GRANT`. Therefore, `MIGRATION_DATABASE_URL` must connect as an administrative user with extension- and role-creation privileges (superuser on self-managed PostgreSQL, `rds_superuser` on AWS RDS). `gst_migrator` is defined in 0006 with `NOLOGIN` and without elevated administrative privileges; it cannot be used as the migration connection identity for initial schema deployment.

```bash
# Set MIGRATION_DATABASE_URL or DATABASE_URL pointing to the database with administrative credentials:
export DATABASE_URL="postgresql+asyncpg://gst:gst@localhost:5435/gst_copilot"
# export MIGRATION_DATABASE_URL="postgresql+psycopg://ADMIN_USER:ADMIN_PASSWORD@localhost:5435/gst_copilot"

uv run alembic upgrade head
```

### Running the Live Integration Suite
```bash
export DATABASE_URL="postgresql+asyncpg://gst:gst@localhost:5435/gst_copilot"
uv run pytest -m integration -v
```

---

## 2. Table & Schema Usage: Real Schema Audit (`\dt`)

The database contains 39 user-defined tables (plus `alembic_version`) produced across migrations 0001 through 0009.

### A. Active Application Tables (Used by Engine A RAG & Search Today)
These 3 tables are actively queried by `src/gst_copilot/rag/`:
- `statutory_documents`: Core statutory documents and acts (e.g., CGST Act, IGST Act).
- `chunks`: Chunked provisions with 1536-dim vector embeddings (`pgvector`) and full-text search indexes (`tsvector`).
- `ask_logs`: Telemetry logs of user queries, retrieved chunks, answers, latency metrics, and user feedback.

### B. Latent Schema (Migrations 0006–0009)
*Prepared for database-enforced persistence and multi-tenancy, not yet wired into the application runtime.*
- **Identity & Multi-Tenancy (Migration 0006):**
  - `tenants`, `users`, `tenant_memberships`, `tenant_membership_audit_log`, `identity_signing_keys`, `identity_assertion_nonces`.
- **Customs & Document Intelligence (Migration 0007):**
  - Tables: `documents`, `document_records`, `document_record_lines`, `document_audit_log`, `document_field_candidates`, `document_field_corrections`, `document_line_tax_components`, `document_record_tax_components`, `document_validation_issues`, `document_versions`, `document_warehousing_sales`, `duty_head_registry`, `duty_head_rule_versions`, `duty_head_tenant_legal_state`, `customs_bonded_consignments`, `customs_bonded_consignment_versions`, `customs_clearance_allocations`, `customs_consignment_duty_components`, `customs_consignment_lines`, `customs_duty_applicability`, `unit_of_measure`, `tenant_gstin_annual_returns`.
  - Stored Functions / Triggers (23 routines): `fn_enforce_document_record_line_total`, `fn_auto_compute_line_duties`, `fn_verify_boe_total_duty`, etc.
  - *Current Status:* Zero callers in `src/`. The service layer currently validates documents and calculates duty compositions in-memory.
- **Canonical Ledger & Reconciliation (Migration 0008):**
  - Tables: `canonical_invoices`, `canonical_invoice_lines`, `canonical_invoice_versions`, `canonical_invoice_events`, `canonical_tax_summaries`, `credit_debit_note_links`.
  - Stored Procedures: `sp_promote_document_record_to_canonical`, `sp_reverse_canonical_ledger_entry`.
  - *Current Status:* Zero callers in `src/`. The application uses an in-memory immutable ledger engine; database promotion procedures are inactive.
- **Period Reviews & Finalization Locks (Migration 0009):**
  - Tables: `period_finalization_locks`, `reconciliation_review_actions`.
  - *Current Status:* Multi-tenant forced RLS enabled; application models not yet connected.

---

## 3. Database Roles & Password Provisioning Policy

### Migration 0006 `NOLOGIN` Invariant
Migration `0006_iam_multitenancy.py` provisions all application roles with `NOLOGIN` and without embedded passwords:
- `gst_app_user`: Least-privileged runtime role for application queries (subject to forced RLS).
- `gst_control_plane_user`: Administrative role for tenant provisioning and membership audits.
- `gst_migrator`: DDL migration role inheriting `gst_schema_owner` and `gst_ledger_writer`.
- `gst_schema_owner`: Non-login owner of schema objects.
- `gst_ledger_writer`: Non-login role with append-only access to canonical ledger tables.
- `gst_identity_verifier`: Non-login role with HMAC assertion verification access.

### Password Provisioning by Environment
- **Local Development (`docker-compose.yml`):**
  - The script `scripts/dev_roles.sql` is mounted into `/docker-entrypoint-initdb.d/02_roles.sql:ro`.
  - **Important:** Docker entrypoint scripts only execute on the very first container initialization (when the volume directory is created empty). For existing local Docker volumes, `dev_roles.sql` must be executed manually:
    ```bash
    docker exec -i gst-copilot-db-1 psql -U gst -d gst_copilot < scripts/dev_roles.sql
    ```
- **Production (`Kubernetes`):**
  - Passwords are never stored in migrations or repository files.
  - Infrastructure provisioning (Terraform / Helm / Kubernetes Secrets) executes `ALTER ROLE ... WITH LOGIN PASSWORD '...'` out-of-band for runtime roles.
  - The application deployment consumes `gst-copilot-secrets` (`DATABASE_URL`) running as `gst_app_user`.
  - The migration job consumes `gst-copilot-migrator-secrets` (`MIGRATION_DATABASE_URL`), which connects using an administrative credential capable of provisioning extensions and roles. Least-privileged non-admin migration execution is future work requiring an external bootstrap script.
- **Integration Tests:**
  - Tests connect as the database superuser (`gst`) and use `SET ROLE gst_app_user` within individual transactions to test permissions and forced RLS without requiring credentials.
