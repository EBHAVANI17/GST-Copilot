"""The sales register: one row per document line (invoice, credit note or debit note).

Amounts are Decimal, dates YYYY-MM-DD. A bad row raises ValueError naming the line and
column, like the purchase register reader (recon/csvio.py).
"""

import csv
import io
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Literal

DocType = Literal["invoice", "credit_note", "debit_note"]
SupplyType = Literal[
    "normal",  # taxable supply in India
    "export_wpay",  # export with payment of IGST
    "export_wopay",  # export under LUT / bond, no tax
    "sez_wpay",  # supply to an SEZ unit/developer with payment of IGST
    "sez_wopay",  # supply to SEZ under LUT, no tax
    "deemed_export",
    "nil",  # nil-rated
    "exempt",
    "non_gst",
]
DOC_TYPES: tuple[str, ...] = ("invoice", "credit_note", "debit_note")
SUPPLY_TYPES: tuple[str, ...] = (
    "normal", "export_wpay", "export_wopay", "sez_wpay", "sez_wopay", "deemed_export",
    "nil", "exempt", "non_gst",
)  # fmt: skip
ZERO = Decimal("0.00")

REQUIRED_COLUMNS = ["doc_no", "doc_date", "place_of_supply", "taxable_value"]
ALL_COLUMNS = [
    "row_id", "doc_type", "doc_no", "doc_date", "recipient_gstin", "recipient_name",
    "place_of_supply", "supply_type", "reverse_charge", "hsn", "uqc", "quantity", "rate",
    "taxable_value", "igst", "cgst", "sgst", "cess", "original_doc_no", "cancelled",
]  # fmt: skip


@dataclass(frozen=True)
class SalesLine:
    row_id: str
    doc_type: str
    doc_no: str
    doc_date: date
    place_of_supply: str  # 2-digit state code; "96" foreign country, "97" other territory
    taxable_value: Decimal
    igst: Decimal = ZERO
    cgst: Decimal = ZERO
    sgst: Decimal = ZERO
    cess: Decimal = ZERO
    recipient_gstin: str | None = None  # None: unregistered buyer (B2C)
    recipient_name: str | None = None
    supply_type: str = "normal"
    reverse_charge: bool = False  # tax payable by the recipient
    hsn: str | None = None
    uqc: str | None = None  # unit quantity code, e.g. NOS, KGS, OTH
    quantity: Decimal = ZERO
    rate: Decimal | None = None  # total GST %; derived from the tax if blank
    original_doc_no: str | None = None  # for credit and debit notes
    cancelled: bool = False

    @property
    def tax(self) -> Decimal:
        return self.igst + self.cgst + self.sgst

    @property
    def registered(self) -> bool:
        return bool(self.recipient_gstin)

    @property
    def sign(self) -> int:
        """Credit notes reduce liability."""
        return -1 if self.doc_type == "credit_note" else 1


def parse_sales(text: str, name: str = "sales register") -> list[SalesLine]:
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    missing = set(REQUIRED_COLUMNS) - set(reader.fieldnames or [])
    if missing:
        raise ValueError(f"{name}: missing columns {sorted(missing)}")
    return [_parse(row, name, line) for line, row in enumerate(reader, start=2)]


def _parse(row: dict[str, str], name: str, line: int) -> SalesLine:
    def get(col: str) -> str:
        return (row.get(col) or "").strip()

    def money(col: str, default: str = "0") -> Decimal:
        raw = get(col).replace(",", "") or default
        try:
            return Decimal(raw).quantize(Decimal("0.01"))
        except InvalidOperation:
            raise ValueError(f"{name} line {line}: {col} is not a number: {raw!r}") from None

    def flag(col: str) -> bool:
        return get(col).upper() in {"Y", "YES", "TRUE", "1"}

    doc_type = get("doc_type").lower().replace(" ", "_") or "invoice"
    if doc_type in ("credit", "cn"):
        doc_type = "credit_note"
    if doc_type in ("debit", "dn"):
        doc_type = "debit_note"
    if doc_type not in DOC_TYPES:
        raise ValueError(f"{name} line {line}: doc_type must be one of {', '.join(DOC_TYPES)}")
    supply = get("supply_type").lower() or "normal"
    if supply not in SUPPLY_TYPES:
        raise ValueError(
            f"{name} line {line}: supply_type must be one of {', '.join(SUPPLY_TYPES)}"
        )
    try:
        doc_date = date.fromisoformat(get("doc_date"))
    except ValueError:
        raise ValueError(f"{name} line {line}: doc_date must be YYYY-MM-DD") from None
    pos = get("place_of_supply").zfill(2) if get("place_of_supply") else ""
    if not (len(pos) == 2 and pos.isdigit()):
        raise ValueError(f"{name} line {line}: place_of_supply must be a 2-digit state code")
    if not get("doc_no"):
        raise ValueError(f"{name} line {line}: doc_no is empty")
    rate_raw = get("rate").rstrip("%")
    return SalesLine(
        row_id=get("row_id") or str(line),
        doc_type=doc_type,
        doc_no=get("doc_no"),
        doc_date=doc_date,
        place_of_supply=pos,
        taxable_value=money("taxable_value"),
        igst=money("igst"),
        cgst=money("cgst"),
        sgst=money("sgst"),
        cess=money("cess"),
        recipient_gstin=get("recipient_gstin").upper() or None,
        recipient_name=get("recipient_name") or None,
        supply_type=supply,
        reverse_charge=flag("reverse_charge"),
        hsn=get("hsn").replace(" ", "") or None,
        uqc=get("uqc").upper() or None,
        quantity=money("quantity"),
        rate=money("rate") if rate_raw else None,
        original_doc_no=get("original_doc_no") or None,
        cancelled=flag("cancelled"),
    )
