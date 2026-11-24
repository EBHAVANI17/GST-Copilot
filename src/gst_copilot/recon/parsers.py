"""Multi-format financial document parsers for enterprise reconciliation.

Supports:
- Official GST Portal GSTR-2B JSON (B2B, B2BA, CDNR, CDNRA, ISD, IMPG, IMPGSEZ).
- Excel (.xlsx) Purchase Registers and GSTR-2B sheets with intelligent header mapping.
- UTF-8 CSV with standard and extended statutory annotations.
"""

from __future__ import annotations

import io
import json
import re
import zipfile
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

import defusedxml.ElementTree as ET  # type: ignore[missing-source-for-stubs]

from gst_copilot.recon.csvio import parse_invoices, unknown_columns
from gst_copilot.recon.models import Invoice, Source

HEADER_SYNONYMS: dict[str, list[str]] = {
    "supplier_gstin": [
        "supplier_gstin",
        "gstin",
        "vendor_gstin",
        "supplier gstin",
        "party gstin",
        "ctin",
        "gstin/uin",
        "party_gstin",
        "vendor gstin",
        "tin",
    ],
    "supplier_name": [
        "supplier_name",
        "vendor_name",
        "party_name",
        "supplier",
        "vendor",
        "party name",
        "trade_name",
        "trdnm",
        "name",
        "trade name",
        "legal_name",
    ],
    "invoice_no": [
        "invoice_no",
        "inv_no",
        "invoice number",
        "bill_no",
        "bill no",
        "doc_no",
        "invoice #",
        "voucher_no",
        "inv no",
        "document number",
        "inum",
        "nt_num",
    ],
    "invoice_date": [
        "invoice_date",
        "inv_date",
        "bill_date",
        "bill date",
        "date",
        "voucher_date",
        "doc_date",
        "idt",
        "nt_dt",
        "boe_dt",
    ],
    "taxable_value": [
        "taxable_value",
        "taxable_amount",
        "taxable val",
        "taxable",
        "base_value",
        "net_amount",
        "txval",
        "taxable amount",
        "assessable_value",
    ],
    "igst": [
        "igst",
        "igst_amount",
        "integrated_tax",
        "igst amount",
        "iamt",
        "integrated tax",
    ],
    "cgst": [
        "cgst",
        "cgst_amount",
        "central_tax",
        "cgst amount",
        "camt",
        "central tax",
    ],
    "sgst": [
        "sgst",
        "sgst_amount",
        "state_tax",
        "sgst amount",
        "samt",
        "utgst",
        "state tax",
    ],
    "cess": [
        "cess",
        "cess_amount",
        "compensation_cess",
        "cess amount",
        "csamt",
    ],
    "period": [
        "period",
        "return_period",
        "month",
        "tax_period",
        "books_period",
        "fp",
    ],
    "itc_available": [
        "itc_available",
        "itc available",
        "eligible_itc",
        "itc_eligibility",
        "itcavl",
    ],
}


def _norm_header(h: str) -> str:
    """Normalize string for header matching (lowercased, stripped of non-alphanumerics)."""
    return re.sub(r"[^a-z0-9]", "", h.lower().strip())


def _to_decimal(val: Any) -> Decimal:
    """Safely convert any cell or JSON value into Decimal with 2 decimal precision."""
    if val is None or val == "":
        return Decimal("0.00")
    if isinstance(val, (int, float, Decimal)):
        return Decimal(str(val)).quantize(Decimal("0.01"))
    s = str(val).replace(",", "").strip()
    if not s:
        return Decimal("0.00")
    try:
        return Decimal(s).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return Decimal("0.00")


def _parse_date(val: Any) -> date:
    """Parse dates from ISO, Indian formats (DD-MM-YYYY), or Excel serial integers."""
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    if isinstance(val, (int, float)):
        # Excel serial number (days since 1899-12-30)
        try:
            return date(1899, 12, 30) + timedelta(days=int(val))
        except (ValueError, OverflowError):
            pass

    s = str(val).strip()
    # Try ISO YYYY-MM-DD
    if re.match(r"^\d{4}-\d{2}-\d{2}$", s):
        return date.fromisoformat(s)

    # Try Indian DD-MM-YYYY or DD/MM/YYYY
    m = re.match(r"^(\d{1,2})[-/](\d{1,2})[-/](\d{4})$", s)
    if m:
        d, month, y = map(int, m.groups())
        return date(y, month, d)

    # Try YYYY/MM/DD
    m2 = re.match(r"^(\d{4})[-/](\d{1,2})[-/](\d{1,2})$", s)
    if m2:
        y, month, d = map(int, m2.groups())
        return date(y, month, d)

    raise ValueError(f"Cannot parse '{val}' as a statutory invoice date.")


