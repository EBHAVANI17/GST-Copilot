"""Multi-record splitters for Phase 1A Document Intelligence.

Provides zero-dependency, secure parsing and extraction for:
- CSV purchase registers and GSTR-2B exports
- Excel (.xlsx) workbooks via defusedxml and standard-library zipfile
- GST Portal official GSTR-2B JSON payloads
- Multi-page PDF splitting into individual document record pages
- Safe ZIP archive ingestion using File Armor
"""

from __future__ import annotations

import csv
import io
import json
import re
import tempfile
import zipfile
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import defusedxml.ElementTree as ET  # type: ignore[missing-source-for-stubs]
from pypdf import PdfReader, PdfWriter

from gst_copilot.ingest.sniffer import SnifferResult, sniff_bytes
from gst_copilot.storage.armor import validate_and_safe_extract_zip


@dataclass
class ExtractedRecord:
    """A single business document record extracted from a multi-record source."""

    record_index: int
    doc_category: str  # TAX_INVOICE, CREDIT_NOTE, DEBIT_NOTE, BILL_OF_ENTRY, etc.
    source_location: str  # e.g. "row:5", "page:1-2", "entry:inv_001.pdf"
    supplier_gstin: str | None = None
    recipient_gstin: str | None = None
    invoice_number: str | None = None
    invoice_date: str | None = None
    place_of_supply: str | None = None
    taxable_value: Decimal | None = None
    cgst: Decimal | None = None
    sgst: Decimal | None = None
    utgst: Decimal | None = None
    igst: Decimal | None = None
    cess: Decimal | None = None
    invoice_total: Decimal | None = None
    raw_data: dict[str, Any] = field(default_factory=dict)


def _parse_decimal(val: Any) -> Decimal | None:
    """Safely parse a string or numeric value into Decimal without silent defaults."""
    if val is None:
        return None
    s = str(val).strip().replace(",", "").replace("₹", "").replace("$", "")
    if not s or s == "-":
        return None
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


def _normalize_header(h: str) -> str:
    """Normalize a column header to lowercase alphanumeric snake_case."""
    return re.sub(r"[^a-z0-9]+", "_", h.strip().lower()).strip("_")


def _get_cell_value(row: list[str], idx: int | None) -> str | None:
    """Extract a stripped non-empty cell value at index, or None."""
    if idx is not None and idx < len(row):
        v = row[idx].strip()
        return v if v else None
    return None


def split_csv(content: str | bytes) -> list[ExtractedRecord]:
    """Parse CSV text into structured ExtractedRecord entries."""
    if isinstance(content, bytes):
        text = content.decode("utf-8-sig", errors="replace")
    else:
        text = content

    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        return []

    # Find the header row (first line with multiple fields)
    reader = csv.reader(lines)
    header_raw: list[str] = []
    header_idx = 0
    for idx, row in enumerate(reader):
        if len(row) >= 3:
            header_raw = row
            header_idx = idx
            break

    if not header_raw:
        return []

    norm_headers = [_normalize_header(h) for h in header_raw]

    # Map header names to standard fields
    def get_col(*candidates: str) -> int | None:
        for cand in candidates:
            for idx, h in enumerate(norm_headers):
                if cand in h:
                    return idx
        return None

    c_sup_gstin = get_col(
        "supplier_gstin", "seller_gstin", "ctin", "gstin_of_supplier", "supplier_tin"
    )
    c_rec_gstin = get_col("recipient_gstin", "buyer_gstin", "receiver_gstin", "recipient_tin")
    c_inv_num = get_col("invoice_number", "invoice_no", "inv_no", "doc_no", "bill_no")
    c_inv_date = get_col("invoice_date", "inv_date", "doc_date", "bill_date", "date")
    c_pos = get_col("place_of_supply", "pos", "state_code")
    c_taxable = get_col("taxable_value", "taxable_val", "taxable_amount", "assessable_value")
    c_cgst = get_col("cgst_amount", "cgst", "central_tax")
    c_sgst = get_col("sgst_amount", "sgst", "state_tax", "utgst")
    c_igst = get_col("igst_amount", "igst", "integrated_tax")
    c_cess = get_col("cess_amount", "cess", "compensation_cess")
    c_total = get_col("invoice_total", "total_value", "inv_val", "invoice_val", "grand_total")
    c_type = get_col("document_type", "doc_type", "inv_type", "invoice_type")

    records: list[ExtractedRecord] = []
    reader = csv.reader(lines[header_idx + 1 :])
    for row_num, row in enumerate(reader, start=header_idx + 2):
        if not any(row):
            continue

        doc_type_val = (_get_cell_value(row, c_type) or "").upper()
        if "CREDIT" in doc_type_val or "CR" in doc_type_val:
            cat = "CREDIT_NOTE"
        elif "DEBIT" in doc_type_val or "DR" in doc_type_val:
            cat = "DEBIT_NOTE"
        elif "ENTRY" in doc_type_val or "BOE" in doc_type_val:
            cat = "BILL_OF_ENTRY"
        else:
            cat = "TAX_INVOICE"

        raw_dict = {
            norm_headers[i]: row[i].strip()
            for i in range(min(len(norm_headers), len(row)))
            if row[i].strip()
        }

        rec = ExtractedRecord(
            record_index=len(records) + 1,
            doc_category=cat,
            source_location=f"row:{row_num}",
            supplier_gstin=_get_cell_value(row, c_sup_gstin),
            recipient_gstin=_get_cell_value(row, c_rec_gstin),
            invoice_number=_get_cell_value(row, c_inv_num),
            invoice_date=_get_cell_value(row, c_inv_date),
            place_of_supply=_get_cell_value(row, c_pos),
            taxable_value=_parse_decimal(_get_cell_value(row, c_taxable)),
            cgst=_parse_decimal(_get_cell_value(row, c_cgst)),
            sgst=_parse_decimal(_get_cell_value(row, c_sgst)),
            igst=_parse_decimal(_get_cell_value(row, c_igst)),
            cess=_parse_decimal(_get_cell_value(row, c_cess)),
            invoice_total=_parse_decimal(_get_cell_value(row, c_total)),
            raw_data=raw_dict,
        )
        records.append(rec)

    return records


