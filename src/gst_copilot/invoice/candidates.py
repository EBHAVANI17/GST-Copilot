"""Candidate extraction engine and bounding-box provenance for Phase 1A.

Extracts structured field candidates with confidence scoring and normalized
bounding boxes (0.0 - 1.0) for:
- PDF Invoices and Bills of Entry
- Excel, CSV, and GST Portal JSON records
"""

from __future__ import annotations

import io
import logging
import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from pypdf import PdfReader

from gst_copilot.ingest.splitter import ExtractedRecord
from gst_copilot.recon.rounding import to_paise

logger = logging.getLogger(__name__)

# Statutory patterns
_GSTIN_PATTERN = re.compile(r"\b([0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z])\b", re.IGNORECASE)
_INV_NO_PATTERN = re.compile(
    r"(?:Invoice\s*(?:No\.?|Number|#)|Bill\s*No\.?)\s*[:\-]?\s*([A-Za-z0-9\-_/]+)",
    re.IGNORECASE,
)
_DATE_ISO_PATTERN = re.compile(r"\b(\d{4})[-/](\d{1,2})[-/](\d{1,2})\b")
_DATE_DMY_PATTERN = re.compile(r"\b(\d{1,2})[-/](\d{1,2})[-/](\d{4})\b")

_TAXABLE_PATTERN = re.compile(
    r"(?:Taxable\s*Value|Subtotal|Taxable\s*Amount)\s*[:\-]?\s*(?:Rs\.?|INR|₹)?\s*([\d,]+\.?\d*)",
    re.IGNORECASE,
)
_CGST_PATTERN = re.compile(
    r"(?:CGST|Central\s*Tax)\s*[:\-]?\s*(?:Rs\.?|INR|₹)?\s*([\d,]+\.?\d*)",
    re.IGNORECASE,
)
_SGST_PATTERN = re.compile(
    r"(?:SGST|State\s*Tax)\s*[:\-]?\s*(?:Rs\.?|INR|₹)?\s*([\d,]+\.?\d*)",
    re.IGNORECASE,
)
_IGST_PATTERN = re.compile(
    r"(?:IGST|Integrated\s*Tax)\s*[:\-]?\s*(?:Rs\.?|INR|₹)?\s*([\d,]+\.?\d*)",
    re.IGNORECASE,
)
_CESS_PATTERN = re.compile(
    r"(?:Cess|Compensation\s*Cess)\s*[:\-]?\s*(?:Rs\.?|INR|₹)?\s*([\d,]+\.?\d*)",
    re.IGNORECASE,
)
_TOTAL_PATTERN = re.compile(
    r"(?:Total\s*Invoice\s*Value|Invoice\s*Total|Grand\s*Total|Total\s*Amount)\s*[:\-]?\s*(?:Rs\.?|INR|₹)?\s*([\d,]+\.?\d*)",
    re.IGNORECASE,
)
_POS_PATTERN = re.compile(
    r"(?:Place\s*of\s*Supply|POS|State\s*Code)\s*[:\-]?\s*(\d{2})\b", re.IGNORECASE
)