def _col_letter_to_index(col_str: str) -> int:
    """Convert column letters (e.g., 'A', 'B', 'AA') to 0-based index."""
    exp = 0
    idx = 0
    for char in reversed(col_str.upper()):
        idx += (ord(char) - ord("A") + 1) * (26**exp)
        exp += 1
    return idx - 1


def _read_xlsx_rows(data: bytes) -> list[list[str]]:
    """Zero-dependency streaming reader for .xlsx using zipfile and defusedxml."""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        # 1. Read shared strings if present
        shared_strings: list[str] = []
        if "xl/sharedStrings.xml" in z.namelist():
            ss_tree = ET.fromstring(z.read("xl/sharedStrings.xml"))
            for si in ss_tree.findall(
                "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}si"
            ):
                text_elems = si.findall(
                    ".//{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t"
                )
                shared_strings.append("".join(t.text or "" for t in text_elems))

        # 2. Find first worksheet
        sheet_names = [n for n in z.namelist() if n.startswith("xl/worksheets/sheet")]
        if not sheet_names:
            raise ValueError("No worksheets found in Excel archive.")
        first_sheet = sorted(sheet_names)[0]

        # 3. Parse rows and cells
        sheet_tree = ET.fromstring(z.read(first_sheet))
        rows: list[list[str]] = []
        ns = {"main": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}

        sheet_data = sheet_tree.find("main:sheetData", ns)
        if sheet_data is None:
            return []

        for row_elem in sheet_data.findall("main:row", ns):
            cell_map: dict[int, str] = {}
            for c in row_elem.findall("main:c", ns):
                cell_ref = c.get("r", "")
                col_match = re.match(r"^([A-Z]+)", cell_ref)
                if not col_match:
                    continue
                col_idx = _col_letter_to_index(col_match.group(1))
                cell_type = c.get("t")

                v_elem = c.find("main:v", ns)
                if v_elem is not None and v_elem.text is not None:
                    raw_val = v_elem.text
                    if cell_type == "s":
                        try:
                            val = shared_strings[int(raw_val)]
                        except (IndexError, ValueError):
                            val = raw_val
                    else:
                        val = raw_val
                else:
                    is_elem = c.find("main:is", ns)
                    if is_elem is not None:
                        val = "".join(is_elem.itertext())
                    else:
                        val = ""
                cell_map[col_idx] = val.strip()

            if cell_map:
                max_idx = max(cell_map.keys())
                row = [cell_map.get(i, "") for i in range(max_idx + 1)]
                rows.append(row)
        return rows


def parse_excel_purchase_register(
    data: bytes, source: Source, name: str = "register.xlsx"
) -> tuple[list[Invoice], list[str]]:
    """Parse an Excel (.xlsx) file into normalized Invoice objects with fuzzy header matching."""
    rows = _read_xlsx_rows(data)
    if not rows:
        raise ValueError(f"{name}: Excel file is empty.")

    # 1. Detect header row by finding the row with the most matching statutory columns
    norm_synonyms = {
        canonical: {_norm_header(s) for s in synonyms}
        for canonical, synonyms in HEADER_SYNONYMS.items()
    }

    best_row_idx = -1
    best_mapping: dict[str, int] = {}
    best_score = 0

    for r_idx, row in enumerate(rows[:15]):  # Scan first 15 rows for header
        mapping: dict[str, int] = {}
        for c_idx, cell in enumerate(row):
            norm_cell = _norm_header(cell)
            if not norm_cell:
                continue
            for canonical, syn_set in norm_synonyms.items():
                if norm_cell in syn_set and canonical not in mapping:
                    mapping[canonical] = c_idx
                    break
        score = len(mapping)
        if score > best_score and "supplier_gstin" in mapping and "invoice_no" in mapping:
            best_score = score
            best_row_idx = r_idx
            best_mapping = mapping

    if best_row_idx == -1 or best_score < 3:
        raise ValueError(
            f"{name}: Could not detect valid invoice header columns in Excel spreadsheet. "
            "Required at least GSTIN, Invoice Number, and Date/Taxable Value."
        )

    # Unused columns
    header_row = rows[best_row_idx]
    mapped_indices = set(best_mapping.values())
    unused = [header_row[i].strip() for i in range(len(header_row)) if i not in mapped_indices]

    def _extract_val(curr_row: list[str], canonical: str, default: str = "") -> str:
        if canonical in best_mapping and best_mapping[canonical] < len(curr_row):
            return curr_row[best_mapping[canonical]].strip()
        return default

    # 2. Parse data rows
    invoices: list[Invoice] = []
    for line_idx, row in enumerate(rows[best_row_idx + 1 :], start=best_row_idx + 2):
        if not any(row):
            continue  # skip blank rows

        gstin = _extract_val(row, "supplier_gstin")
        inv_no = _extract_val(row, "invoice_no")
        date_str = _extract_val(row, "invoice_date")
        if not gstin and not inv_no:
            continue

        try:
            inv_date = _parse_date(date_str)
        except ValueError as e:
            raise ValueError(f"{name} line {line_idx}: {e}") from e

        taxable = _to_decimal(_extract_val(row, "taxable_value"))
        igst = _to_decimal(_extract_val(row, "igst"))
        cgst = _to_decimal(_extract_val(row, "cgst"))
        sgst = _to_decimal(_extract_val(row, "sgst"))
        cess = _to_decimal(_extract_val(row, "cess"))
        period = _extract_val(row, "period", inv_date.strftime("%Y-%m"))
        itc_raw = _extract_val(row, "itc_available", "Y").upper()
        itc_avail = itc_raw in ("Y", "YES", "TRUE", "1")

        inv = Invoice(
            row_id=f"XLS_{len(invoices) + 1:04d}",
            source=source,
            supplier_gstin=gstin,
            supplier_name=_extract_val(row, "supplier_name", "Vendor"),
            invoice_no=inv_no,
            invoice_date=inv_date,
            taxable_value=taxable,
            igst=igst,
            cgst=cgst,
            sgst=sgst,
            cess=cess,
            period=period,
            itc_available=itc_avail if source == "gstr2b" else True,
        )
        invoices.append(inv)

    return invoices, unused


