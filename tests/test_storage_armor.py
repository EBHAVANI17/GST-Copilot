"""Unit tests for storage armor, zip slip protection, and statutory retention guardrails."""

import io
import tempfile
import zipfile
from datetime import date
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest

from gst_copilot.storage.armor import (
    DeletionBlockedException,
    SecurityException,
    format_csv_row,
    sanitize_csv_text_cell,
    validate_and_safe_extract_zip,
    verify_document_physical_deletion,
)


def test_safe_zip_extraction_success() -> None:
    """Verify that a legitimate zip file unpacks cleanly within the sandbox."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("sheet1.xml", b"<xml>data</xml>")
        z.writestr("xl/workbook.xml", b"<workbook/>")

    buf.seek(0)
    with tempfile.TemporaryDirectory() as tmp_dir:
        sandbox = Path(tmp_dir)
        with zipfile.ZipFile(buf, "r") as z:
            validate_and_safe_extract_zip(z, sandbox)
        assert (sandbox / "sheet1.xml").exists()
        assert (sandbox / "xl" / "workbook.xml").exists()


def test_zip_slip_path_traversal_blocked() -> None:
    """Verify that relative path traversal entries (Zip Slip) are detected and blocked."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("../evil.txt", b"evil content")

    buf.seek(0)
    with tempfile.TemporaryDirectory() as tmp_dir:
        sandbox = Path(tmp_dir)
        with zipfile.ZipFile(buf, "r") as z:
            with pytest.raises(SecurityException) as exc_info:
                validate_and_safe_extract_zip(z, sandbox)
            assert "Zip Slip" in str(exc_info.value)


