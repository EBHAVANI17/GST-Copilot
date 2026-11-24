"""Extract structured GST invoice data from PDF documents using pypdf.

Extracts:
- Supplier GSTIN (15-character statutory format)
- Invoice Number
- Invoice Date
- Place of Supply (2-digit state code)
- Taxable Value, CGST, SGST, IGST, and Total Invoice Value
"""

import io
import re
from datetime import date
from decimal import Decimal, InvalidOperation

from pypdf import PdfReader

from gst_copilot.invoice.check import InvoiceIn
from gst_copilot.recon.rounding import to_paise

_GSTIN_RE = re.compile(r"\b([0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z])\b", re.I)
_INV_NO_RE = re.compile(
    r"(?:Invoice\s*(?:No\.?|Number|#)|Bill\s*No\.?)\s*[:\-]?\s*([A-Za-z0-9\-_/]+)",
    re.I,
)
_DATE_ISO_RE = re.compile(r"\b(\d{4})[-/](\d{1,2})[-/](\d{1,2})\b")
_DATE_DMY_RE = re.compile(r"\b(\d{1,2})[-/](\d{1,2})[-/](\d{4})\b")

_TAXABLE_RE = re.compile(
    r"(?:Taxable\s*Value|Subtotal|Taxable\s*Amount)\s*[:\-]?\s*(?:Rs\.?|INR|₹)?\s*([\d,]+\.?\d*)",
    re.I,
)
_CGST_RE = re.compile(
    r"(?:CGST|Central\s*Tax)\s*[:\-]?\s*(?:Rs\.?|INR|₹)?\s*([\d,]+\.?\d*)",
    re.I,
)
_SGST_RE = re.compile(
    r"(?:SGST|State\s*Tax)\s*[:\-]?\s*(?:Rs\.?|INR|₹)?\s*([\d,]+\.?\d*)",
    re.I,
)
_IGST_RE = re.compile(
    r"(?:IGST|Integrated\s*Tax)\s*[:\-]?\s*(?:Rs\.?|INR|₹)?\s*([\d,]+\.?\d*)",
    re.I,
)
_TOTAL_RE = re.compile(
    r"(?:Total\s*Invoice\s*Value|Invoice\s*Total|Grand\s*Total|Total\s*Amount)\s*[:\-]?\s*(?:Rs\.?|INR|₹)?\s*([\d,]+\.?\d*)",
    re.I,
)
_POS_RE = re.compile(r"(?:Place\s*of\s*Supply|POS|State\s*Code)\s*[:\-]?\s*(\d{2})\b", re.I)


class InvoiceExtractionError(ValueError):
    """Raised when mandatory statutory fields cannot be extracted from an invoice document."""

    def __init__(
        self,
        message: str,
        missing_fields: list[str] | None = None,
        extracted_data: dict[str, str | None] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.missing_fields = missing_fields or []
        self.extracted_data = extracted_data or {}


def _to_decimal(val_str: str | None) -> Decimal | None:
    if not val_str:
        return None
    cleaned = val_str.replace(",", "").strip()
    try:
        return to_paise(Decimal(cleaned))
    except InvalidOperation:
        return None


def _parse_date(text: str) -> date | None:
    # 1. YYYY-MM-DD
    m_iso = _DATE_ISO_RE.search(text)
    if m_iso:
        y, m, d = int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3))
        try:
            return date(y, m, d)
        except ValueError:
            pass

    # 2. DD-MM-YYYY
    m_dmy = _DATE_DMY_RE.search(text)
    if m_dmy:
        d, m, y = int(m_dmy.group(1)), int(m_dmy.group(2)), int(m_dmy.group(3))
        try:
            return date(y, m, d)
        except ValueError:
            pass

    return None


def extract_invoice_from_pdf(data: bytes) -> InvoiceIn:
    """Read a PDF byte stream, extract statutory fields, and construct InvoiceIn.

    Raises:
        InvoiceExtractionError: If mandatory statutory fields (supplier_gstin,
        invoice_no, invoice_date, taxable_value) cannot be verified in the document.
    """
    reader = PdfReader(io.BytesIO(data))
    text_chunks: list[str] = []
    for page in reader.pages:
        txt = page.extract_text()
        if txt:
            text_chunks.append(txt)
    full_text = "\n".join(text_chunks)

    # 1. Mandatory & Optional Field Candidates
    gstins = _GSTIN_RE.findall(full_text)
    supplier_gstin = gstins[0].upper() if gstins else None
    recipient_gstin = gstins[1].upper() if len(gstins) > 1 else None

    inv_no_match = _INV_NO_RE.search(full_text)
    invoice_no = inv_no_match.group(1).strip() if inv_no_match else None

    inv_date = _parse_date(full_text)

    taxable_m = _TAXABLE_RE.search(full_text)
    taxable = _to_decimal(taxable_m.group(1) if taxable_m else None)

    # Validate Mandatory Statutory Fields (Zero Invented Fallbacks)
    missing_fields: list[str] = []
    if not supplier_gstin:
        missing_fields.append("supplier_gstin")
    if not invoice_no:
        missing_fields.append("invoice_no")
    if inv_date is None:
        missing_fields.append("invoice_date")
    if taxable is None:
        missing_fields.append("taxable_value")

    if missing_fields:
        partial_data = {
            "supplier_gstin": supplier_gstin,
            "recipient_gstin": recipient_gstin,
            "invoice_no": invoice_no,
            "invoice_date": inv_date.isoformat() if inv_date else None,
            "taxable_value": str(taxable) if taxable is not None else None,
        }
        raise InvoiceExtractionError(
            f"Missing mandatory statutory invoice field(s): {', '.join(missing_fields)}",
            missing_fields=missing_fields,
            extracted_data=partial_data,
        )

    # At this point, mandatory fields are verified to be present
    assert supplier_gstin is not None
    assert invoice_no is not None
    assert inv_date is not None
    assert taxable is not None

    # Place of supply: explicit code or default to supplier state code per IGST Act s.10/12
    pos_match = _POS_RE.search(full_text)
    pos = pos_match.group(1) if pos_match else supplier_gstin[:2]

    # Taxes: parsed from document, defaulting to 0.00 for unapplicable tax heads
    cgst_m = _CGST_RE.search(full_text)
    sgst_m = _SGST_RE.search(full_text)
    igst_m = _IGST_RE.search(full_text)
    total_m = _TOTAL_RE.search(full_text)

    cgst = _to_decimal(cgst_m.group(1) if cgst_m else None) or Decimal("0.00")
    sgst = _to_decimal(sgst_m.group(1) if sgst_m else None) or Decimal("0.00")
    igst = _to_decimal(igst_m.group(1) if igst_m else None) or Decimal("0.00")

    total_from_doc = _to_decimal(total_m.group(1) if total_m else None)
    total = total_from_doc if total_from_doc is not None else (taxable + cgst + sgst + igst)

    return InvoiceIn(
        supplier_gstin=supplier_gstin,
        recipient_gstin=recipient_gstin,
        invoice_no=invoice_no,
        invoice_date=inv_date,
        place_of_supply=pos,
        taxable_value=taxable,
        cgst=cgst,
        sgst=sgst,
        igst=igst,
        invoice_total=total,
    )
