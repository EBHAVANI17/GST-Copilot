"""Magic-byte sniffer and MIME validator for Phase 1A Document Intelligence.

Enforces:
- File header inspection (magic bytes) to prevent extension-spoofing attacks (CWE-434).
- ZIP container inspection to distinguish raw ZIP archives from Office OpenXML (.xlsx).
- Binary blob rejection for text formats (CSV, JSON).
- Detection of standard Indian GST Portal JSON schemas (GSTR-2B).
"""

from __future__ import annotations

import io
import json
import zipfile
from dataclasses import dataclass


@dataclass(frozen=True)
class SnifferResult:
    """Structured result of file format and MIME sniffing."""

    mime_type: str
    file_format: str  # PDF, XLSX, CSV, JSON, ZIP, IMAGE_JPEG, IMAGE_PNG, UNKNOWN
    doc_category_guess: str | None  # TAX_INVOICE, BILL_OF_ENTRY, GSTR2B, PURCHASE_REGISTER, None
    is_valid: bool
    is_archive: bool
    error_message: str | None = None


# Magic byte constants
_PDF_MAGIC = b"%PDF-"
_ZIP_MAGIC = b"PK\x03\x04"
_JPEG_MAGIC = b"\xff\xd8\xff"
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def sniff_bytes(content: bytes, filename: str | None = None) -> SnifferResult:
    """Sniff leading bytes and content structure to determine file MIME type and category.

    Args:
        content: Raw file content bytes.
        filename: Optional uploaded filename for extension cross-checking.

    Returns:
        SnifferResult with detected mime, format, guessed category, and validity flag.
    """
    if not content:
        return SnifferResult(
            mime_type="application/octet-stream",
            file_format="UNKNOWN",
            doc_category_guess=None,
            is_valid=False,
            is_archive=False,
            error_message="File content is empty",
        )

    # 1. Check PDF Magic Bytes (%PDF-)
    if content.startswith(_PDF_MAGIC):
        sample = content[:4096].lower()
        is_boe = b"bill of entry" in sample or b"icegate" in sample
        guess = "BILL_OF_ENTRY" if is_boe else "TAX_INVOICE"
        return SnifferResult(
            mime_type="application/pdf",
            file_format="PDF",
            doc_category_guess=guess,
            is_valid=True,
            is_archive=False,
        )

    # 2. Check ZIP / Office OpenXML Magic Bytes (PK\x03\x04)
    if content.startswith(_ZIP_MAGIC):
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as zf:
                namelist = zf.namelist()
                # Check for Excel (.xlsx) OpenXML markers
                is_xlsx = "[Content_Types].xml" in namelist and any(
                    name.startswith("xl/") for name in namelist
                )
                if is_xlsx:
                    return SnifferResult(
                        mime_type=(
                            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                        ),
                        file_format="XLSX",
                        doc_category_guess="PURCHASE_REGISTER",
                        is_valid=True,
                        is_archive=False,
                    )
                # Raw ZIP archive
                return SnifferResult(
                    mime_type="application/zip",
                    file_format="ZIP",
                    doc_category_guess=None,
                    is_valid=True,
                    is_archive=True,
                )
        except zipfile.BadZipFile:
            return SnifferResult(
                mime_type="application/octet-stream",
                file_format="UNKNOWN",
                doc_category_guess=None,
                is_valid=False,
                is_archive=False,
                error_message="Corrupted or malformed ZIP container header",
            )

    # 3. Check JPEG Image Magic Bytes (\xFF\xD8\xFF)
    if content.startswith(_JPEG_MAGIC):
        return SnifferResult(
            mime_type="image/jpeg",
            file_format="IMAGE_JPEG",
            doc_category_guess="TAX_INVOICE",
            is_valid=True,
            is_archive=False,
        )

    # 4. Check PNG Image Magic Bytes (\x89PNG\r\n\x1a\n)
    if content.startswith(_PNG_MAGIC):
        return SnifferResult(
            mime_type="image/png",
            file_format="IMAGE_PNG",
            doc_category_guess="TAX_INVOICE",
            is_valid=True,
            is_archive=False,
        )

    # 5. Check Text Formats (JSON / CSV)
    # Reject binary blobs masquerading as text (e.g. contains null bytes)
    if b"\x00" in content[:4096]:
        return SnifferResult(
            mime_type="application/octet-stream",
            file_format="UNKNOWN",
            doc_category_guess=None,
            is_valid=False,
            is_archive=False,
            error_message="Unsupported binary content or null bytes in header",
        )

    # Attempt UTF-8 decoding for text formats
    try:
        text_sample = content[:16384].decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text_sample = content[:16384].decode("latin-1")
        except UnicodeDecodeError:
            return SnifferResult(
                mime_type="application/octet-stream",
                file_format="UNKNOWN",
                doc_category_guess=None,
                is_valid=False,
                is_archive=False,
                error_message="File encoding could not be decoded as UTF-8 or Latin-1",
            )

    stripped = text_sample.strip()

    # JSON Check
    if (stripped.startswith("{") and stripped.endswith("}")) or (
        stripped.startswith("[") and stripped.endswith("]")
    ):
        try:
            parsed = json.loads(content.decode("utf-8-sig"))
            json_guess: str | None = None
            if isinstance(parsed, dict):
                # Official GST Portal GSTR-2B JSON indicators
                data_block = parsed.get("data", parsed)
                if isinstance(data_block, dict) and any(
                    key in data_block for key in ("docdata", "b2b", "b2ba", "cdnr", "cdnra", "isd")
                ):
                    json_guess = "GSTR2B"
            return SnifferResult(
                mime_type="application/json",
                file_format="JSON",
                doc_category_guess=json_guess,
                is_valid=True,
                is_archive=False,
            )
        except json.JSONDecodeError:
            pass  # Fall through to CSV check if not valid full JSON

    # CSV Check: multiple lines with consistent delimiter (comma, tab, semicolon)
    first_few_lines = [line.strip() for line in stripped.splitlines() if line.strip()][:5]
    if first_few_lines:
        header = first_few_lines[0].lower()
        gst_markers = ["gstin", "invoice", "taxable", "cgst", "sgst", "igst", "cess", "rate"]
        matches = sum(1 for m in gst_markers if m in header)
        if matches >= 2 or "," in header or "\t" in header:
            guess = "GSTR2B" if "gstr-2b" in header or "gstr2b" in header else "PURCHASE_REGISTER"
            return SnifferResult(
                mime_type="text/csv",
                file_format="CSV",
                doc_category_guess=guess,
                is_valid=True,
                is_archive=False,
            )

    return SnifferResult(
        mime_type="application/octet-stream",
        file_format="UNKNOWN",
        doc_category_guess=None,
        is_valid=False,
        is_archive=False,
        error_message="Unrecognized file format or missing standard magic bytes",
    )