# Customs Bill of Entry specific patterns
_BOE_NO_PATTERN = re.compile(
    r"(?:Bill\s*of\s*Entry\s*(?:No\.?|Number)|B/?E\s*No\.?)\s*[:\-]?\s*(\d{7,10})\b",
    re.IGNORECASE,
)
_BOE_DATE_PATTERN = re.compile(
    r"(?:B/?E\s*Date|Bill\s*of\s*Entry\s*Date)\s*[:\-]?\s*(\d{1,2}[-/]\d{1,2}[-/]\d{4}|\d{4}[-/]\d{1,2}[-/]\d{1,2})",
    re.IGNORECASE,
)
_PORT_CODE_PATTERN = re.compile(
    r"(?:Port\s*Code|Customs\s*Location|Port)\s*[:\-]?\s*([A-Z]{2}[A-Z0-9]{3,4})\b",
    re.IGNORECASE,
)
_ASSESSABLE_PATTERN = re.compile(
    r"(?:Assessable\s*Value|CIF\s*Value)\s*[:\-]?\s*(?:Rs\.?|INR|₹)?\s*([\d,]+\.?\d*)",
    re.IGNORECASE,
)
_BCD_PATTERN = re.compile(
    r"(?:Basic\s*Customs\s*Duty|BCD)\s*[:\-]?\s*(?:Rs\.?|INR|₹)?\s*([\d,]+\.?\d*)",
    re.IGNORECASE,
)
_SWS_PATTERN = re.compile(
    r"(?:Social\s*Welfare\s*Surcharge|SWS)\s*[:\-]?\s*(?:Rs\.?|INR|₹)?\s*([\d,]+\.?\d*)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class CandidateExtraction:
    """An extracted field candidate with bounding box and provenance metadata."""

    field_name: str
    raw_value: str
    normalized_value: str
    confidence: Decimal  # 0.0000 - 1.0000
    page_number: int = 1
    bounding_box: dict[str, float] | None = None  # {"x0": 0.1, "y0": 0.2, "x1": 0.4, "y1": 0.25}
    source_coordinate: str | None = None
    ocr_source: str = "NATIVE_PDF_TEXT"  # NATIVE_PDF_TEXT, EXCEL_CELL, CSV_ROW, PORTAL_JSON
    is_inferred: bool = False
    inference_rule: str | None = None


def _format_bounding_box(
    start_char: int, end_char: int, total_chars: int, page_num: int
) -> dict[str, float]:
    """Calculate an approximate normalized bounding box (0.0-1.0) based on character offset."""
    if total_chars <= 0:
        return {"x0": 0.1, "y0": 0.1, "x1": 0.9, "y1": 0.2}
    y_ratio = max(0.0, min(1.0, start_char / total_chars))
    y0 = round(y_ratio * 0.8 + 0.1, 3)
    y1 = round(min(1.0, y0 + 0.03), 3)
    return {"x0": 0.15, "y0": y0, "x1": 0.85, "y1": y1}


def _clean_amount_str(raw: str) -> str:
    return raw.replace(",", "").replace("Rs.", "").replace("INR", "").replace("₹", "").strip()


def extract_pdf_candidates(pdf_bytes: bytes) -> list[CandidateExtraction]:
    """Extract candidate fields from a PDF document using layout regex parsing."""
    candidates: list[CandidateExtraction] = []

    pages_to_process: list[tuple[int, str, Any, str]] = []
    try:
        import fitz

        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        for idx, page in enumerate(doc):
            txt = page.get_text("text") or ""
            source = "NATIVE_PDF_TEXT"
            if not txt.strip():
                try:
                    import pytesseract
                    from PIL import Image

                    pix = page.get_pixmap(dpi=150)
                    img = Image.open(io.BytesIO(pix.tobytes("png")))
                    txt = pytesseract.image_to_string(img)
                    source = "OCR_TESSERACT"
                except Exception as exc:
                    logger.debug("OCR fallback skipped or failed: %s", exc)
            pages_to_process.append((idx + 1, txt, page, source))
    except Exception as exc:
        logger.debug("fitz parsing failed, falling back to pypdf: %s", exc)
        reader = PdfReader(io.BytesIO(pdf_bytes))
        for idx, page in enumerate(reader.pages):
            pages_to_process.append((idx + 1, page.extract_text() or "", None, "NATIVE_PDF_TEXT"))

    for page_num, text, fitz_page, ocr_source in pages_to_process:
        total_len = max(len(text), 1)

        def _get_bbox(
            start_char: int,
            end_char: int,
            raw_match_val: str,
            p_obj: Any = fitz_page,
            t_len: int = total_len,
            p_idx: int = page_num,
        ) -> dict[str, float]:
            if p_obj is not None:
                try:
                    rects = p_obj.search_for(raw_match_val.strip())
                    if rects:
                        r = rects[0]
                        w = max(float(p_obj.rect.width), 1.0)
                        h = max(float(p_obj.rect.height), 1.0)
                        return {
                            "x0": round(float(r.x0) / w, 3),
                            "y0": round(float(r.y0) / h, 3),
                            "x1": round(float(r.x1) / w, 3),
                            "y1": round(float(r.y1) / h, 3),
                        }
                except Exception as exc:
                    logger.debug("search_for failed: %s", exc)
            return _format_bounding_box(start_char, end_char, t_len, p_idx)

        # 1. Supplier and Recipient GSTIN
        for m in _GSTIN_PATTERN.finditer(text):
            val = m.group(1).upper()
            bbox = _get_bbox(m.start(), m.end(), m.group(0))
            prefix = text[max(0, m.start() - 30) : m.start()].lower()
            recipient_keys = ("recipient", "buyer", "customer", "bill to", "ship to")
            field_name = (
                "recipient_gstin" if any(k in prefix for k in recipient_keys) else "supplier_gstin"
            )
            candidates.append(
                CandidateExtraction(
                    field_name=field_name,
                    raw_value=m.group(0),
                    normalized_value=val,
                    confidence=Decimal("0.9500"),
                    page_number=page_num,
                    bounding_box=bbox,
                    source_coordinate=f"page:{page_num}:[{m.start()}:{m.end()}]",
                    ocr_source=ocr_source,
                )
            )

        # 2. Invoice Number
        m_inv = _INV_NO_PATTERN.search(text)
        if m_inv:
            val = m_inv.group(1).strip()
            bbox = _format_bounding_box(m_inv.start(), m_inv.end(), total_len, page_num)
            candidates.append(
                CandidateExtraction(
                    field_name="invoice_number",
                    raw_value=m_inv.group(0),
                    normalized_value=val,
                    confidence=Decimal("0.9000"),
                    page_number=page_num,
                    bounding_box=bbox,
                    source_coordinate=f"page:{page_num}:[{m_inv.start()}:{m_inv.end()}]",
                    ocr_source="NATIVE_PDF_TEXT",
                )
            )

        # 3. Invoice Date
        m_iso = _DATE_ISO_PATTERN.search(text)
        if m_iso:
            y, mo, d = int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3))
            norm_dt = f"{y:04d}-{mo:02d}-{d:02d}"
            bbox = _format_bounding_box(m_iso.start(), m_iso.end(), total_len, page_num)
            candidates.append(
                CandidateExtraction(
                    field_name="invoice_date",
                    raw_value=m_iso.group(0),
                    normalized_value=norm_dt,
                    confidence=Decimal("0.9500"),
                    page_number=page_num,
                    bounding_box=bbox,
                    source_coordinate=f"page:{page_num}:[{m_iso.start()}:{m_iso.end()}]",
                    ocr_source="NATIVE_PDF_TEXT",
                )
            )
        else:
            m_dmy = _DATE_DMY_PATTERN.search(text)
            if m_dmy:
                d, mo, y = int(m_dmy.group(1)), int(m_dmy.group(2)), int(m_dmy.group(3))
                norm_dt = f"{y:04d}-{mo:02d}-{d:02d}"
                bbox = _format_bounding_box(m_dmy.start(), m_dmy.end(), total_len, page_num)
                candidates.append(
                    CandidateExtraction(
                        field_name="invoice_date",
                        raw_value=m_dmy.group(0),
                        normalized_value=norm_dt,
                        confidence=Decimal("0.9200"),
                        page_number=page_num,
                        bounding_box=bbox,
                        source_coordinate=f"page:{page_num}:[{m_dmy.start()}:{m_dmy.end()}]",
                        ocr_source="NATIVE_PDF_TEXT",
                    )
                )

        # 4. Taxable Value
        m_taxable = _TAXABLE_PATTERN.search(text)
        if m_taxable:
            raw_amt = m_taxable.group(1)
            norm_amt = str(to_paise(Decimal(_clean_amount_str(raw_amt))))
            bbox = _format_bounding_box(m_taxable.start(), m_taxable.end(), total_len, page_num)
            candidates.append(
                CandidateExtraction(
                    field_name="taxable_value",
                    raw_value=raw_amt,
                    normalized_value=norm_amt,
                    confidence=Decimal("0.9200"),
                    page_number=page_num,
                    bounding_box=bbox,
                    source_coordinate=f"page:{page_num}:[{m_taxable.start()}:{m_taxable.end()}]",
                    ocr_source="NATIVE_PDF_TEXT",
                )
            )

        # 5. Taxes (CGST, SGST, IGST, Cess)
        for pattern, field_name in (
            (_CGST_PATTERN, "cgst"),
            (_SGST_PATTERN, "sgst"),
            (_IGST_PATTERN, "igst"),
            (_CESS_PATTERN, "cess"),
        ):
            m_tax = pattern.search(text)
            if m_tax:
                raw_amt = m_tax.group(1)
                norm_amt = str(to_paise(Decimal(_clean_amount_str(raw_amt))))
                bbox = _format_bounding_box(m_tax.start(), m_tax.end(), total_len, page_num)
                candidates.append(
                    CandidateExtraction(
                        field_name=field_name,
                        raw_value=raw_amt,
                        normalized_value=norm_amt,
                        confidence=Decimal("0.9000"),
                        page_number=page_num,
                        bounding_box=bbox,
                        source_coordinate=f"page:{page_num}:[{m_tax.start()}:{m_tax.end()}]",
                        ocr_source="NATIVE_PDF_TEXT",
                    )
                )

        # 6. Invoice Total
        m_tot = _TOTAL_PATTERN.search(text)
        if m_tot:
            raw_amt = m_tot.group(1)
            norm_amt = str(to_paise(Decimal(_clean_amount_str(raw_amt))))
            bbox = _format_bounding_box(m_tot.start(), m_tot.end(), total_len, page_num)
            candidates.append(
                CandidateExtraction(
                    field_name="invoice_total",
                    raw_value=raw_amt,
                    normalized_value=norm_amt,
                    confidence=Decimal("0.9500"),
                    page_number=page_num,
                    bounding_box=bbox,
                    source_coordinate=f"page:{page_num}:[{m_tot.start()}:{m_tot.end()}]",
                    ocr_source="NATIVE_PDF_TEXT",
                )
            )

        # 7. Bill of Entry Fields
        m_boe = _BOE_NO_PATTERN.search(text)
        if m_boe:
            val = m_boe.group(1).strip()
            bbox = _format_bounding_box(m_boe.start(), m_boe.end(), total_len, page_num)
            candidates.append(
                CandidateExtraction(
                    field_name="boe_number",
                    raw_value=m_boe.group(0),
                    normalized_value=val,
                    confidence=Decimal("0.9500"),
                    page_number=page_num,
                    bounding_box=bbox,
                    source_coordinate=f"page:{page_num}:[{m_boe.start()}:{m_boe.end()}]",
                    ocr_source="NATIVE_PDF_TEXT",
                )
            )

        m_port = _PORT_CODE_PATTERN.search(text)
        if m_port:
            val = m_port.group(1).upper()
            bbox = _format_bounding_box(m_port.start(), m_port.end(), total_len, page_num)
            candidates.append(
                CandidateExtraction(
                    field_name="port_code",
                    raw_value=m_port.group(0),
                    normalized_value=val,
                    confidence=Decimal("0.9200"),
                    page_number=page_num,
                    bounding_box=bbox,
                    source_coordinate=f"page:{page_num}:[{m_port.start()}:{m_port.end()}]",
                    ocr_source="NATIVE_PDF_TEXT",
                )
            )

        m_ass = _ASSESSABLE_PATTERN.search(text)
        if m_ass:
            raw_amt = m_ass.group(1)
            norm_amt = str(to_paise(Decimal(_clean_amount_str(raw_amt))))
            bbox = _format_bounding_box(m_ass.start(), m_ass.end(), total_len, page_num)
            candidates.append(
                CandidateExtraction(
                    field_name="assessable_value",
                    raw_value=raw_amt,
                    normalized_value=norm_amt,
                    confidence=Decimal("0.9200"),
                    page_number=page_num,
                    bounding_box=bbox,
                    source_coordinate=f"page:{page_num}:[{m_ass.start()}:{m_ass.end()}]",
                    ocr_source="NATIVE_PDF_TEXT",
                )
            )

        m_bcd = _BCD_PATTERN.search(text)
        if m_bcd:
            raw_amt = m_bcd.group(1)
            norm_amt = str(to_paise(Decimal(_clean_amount_str(raw_amt))))
            bbox = _format_bounding_box(m_bcd.start(), m_bcd.end(), total_len, page_num)
            candidates.append(
                CandidateExtraction(
                    field_name="basic_customs_duty",
                    raw_value=raw_amt,
                    normalized_value=norm_amt,
                    confidence=Decimal("0.9200"),
                    page_number=page_num,
                    bounding_box=bbox,
                    source_coordinate=f"page:{page_num}:[{m_bcd.start()}:{m_bcd.end()}]",
                    ocr_source="NATIVE_PDF_TEXT",
                )
            )

        m_sws = _SWS_PATTERN.search(text)
        if m_sws:
            raw_amt = m_sws.group(1)
            norm_amt = str(to_paise(Decimal(_clean_amount_str(raw_amt))))
            bbox = _format_bounding_box(m_sws.start(), m_sws.end(), total_len, page_num)
            candidates.append(
                CandidateExtraction(
                    field_name="social_welfare_surcharge",
                    raw_value=raw_amt,
                    normalized_value=norm_amt,
                    confidence=Decimal("0.9200"),
                    page_number=page_num,
                    bounding_box=bbox,
                    source_coordinate=f"page:{page_num}:[{m_sws.start()}:{m_sws.end()}]",
                    ocr_source="NATIVE_PDF_TEXT",
                )
            )

    return candidates