def split_xlsx(content: bytes) -> list[ExtractedRecord]:
    """Parse Excel (.xlsx) workbook bytes into structured ExtractedRecord entries."""
    with zipfile.ZipFile(io.BytesIO(content)) as zf:
        namelist = zf.namelist()

        # 1. Parse shared strings if present
        shared_strings: list[str] = []
        if "xl/sharedStrings.xml" in namelist:
            xml_bytes = zf.read("xl/sharedStrings.xml")
            root = ET.fromstring(xml_bytes)
            for si in root.iter():
                if si.tag.endswith("si"):
                    t_elems = [e.text for e in si.iter() if e.tag.endswith("t") and e.text]
                    shared_strings.append("".join(t_elems))

        # 2. Locate the first worksheet
        sheet_names = [
            n for n in namelist if n.startswith("xl/worksheets/sheet") and n.endswith(".xml")
        ]
        if not sheet_names:
            return []
        sheet_path = sorted(sheet_names)[0]

        sheet_xml = zf.read(sheet_path)
        root = ET.fromstring(sheet_xml)

        # 3. Extract rows and cells
        rows_data: list[list[str]] = []
        for row_elem in root.iter():
            if row_elem.tag.endswith("row"):
                current_row: list[str] = []
                for cell_elem in row_elem.iter():
                    if cell_elem.tag.endswith("c"):
                        cell_type = cell_elem.attrib.get("t")
                        val_elem = next((e for e in cell_elem if e.tag.endswith("v")), None)
                        val_text = val_elem.text if val_elem is not None and val_elem.text else ""
                        if cell_type == "s" and val_text.isdigit():
                            idx = int(val_text)
                            current_row.append(
                                shared_strings[idx] if idx < len(shared_strings) else ""
                            )
                        else:
                            current_row.append(val_text)
                if any(current_row):
                    rows_data.append(current_row)

    if not rows_data:
        return []

    # Re-use standard CSV parsing logic on the extracted tabular rows
    out_csv = io.StringIO()
    writer = csv.writer(out_csv)
    for r in rows_data:
        writer.writerow(r)
    return split_csv(out_csv.getvalue())


