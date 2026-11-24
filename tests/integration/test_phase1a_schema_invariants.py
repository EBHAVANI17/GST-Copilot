"""Phase 1A Schema Invariants & Model Structure Tests.

Verifies:
- All 22 Phase 1A operational and reference tables are registered in Base.metadata.
- Check constraints, foreign keys, and unique indexes exist on core document and customs entities.
- Non-silent zero defaults: statutory amount columns do not have server defaults of 0.
"""

from typing import cast

import pytest
from sqlalchemy import Table, inspect

from gst_copilot.db.base import Base
from gst_copilot.db.document_models import (
    CustomsBondedConsignment,
    CustomsClearanceAllocation,
    DocumentRecord,
    DocumentRecordLine,
    DutyHeadRegistry,
    DutyHeadRuleVersion,
    PhysicalDocument,
)


def test_phase1a_tables_registered_in_metadata() -> None:
    """Verify that all Phase 1A operational tables are registered in Base.metadata."""
    table_names = set(Base.metadata.tables.keys())
    required_tables = {
        "duty_head_registry",
        "duty_head_rule_versions",
        "customs_duty_applicability",
        "duty_head_tenant_legal_state",
        "unit_of_measure",
        "tenant_gstin_annual_returns",
        "documents",
        "document_versions",
        "document_records",
        "document_field_candidates",
        "document_field_corrections",
        "document_record_tax_components",
        "document_record_lines",
        "document_line_tax_components",
        "customs_bonded_consignments",
        "customs_bonded_consignment_versions",
        "customs_consignment_lines",
        "customs_consignment_duty_components",
        "customs_clearance_allocations",
        "document_warehousing_sales",
        "document_validation_issues",
        "document_audit_log",
    }
    missing = required_tables - table_names
    assert not missing, f"Missing Phase 1A tables in metadata: {missing}"


def test_duty_head_registry_constraints() -> None:
    """Verify constraints on duty_head_registry."""
    table = cast(Table, DutyHeadRegistry.__table__)
    constraint_names = {c.name for c in table.constraints}
    assert "chk_duty_class" in constraint_names
    assert "chk_registry_legal_state" in constraint_names
    assert "chk_duty_code_width" in constraint_names


def test_duty_head_rule_versions_constraints() -> None:
    """Verify statutory opinion and review constraints on duty_head_rule_versions."""
    table = cast(Table, DutyHeadRuleVersion.__table__)
    constraint_names = {c.name for c in table.constraints}
    assert "uq_rule_version" in constraint_names
    assert "chk_rate_basis" in constraint_names
    assert "chk_rule_ver_status" in constraint_names
    assert "chk_rule_legal_opinion_required" in constraint_names


def test_document_records_statutory_and_four_eyes_constraints() -> None:
    """Verify four-eyes distinctness and statutory completeness constraints on document_records."""
    table = cast(Table, DocumentRecord.__table__)
    constraint_names = {c.name for c in table.constraints}
    assert "chk_four_eyes_distinct" in constraint_names
    assert "chk_doc_record_financial_year" in constraint_names
    assert "chk_doc_record_processing_status" in constraint_names
    assert "chk_boe_excludes_domestic_taxes" in constraint_names
    assert "chk_doc_record_commercial_round_off" in constraint_names


def test_document_records_no_silent_zero_defaults() -> None:
    """Verify statutory financial columns on document_records have NO default 0."""
    mapper = inspect(DocumentRecord)
    statutory_cols = [
        "taxable_value",
        "cgst",
        "sgst",
        "utgst",
        "cess",
        "igst",
        "assessable_value",
        "basic_customs_duty",
        "social_welfare_surcharge",
        "total_customs_duty_payable",
    ]
    for col_name in statutory_cols:
        col = mapper.columns[col_name]
        assert col.default is None, f"Column {col_name} has default {col.default}"
        msg = f"Column {col_name} has server_default {col.server_default}"
        assert col.server_default is None, msg


def test_document_record_lines_structure() -> None:
    """Verify structure and line constraints on document_record_lines."""
    table = cast(Table, DocumentRecordLine.__table__)
    constraint_names = {c.name for c in table.constraints}
    assert "uq_tenant_record_line" in constraint_names


def test_customs_clearance_allocations_structure() -> None:
    """Verify unique idempotency and shape constraints on customs_clearance_allocations."""
    assert CustomsBondedConsignment.__tablename__ == "customs_bonded_consignments"
    table = cast(Table, CustomsClearanceAllocation.__table__)
    constraint_names = {c.name for c in table.constraints}
    assert "uq_tenant_clearance_allocation" in constraint_names
    assert "uq_tenant_allocation_idempotency" in constraint_names


def test_physical_document_structure() -> None:
    """Verify physical document table uniqueness and tenant isolation columns."""
    table = cast(Table, PhysicalDocument.__table__)
    constraint_names = {c.name for c in table.constraints}
    assert "uq_tenant_document_id" in constraint_names
    assert "uq_tenant_doc_hash" in constraint_names


def test_migration_0007_offline_sql_generation(capsys: pytest.CaptureFixture[str]) -> None:
    """Verify that Alembic migration 0007 compiles cleanly to static PostgreSQL 16 DDL."""
    from alembic import command
    from alembic.config import Config

    cfg = Config("alembic.ini")
    command.upgrade(cfg, "0006:0007", sql=True)
    captured = capsys.readouterr()
    sql = captured.out

    assert "ALTER TABLE documents RENAME TO statutory_documents;" in sql
    assert "CREATE TABLE duty_head_registry" in sql
    assert "CREATE TABLE documents" in sql
    assert "CREATE TABLE document_records" in sql
    assert "CREATE TABLE customs_clearance_allocations" in sql
    assert "CREATE TRIGGER trg_document_records_validate_child_lines_on_approval" in sql
    assert "CREATE TRIGGER trg_document_records_append_clearance_on_approval" in sql
    assert "CREATE POLICY tenant_documents_policy" in sql
    assert "GRANT SELECT, INSERT ON customs_clearance_allocations TO gst_ledger_writer" in sql
    assert (
        "REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON customs_clearance_allocations FROM gst_app_user"
        in sql
    )
    assert "INSERT INTO duty_head_registry" in sql
    assert "INSERT INTO unit_of_measure" in sql


def test_migration_0007_downgrade_sql_generation(capsys: pytest.CaptureFixture[str]) -> None:
    """Verify that Alembic migration 0007 downgrade compiles cleanly to static SQL."""
    from alembic import command
    from alembic.config import Config

    cfg = Config("alembic.ini")
    command.downgrade(cfg, "0007:0006", sql=True)
    captured = capsys.readouterr()
    sql = captured.out

    assert "DROP VIEW IF EXISTS v_consignment_balance CASCADE;" in sql
    assert "DROP TABLE IF EXISTS customs_clearance_allocations CASCADE;" in sql
    assert "DROP TABLE IF EXISTS document_records CASCADE;" in sql
    assert "DROP TABLE IF EXISTS documents CASCADE;" in sql
    assert "ALTER TABLE statutory_documents RENAME TO documents;" in sql
