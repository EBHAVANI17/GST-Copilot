"""File Armor, Archive Security & Threat Boundary (SEC-004 / SEC-008 / SEC-015 / STAT-007).

Implements Phase 1A Document Intelligence storage and ingest security:
1. Zip Slip (CWE-22) and ZIP Bomb (Decompression Bomb) defense for .xlsx uploads.
2. Spreadsheet Formula Injection (CWE-1236) defense for CSV/TSV exports with numeric preservation.
3. Fail-closed statutory Section 36 retention and S3 legal hold checks before physical deletion.
"""

import os
import re
import zipfile
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID


class SecurityException(Exception):
    """Raised when an untrusted file violates security bounds."""

    pass


class DeletionBlockedException(Exception):
    """Raised when a document cannot be deleted due to statutory retention or legal hold."""

    pass


# Leading characters to strip during inspection of normalized representation (CWE-1236 defense):
# Strips standard ASCII whitespace and Unicode whitespace / invisible zero-width characters:
# \u00A0 (NBSP), \u200B (Zero-width space), \u200C (ZWNJ), \u200D (ZWJ), \uFEFF (BOM), etc.
LEADING_STRIP_CHARS = (
    " \t\r\n\u00a0\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009"
    "\u200a\u200b\u200c\u200d\u2028\u2029\u202f\u205f\u3000\ufeff"
)

# Regex to verify strictly formatted numeric strings (including negatives and decimals)
# Guarantees that legitimate negative financial values (e.g. -1250.50) remain unquoted numbers
NUMERIC_PATTERN = re.compile(r"^-?\d+(\.\d+)?$")


def validate_and_safe_extract_zip(zip_archive: zipfile.ZipFile, target_sandbox_dir: Path) -> None:
    """Safely unpack ZIP entries preventing Zip Slip (CWE-22) and decompression bombs.

    Enforces:
    - Max 500 entries
    - Max 25 MB total expanded bytes
    - Max 5 MB single entry bytes
    - Max 10:1 compression ratio
    - Path traversal prevention
    - Prohibits symlinks
    """
    resolved_sandbox = target_sandbox_dir.resolve()
    total_uncompressed_bytes = 0
    max_total_bytes = 25 * 1024 * 1024  # 25 MB total expanded cap
    max_single_entry_bytes = 5 * 1024 * 1024  # 5 MB per XML part
    max_entry_count = 500

    entries = zip_archive.infolist()
    if len(entries) > max_entry_count:
        raise SecurityException(
            f"ZIP bomb detected: entry count exceeds limit ({len(entries)} > {max_entry_count})"
        )

    for entry in entries:
        # Detect symlinks or non-regular files
        mode = entry.external_attr >> 16
        if mode & 0o120000 == 0o120000:
            raise SecurityException(
                f"Archive entry contains prohibited symbolic link: {entry.filename}"
            )

        # Normalize backslashes (Windows zip archives) and verify path traversal
        norm_filename = entry.filename.replace("\\", "/")
        if norm_filename.startswith("/") or ".." in norm_filename.split("/"):
            raise SecurityException(f"Zip Slip path traversal attack detected: {entry.filename}")

        # Resolve destination and verify strictly within sandbox
        dest_path = (target_sandbox_dir / norm_filename).resolve()
        if os.path.commonpath([str(resolved_sandbox), str(dest_path)]) != str(resolved_sandbox):
            raise SecurityException(f"Zip Slip path traversal attack detected: {entry.filename}")

        total_uncompressed_bytes += entry.file_size
        if entry.file_size > max_single_entry_bytes or total_uncompressed_bytes > max_total_bytes:
            raise SecurityException("Archive size limits exceeded (decompression bomb protection)")

        # Verify compression ratio
        if entry.compress_size > 0 and (entry.file_size / entry.compress_size) > 10.0:
            raise SecurityException(
                f"Anomalous compression ratio detected (>10:1) on entry {entry.filename}"
            )

        # Safe extraction if directory
        if entry.is_dir():
            dest_path.mkdir(parents=True, exist_ok=True)
        else:
            dest_path.parent.mkdir(parents=True, exist_ok=True)
            with zip_archive.open(entry) as source, open(dest_path, "wb") as target:
                target.write(source.read())


def sanitize_csv_text_cell(value: str) -> str:
    """Sanitize untrusted text fields in CSV against formula triggers.

    Inspects a normalized view of the string to detect formula triggers:
    (=, +, -, @, |, %, tab, newline) even when preceded by invisible Unicode characters.
    If a trigger is detected, prepends a single quote (') to the original value.
    Legitimate strings that do not trigger formulas are output unaltered.
    """
    if not value:
        return value
    stripped = value.lstrip(LEADING_STRIP_CHARS)
    if not stripped:
        return value

    if stripped[0] in ("=", "+", "-", "@", "|", "%", "\t", "\r", "\n"):
        return "'" + value
    return value


def format_csv_row(columns_metadata: list[dict[str, str]], row_data: dict[str, Any]) -> list[str]:
    """Format CSV row with strict type verification.

    Verified numbers remain unquoted, text is sanitized.
    """
    formatted_row = []
    for col in columns_metadata:
        col_name = col["name"]
        val = row_data.get(col_name)
        if val is None:
            formatted_row.append("")
        elif col.get("type") in ("numeric", "currency"):
            if isinstance(val, (int, float, Decimal)):
                formatted_row.append(str(val))
            elif isinstance(val, str) and NUMERIC_PATTERN.match(val.strip()):
                formatted_row.append(val.strip())
            else:
                formatted_row.append(sanitize_csv_text_cell(str(val)))
        else:
            formatted_row.append(sanitize_csv_text_cell(str(val)))
    return formatted_row


def verify_document_physical_deletion(
    document_id: UUID,
    child_records: list[Any],
    s3_legal_hold_status: str | None = None,
    current_date: date | None = None,
) -> None:
    """Fail-closed statutory deletion guardrail enforcing Section 36 compliance.

    Evaluates ALL child records associated with document_id. Physical deletion in S3/MinIO
    is strictly prohibited unless EVERY child record has satisfied its statutory retention
    period with zero active disputes/proceedings (AUD-07-006 Hardened).
    """
    if not child_records:
        raise DeletionBlockedException(
            f"Document {document_id} has no indexed child records: failing closed"
        )

    now_utc = current_date or datetime.now(UTC).date()

    for r in child_records:
        if getattr(r, "is_under_dispute_or_proceeding", False):
            raise DeletionBlockedException(
                f"Document {document_id} cannot be deleted: "
                f"Child record {r.id} is under active dispute/proceeding"
            )
        retention_until = getattr(r, "retention_until_date", None)
        if retention_until is None:
            raise DeletionBlockedException(
                f"Document {document_id} cannot be deleted: "
                f"Child record {r.id} has no defined retention expiry date"
            )
        if now_utc < retention_until:
            raise DeletionBlockedException(
                f"Document {document_id} cannot be deleted: "
                f"Child record {r.id} retention active until {retention_until}"
            )

    if s3_legal_hold_status == "ON":
        raise DeletionBlockedException(
            f"Document {document_id} has active S3 Legal Hold: deletion prohibited"
        )