def split_gstr2b_json(content: str | bytes) -> list[ExtractedRecord]:
    """Parse official GST Portal GSTR-2B JSON payloads into ExtractedRecord entries."""
    if isinstance(content, bytes):
        payload = json.loads(content.decode("utf-8-sig"))
    else:
        payload = json.loads(content)

    records: list[ExtractedRecord] = []
    data_block = payload.get("data", payload)

    # 1. B2B Invoices
    b2b_sections = data_block.get("b2b", [])
    if isinstance(b2b_sections, list):
        for sup in b2b_sections:
            sup_gstin = sup.get("ctin")
            inv_list = sup.get("inv", [])
            for inv in inv_list:
                inv_no = inv.get("inum")
                inv_dt = inv.get("idt")
                val = _parse_decimal(inv.get("val"))
                pos = inv.get("pos")

                tot_taxable = Decimal("0.00")
                tot_cgst = Decimal("0.00")
                tot_sgst = Decimal("0.00")
                tot_igst = Decimal("0.00")
                tot_cess = Decimal("0.00")

                for item in inv.get("items", []):
                    itm_det = item.get("itm_det", item)
                    tot_taxable += _parse_decimal(itm_det.get("txval")) or Decimal("0.00")
                    tot_cgst += _parse_decimal(itm_det.get("camt")) or Decimal("0.00")
                    tot_sgst += _parse_decimal(itm_det.get("samt")) or Decimal("0.00")
                    tot_igst += _parse_decimal(itm_det.get("iamt")) or Decimal("0.00")
                    tot_cess += _parse_decimal(itm_det.get("csamt")) or Decimal("0.00")

                rec = ExtractedRecord(
                    record_index=len(records) + 1,
                    doc_category="TAX_INVOICE",
                    source_location=f"b2b:{sup_gstin}:{inv_no}",
                    supplier_gstin=sup_gstin,
                    invoice_number=inv_no,
                    invoice_date=inv_dt,
                    place_of_supply=pos,
                    taxable_value=tot_taxable if tot_taxable > 0 else None,
                    cgst=tot_cgst if tot_cgst > 0 else None,
                    sgst=tot_sgst if tot_sgst > 0 else None,
                    igst=tot_igst if tot_igst > 0 else None,
                    cess=tot_cess if tot_cess > 0 else None,
                    invoice_total=val,
                    raw_data=inv,
                )
                records.append(rec)

    # 2. CDNR (Credit/Debit Notes)
    cdnr_sections = data_block.get("cdnr", [])
    if isinstance(cdnr_sections, list):
        for sup in cdnr_sections:
            sup_gstin = sup.get("ctin")
            nt_list = sup.get("nt", [])
            for note in nt_list:
                nt_num = note.get("nt_num")
                nt_dt = note.get("nt_dt")
                val = _parse_decimal(note.get("val"))
                nt_typ = (note.get("ntty") or "C").upper()
                cat = "CREDIT_NOTE" if nt_typ == "C" else "DEBIT_NOTE"

                tot_taxable = Decimal("0.00")
                tot_cgst = Decimal("0.00")
                tot_sgst = Decimal("0.00")
                tot_igst = Decimal("0.00")
                tot_cess = Decimal("0.00")

                for item in note.get("items", []):
                    itm_det = item.get("itm_det", item)
                    tot_taxable += _parse_decimal(itm_det.get("txval")) or Decimal("0.00")
                    tot_cgst += _parse_decimal(itm_det.get("camt")) or Decimal("0.00")
                    tot_sgst += _parse_decimal(itm_det.get("samt")) or Decimal("0.00")
                    tot_igst += _parse_decimal(itm_det.get("iamt")) or Decimal("0.00")
                    tot_cess += _parse_decimal(itm_det.get("csamt")) or Decimal("0.00")

                rec = ExtractedRecord(
                    record_index=len(records) + 1,
                    doc_category=cat,
                    source_location=f"cdnr:{sup_gstin}:{nt_num}",
                    supplier_gstin=sup_gstin,
                    invoice_number=nt_num,
                    invoice_date=nt_dt,
                    taxable_value=tot_taxable if tot_taxable > 0 else None,
                    cgst=tot_cgst if tot_cgst > 0 else None,
                    sgst=tot_sgst if tot_sgst > 0 else None,
                    igst=tot_igst if tot_igst > 0 else None,
                    cess=tot_cess if tot_cess > 0 else None,
                    invoice_total=val,
                    raw_data=note,
                )
                records.append(rec)

    return records


def split_pdf_pages(content: bytes, pages_per_split: int = 1) -> list[tuple[int, int, bytes]]:
    """Split a multi-page PDF into slices.

    Returns:
        List of (start_page_1based, end_page_1based, slice_bytes).
    """
    reader = PdfReader(io.BytesIO(content))
    total_pages = len(reader.pages)
    if total_pages == 0:
        return []

    slices: list[tuple[int, int, bytes]] = []
    for start in range(0, total_pages, pages_per_split):
        end = min(start + pages_per_split, total_pages)
        writer = PdfWriter()
        for p in range(start, end):
            writer.add_page(reader.pages[p])
        out_buf = io.BytesIO()
        writer.write(out_buf)
        slices.append((start + 1, end, out_buf.getvalue()))

    return slices


def split_archive_files(
    content: bytes, target_dir: Path | str | None = None
) -> list[tuple[str, bytes, SnifferResult]]:
    """Extract and sniff files within a ZIP archive using File Armor defense."""
    with zipfile.ZipFile(io.BytesIO(content)) as zf:
        if target_dir is not None:
            sandbox = Path(target_dir)
            validate_and_safe_extract_zip(zf, sandbox)
            results: list[tuple[str, bytes, SnifferResult]] = []
            for path in sandbox.rglob("*"):
                if path.is_file():
                    rel = path.relative_to(sandbox).as_posix()
                    file_bytes = path.read_bytes()
                    res = sniff_bytes(file_bytes, filename=rel)
                    results.append((rel, file_bytes, res))
            return sorted(results, key=lambda x: x[0])

        with tempfile.TemporaryDirectory() as tmp_dir:
            sandbox = Path(tmp_dir)
            validate_and_safe_extract_zip(zf, sandbox)
            results = []
            for path in sandbox.rglob("*"):
                if path.is_file():
                    rel = path.relative_to(sandbox).as_posix()
                    file_bytes = path.read_bytes()
                    res = sniff_bytes(file_bytes, filename=rel)
                    results.append((rel, file_bytes, res))
            return sorted(results, key=lambda x: x[0])