def extract_record_candidates(
    record: ExtractedRecord, ocr_source: str = "CSV_ROW"
) -> list[CandidateExtraction]:
    """Convert parsed tabular fields from an ExtractedRecord into CandidateExtraction entries."""
    candidates: list[CandidateExtraction] = []

    def add_candidate(field_name: str, val: Any) -> None:
        if val is None:
            return
        str_val = str(val).strip()
        if not str_val:
            return
        candidates.append(
            CandidateExtraction(
                field_name=field_name,
                raw_value=str_val,
                normalized_value=str_val,
                confidence=Decimal("0.9900"),
                page_number=1,
                bounding_box=None,
                source_coordinate=record.source_location,
                ocr_source=ocr_source,
            )
        )

    add_candidate("supplier_gstin", record.supplier_gstin)
    add_candidate("recipient_gstin", record.recipient_gstin)
    add_candidate("invoice_number", record.invoice_number)
    add_candidate("invoice_date", record.invoice_date)
    add_candidate("place_of_supply", record.place_of_supply)
    add_candidate("taxable_value", record.taxable_value)
    add_candidate("cgst", record.cgst)
    add_candidate("sgst", record.sgst)
    add_candidate("utgst", record.utgst)
    add_candidate("igst", record.igst)
    add_candidate("cess", record.cess)
    add_candidate("invoice_total", record.invoice_total)

    return candidates