def test_zip_entry_count_limit_exceeded() -> None:
    """Verify that archives with >500 entries are rejected as decompression bombs."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for i in range(501):
            z.writestr(f"entry_{i}.xml", b"x")

    buf.seek(0)
    with tempfile.TemporaryDirectory() as tmp_dir:
        sandbox = Path(tmp_dir)
        with zipfile.ZipFile(buf, "r") as z:
            with pytest.raises(SecurityException) as exc_info:
                validate_and_safe_extract_zip(z, sandbox)
            assert "entry count exceeds limit" in str(exc_info.value)


def test_zip_single_entry_size_limit_exceeded() -> None:
    """Verify that a single entry exceeding 5MB is rejected."""
    buf = io.BytesIO()
    oversized = b"a" * (5 * 1024 * 1024 + 10)
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("huge.xml", oversized)

    buf.seek(0)
    with tempfile.TemporaryDirectory() as tmp_dir:
        sandbox = Path(tmp_dir)
        with zipfile.ZipFile(buf, "r") as z:
            with pytest.raises(SecurityException) as exc_info:
                validate_and_safe_extract_zip(z, sandbox)
            assert "Archive size limits exceeded" in str(exc_info.value)


def test_sanitize_csv_text_cell_inert_text() -> None:
    """Ordinary text fields are preserved without modification."""
    assert sanitize_csv_text_cell("Acme Supplies Pvt Ltd") == "Acme Supplies Pvt Ltd"
    assert sanitize_csv_text_cell("INV-2026-001") == "INV-2026-001"
    assert sanitize_csv_text_cell("") == ""


def test_sanitize_csv_text_cell_formula_triggers() -> None:
    """Formula triggers (=, +, -, @, |, %, tab, newline) are neutralized with prepended quote."""
    assert sanitize_csv_text_cell("=1+1") == "'=1+1"
    assert sanitize_csv_text_cell("+cmd|' /C calc'!A0") == "'+cmd|' /C calc'!A0"
    assert sanitize_csv_text_cell("@SUM(A1:A10)") == "'@SUM(A1:A10)"
    assert sanitize_csv_text_cell("|calc.exe") == "'|calc.exe"
    assert sanitize_csv_text_cell("%SYSTEMROOT%") == "'%SYSTEMROOT%"
    assert sanitize_csv_text_cell("\t=evil") == "'\t=evil"
    assert sanitize_csv_text_cell("\n=evil") == "'\n=evil"


def test_sanitize_csv_text_cell_zero_width_unicode_triggers() -> None:
    """Formula triggers preceded by zero-width / invisible Unicode chars are neutralized."""
    # Zero-width space before =
    zw_formula = "\u200b=1+1"
    sanitized = sanitize_csv_text_cell(zw_formula)
    assert sanitized == "'" + zw_formula


def test_format_csv_row_preserves_negative_numbers() -> None:
    """Legitimate negative financial values (e.g. credit notes) remain unquoted numeric literals."""
    cols = [
        {"name": "description", "type": "text"},
        {"name": "amount", "type": "currency"},
        {"name": "tax", "type": "numeric"},
    ]
    row_data = {
        "description": "Credit Note Adjustment",
        "amount": Decimal("-1250.50"),
        "tax": "-225.09",
    }
    formatted = format_csv_row(cols, row_data)
    assert formatted[0] == "Credit Note Adjustment"
    assert formatted[1] == "-1250.50"
    assert formatted[2] == "-225.09"


def test_format_csv_row_sanitizes_injected_text() -> None:
    """Text columns containing formulas are sanitized."""
    cols = [
        {"name": "supplier_name", "type": "text"},
        {"name": "total", "type": "currency"},
    ]
    row_data = {
        "supplier_name": "=cmd|' /C calc'!A0",
        "total": 5000.00,
    }
    formatted = format_csv_row(cols, row_data)
    assert formatted[0] == "'=cmd|' /C calc'!A0"
    assert formatted[1] == "5000.0"


class MockChildRecord:
    def __init__(
        self,
        id_str: str,
        is_under_dispute: bool = False,
        retention_until: date | None = None,
    ):
        self.id = id_str
        self.is_under_dispute_or_proceeding = is_under_dispute
        self.retention_until_date = retention_until


def test_verify_document_physical_deletion_fails_closed_empty_children() -> None:
    """Deletion unconditionally fails closed if no child records are indexed."""
    doc_id = uuid4()
    with pytest.raises(DeletionBlockedException) as exc_info:
        verify_document_physical_deletion(doc_id, [])
    assert "no indexed child records" in str(exc_info.value)


def test_verify_document_physical_deletion_active_dispute_blocks() -> None:
    """Active dispute on any child record strictly blocks deletion."""
    doc_id = uuid4()
    child = MockChildRecord(
        id_str="rec-1", is_under_dispute=True, retention_until=date(2030, 12, 31)
    )
    with pytest.raises(DeletionBlockedException) as exc_info:
        verify_document_physical_deletion(doc_id, [child], current_date=date(2031, 1, 1))
    assert "under active dispute/proceeding" in str(exc_info.value)


def test_verify_document_physical_deletion_unexpired_retention_blocks() -> None:
    """Unexpired Section 36 retention period blocks deletion."""
    doc_id = uuid4()
    child = MockChildRecord(
        id_str="rec-1", is_under_dispute=False, retention_until=date(2030, 12, 31)
    )
    with pytest.raises(DeletionBlockedException) as exc_info:
        verify_document_physical_deletion(doc_id, [child], current_date=date(2028, 6, 1))
    assert "retention active until" in str(exc_info.value)


def test_verify_document_physical_deletion_s3_legal_hold_blocks() -> None:
    """Active S3 Legal Hold blocks deletion even after retention expires."""
    doc_id = uuid4()
    child = MockChildRecord(
        id_str="rec-1", is_under_dispute=False, retention_until=date(2025, 12, 31)
    )
    with pytest.raises(DeletionBlockedException) as exc_info:
        verify_document_physical_deletion(
            doc_id,
            [child],
            s3_legal_hold_status="ON",
            current_date=date(2026, 1, 1),
        )
    assert "active S3 Legal Hold" in str(exc_info.value)


def test_verify_document_physical_deletion_success() -> None:
    """When all statutory conditions are satisfied, deletion check passes without error."""
    doc_id = uuid4()
    child = MockChildRecord(
        id_str="rec-1", is_under_dispute=False, retention_until=date(2025, 12, 31)
    )
    # Should not raise
    verify_document_physical_deletion(
        doc_id,
        [child],
        s3_legal_hold_status="OFF",
        current_date=date(2026, 1, 1),
    )