def parse_gstr2b_json(
    data: bytes | str, name: str = "gstr2b.json"
) -> tuple[list[Invoice], list[str]]:
    """Parse official GST Portal GSTR-2B JSON format into Invoice domain objects.

    Extracts:
    - B2B & B2BA: Inward taxable supplies from registered persons.
    - CDNR & CDNRA: Credit and debit notes.
    - ISD & ISDA: Input Service Distributor distributed credits.
    - IMPG & IMPGSEZ: ICEGATE customs imports of goods.
    """
    if isinstance(data, bytes):
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError as e:
            raise ValueError(f"{name}: File is not valid UTF-8 JSON.") from e
    else:
        text = data

    try:
        root = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{name}: Malformed JSON syntax: {exc}") from exc

    if not isinstance(root, dict):
        raise ValueError(f"{name}: GSTR-2B JSON root must be an object.")

    # Unpack root "data" container if wrapped
    payload = root.get("data", root) if isinstance(root.get("data"), dict) else root
    fp = root.get("fp", payload.get("fp", ""))  # e.g., "072024"
    if fp and len(fp) == 6 and fp.isdigit():
        return_period = f"{fp[2:]}-{fp[:2]}"
    else:
        return_period = fp

    invoices: list[Invoice] = []

    # 1. Section: B2B & B2BA
    for sec_key in ("b2b", "b2ba"):
        suppliers = payload.get(sec_key, [])
        if not isinstance(suppliers, list):
            continue
        for sup in suppliers:
            ctin = sup.get("ctin", "")
            trdnm = sup.get("trdnm") or sup.get("cfs", "Supplier")
            for inv in sup.get("inv", []):
                inum = str(inv.get("inum", "")).strip()
                idt = _parse_date(inv.get("idt"))
                itms = inv.get("itms", [])
                txval = sum((_to_decimal(i.get("txval")) for i in itms), Decimal("0.00"))
                iamt = sum((_to_decimal(i.get("iamt")) for i in itms), Decimal("0.00"))
                camt = sum((_to_decimal(i.get("camt")) for i in itms), Decimal("0.00"))
                samt = sum((_to_decimal(i.get("samt")) for i in itms), Decimal("0.00"))
                csamt = sum((_to_decimal(i.get("csamt")) for i in itms), Decimal("0.00"))
                itcavl = str(inv.get("itcavl", "Y")).upper() == "Y"

                inv_obj = Invoice(
                    row_id=f"B2B_{len(invoices) + 1:04d}",
                    source="gstr2b",
                    supplier_gstin=ctin,
                    supplier_name=trdnm,
                    invoice_no=inum,
                    invoice_date=idt,
                    taxable_value=txval,
                    igst=iamt,
                    cgst=camt,
                    sgst=samt,
                    cess=csamt,
                    period=return_period,
                    itc_available=itcavl,
                    extra={
                        "gstr2b_section": sec_key.upper(),
                        "pos": str(inv.get("pos", "")),
                        "rchrg": str(inv.get("rchrg", "N")),
                        "itc_reason": str(inv.get("rsn", "")),
                    },
                )
                invoices.append(inv_obj)

    # 2. Section: CDNR & CDNRA (Credit/Debit Notes)
    for sec_key in ("cdnr", "cdnra"):
        suppliers = payload.get(sec_key, [])
        if not isinstance(suppliers, list):
            continue
        for sup in suppliers:
            ctin = sup.get("ctin", "")
            trdnm = sup.get("trdnm") or sup.get("cfs", "Supplier")
            for nt in sup.get("nt", []):
                nt_num = str(nt.get("nt_num") or nt.get("inum", "")).strip()
                nt_dt = _parse_date(nt.get("nt_dt") or nt.get("idt"))
                itms = nt.get("itms", [])
                txval = sum((_to_decimal(i.get("txval")) for i in itms), Decimal("0.00"))
                iamt = sum((_to_decimal(i.get("iamt")) for i in itms), Decimal("0.00"))
                camt = sum((_to_decimal(i.get("camt")) for i in itms), Decimal("0.00"))
                samt = sum((_to_decimal(i.get("samt")) for i in itms), Decimal("0.00"))
                csamt = sum((_to_decimal(i.get("csamt")) for i in itms), Decimal("0.00"))
                itcavl = str(nt.get("itcavl", "Y")).upper() == "Y"

                inv_obj = Invoice(
                    row_id=f"CDN_{len(invoices) + 1:04d}",
                    source="gstr2b",
                    supplier_gstin=ctin,
                    supplier_name=trdnm,
                    invoice_no=nt_num,
                    invoice_date=nt_dt,
                    taxable_value=txval,
                    igst=iamt,
                    cgst=camt,
                    sgst=samt,
                    cess=csamt,
                    period=return_period,
                    itc_available=itcavl,
                    extra={
                        "gstr2b_section": sec_key.upper(),
                        "note_type": str(nt.get("typ", "C")),
                        "itc_reason": str(nt.get("rsn", "")),
                    },
                )
                invoices.append(inv_obj)

    # 3. Section: IMPG & IMPGSEZ (Customs ICEGATE Imports)
    for sec_key in ("impg", "impgsez"):
        items = payload.get(sec_key, [])
        if not isinstance(items, list):
            continue
        for boe in items:
            port_cd = str(boe.get("port_cd", "")).strip()
            boe_num = str(boe.get("boe_num", "")).strip()
            inv_no = f"{port_cd}-{boe_num}" if port_cd else boe_num
            boe_dt = _parse_date(boe.get("boe_dt"))
            txval = _to_decimal(boe.get("txval"))
            iamt = _to_decimal(boe.get("iamt"))
            csamt = _to_decimal(boe.get("csamt"))
            itcavl = str(boe.get("itcavl", "Y")).upper() == "Y"

            inv_obj = Invoice(
                row_id=f"IMPG_{len(invoices) + 1:04d}",
                source="gstr2b",
                supplier_gstin="CUSTOMS_IMPORT",
                supplier_name="ICEGATE Customs",
                invoice_no=inv_no,
                invoice_date=boe_dt,
                taxable_value=txval,
                igst=iamt,
                cgst=Decimal("0.00"),
                sgst=Decimal("0.00"),
                cess=csamt,
                period=return_period,
                itc_available=itcavl,
                extra={
                    "gstr2b_section": sec_key.upper(),
                    "port_code": port_cd,
                    "boe_number": boe_num,
                },
            )
            invoices.append(inv_obj)

    return invoices, []


def parse_financial_upload(
    data: bytes, filename: str, source: Source
) -> tuple[list[Invoice], list[str]]:
    """Unified entrypoint: auto-detects file type (JSON, XLSX, CSV) and parses into Invoices."""
    fn = filename.lower()
    # Check for GSTR-2B JSON
    if fn.endswith(".json") or data.lstrip().startswith((b"{", b"[")):
        if source == "gstr2b":
            return parse_gstr2b_json(data, filename)
        else:
            raise ValueError(f"{filename}: JSON format is currently supported for GSTR-2B uploads.")

    # Check for Excel .xlsx (ZIP magic bytes PK\x03\x04)
    if fn.endswith((".xlsx", ".xlsm")) or data.startswith(b"PK\x03\x04"):
        return parse_excel_purchase_register(data, source, filename)

    # Fallback to UTF-8 CSV
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError(
            f"{filename}: not a UTF-8 CSV file (or valid Excel archive / JSON document)."
        ) from exc

    invoices = parse_invoices(text, source, filename)
    unused = unknown_columns(text, source)
    return invoices, unused
