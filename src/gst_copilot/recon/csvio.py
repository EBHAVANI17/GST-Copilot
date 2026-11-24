"""Read and write the two input files and the ground truth as CSV.

Amounts are Decimal (never float: 0.1 + 0.2 != 0.3), dates are YYYY-MM-DD.
A bad row raises ValueError naming the file, line and column.

INPUT CONTRACT
--------------
BOOKS_COLUMNS / GSTR2B_COLUMNS are the required base columns and are unchanged,
so existing files keep working. Optional columns extend them:

- cess: the fourth tax head. Absent means zero, as before.
- the statutory annotations in recon.annotations.SPEC. These are validated and
  written into Invoice.extra, which is what recon.gstr3b.compile_table4 reads.
  This is what makes the s.17(5), rule 37, dispute, in-transit, place-of-supply
  and s.77 branches reachable from an uploaded file.

Unknown columns are never silently discarded. A statutory-looking unknown column
is a hard error, because ignoring it would over-claim ITC. Any other unknown
column is accepted for backward compatibility and reported by unknown_columns()
so the API can disclose exactly what was not used.
"""

import csv
import io
from collections.abc import Iterable
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

from gst_copilot.recon.annotations import (
    annotations_for,
    is_statutory_column,
    parse_annotations,
)
from gst_copilot.recon.models import LABELS, Expected, Invoice, Source
from gst_copilot.recon.rounding import to_paise

BOOKS_COLUMNS = [
    "row_id", "supplier_gstin", "supplier_name", "invoice_no", "invoice_date",
    "taxable_value", "igst", "cgst", "sgst", "books_period",
]  # fmt: skip
GSTR2B_COLUMNS = [
    "row_id", "supplier_gstin", "trade_name", "invoice_no", "invoice_date",
    "taxable_value", "igst", "cgst", "sgst", "return_period", "itc_available",
]  # fmt: skip
EXPECTED_COLUMNS = ["books_id", "gstr2b_id", "label"]


def optional_columns(source: Source) -> list[str]:
    """Optional columns accepted for this source, in write order."""
    return ["cess", *annotations_for(source)]


def all_columns(source: Source) -> list[str]:
    base = BOOKS_COLUMNS if source == "books" else GSTR2B_COLUMNS
    return [*base, *optional_columns(source)]


def _fieldnames(text: str) -> list[str]:
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
    return list(reader.fieldnames or [])


def unknown_columns(text: str, source: Source) -> list[str]:
    """Columns present in the file that the contract does not use.

    Returned in file order so the caller can disclose them. Statutory-looking
    names never reach here: parse_invoices rejects those first.
    """
    known = set(all_columns(source))
    return [c for c in _fieldnames(text) if c not in known]


def write_invoices(path: Path, rows: Iterable[Invoice], source: Source) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(all_columns(source))
        for r in rows:
            common = [r.row_id, r.supplier_gstin, r.supplier_name, r.invoice_no,
                      r.invoice_date.isoformat(), f"{r.taxable_value:.2f}",
                      f"{r.igst:.2f}", f"{r.cgst:.2f}", f"{r.sgst:.2f}", r.period]  # fmt: skip
            base = common if source == "books" else [*common, "Y" if r.itc_available else "N"]
            optional = [f"{r.cess:.2f}"]
            for col in annotations_for(source):
                value = r.extra.get(col, "")
                optional.append("Y" if value == "true" else value)
            w.writerow([*base, *optional])


def read_invoices(path: Path, source: Source) -> list[Invoice]:
    return parse_invoices(path.read_text(encoding="utf-8-sig"), source, path.name)


def parse_invoices(text: str, source: Source, name: str = "file") -> list[Invoice]:
    """Rows from CSV text (a file or an upload). name is used in error messages."""
    columns = BOOKS_COLUMNS if source == "books" else GSTR2B_COLUMNS
    try:
        fieldnames = _fieldnames(text)
    except csv.Error as exc:
        raise ValueError(f"{name}: malformed CSV: {exc}") from None
    missing = set(columns) - set(fieldnames)
    if missing:
        raise ValueError(f"{name}: missing columns {sorted(missing)}")
    known = set(all_columns(source))
    unsupported = [c for c in fieldnames if c not in known and is_statutory_column(c)]
    if unsupported:
        raise ValueError(
            f"{name}: unsupported statutory columns {unsupported}. "
            "These cannot be ignored because they change ITC eligibility. "
            f"Supported annotations: {list(annotations_for(source))}"
        )
    try:
        reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
        return [_parse(row, source, name, line) for line, row in enumerate(reader, start=2)]
    except csv.Error as exc:
        raise ValueError(f"{name}: malformed CSV: {exc}") from None


def _parse(row: dict[str, str], source: Source, name: str, line: int) -> Invoice:
    def money(col: str) -> Decimal:
        raw = (row.get(col) or "0").strip().replace(",", "")
        try:
            return to_paise(Decimal(raw or "0"))
        except InvalidOperation:
            raise ValueError(f"{name} line {line}: {col} is not a number: {raw!r}") from None

    try:
        invoice_date = date.fromisoformat(row["invoice_date"].strip())
    except ValueError:
        raise ValueError(
            f"{name} line {line}: invoice_date must be YYYY-MM-DD: {row['invoice_date']!r}"
        ) from None
    books = source == "books"
    itc = (row.get("itc_available") or "Y").strip().upper()
    if itc not in {"Y", "N"}:
        raise ValueError(f"{name} line {line}: itc_available must be Y or N: {itc!r}")
    igst, cgst, sgst, cess = money("igst"), money("cgst"), money("sgst"), money("cess")
    extra = parse_annotations(row, source, name, line, igst + cgst + sgst + cess)
    return Invoice(
        row_id=(row.get("row_id") or "").strip() or f"{'R' if books else 'B'}{line - 1:04d}",
        source=source,
        supplier_gstin=row["supplier_gstin"].strip().upper(),
        supplier_name=(row["supplier_name"] if books else row["trade_name"]).strip(),
        invoice_no=row["invoice_no"].strip(),
        invoice_date=invoice_date,
        taxable_value=money("taxable_value"),
        igst=igst,
        cgst=cgst,
        sgst=sgst,
        cess=cess,
        period=(row["books_period"] if books else row["return_period"]).strip(),
        itc_available=itc == "Y",
        extra=extra,
    )


def write_expected(path: Path, rows: Iterable[Expected]) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(EXPECTED_COLUMNS)
        for e in rows:
            w.writerow([e.books_id or "", e.gstr2b_id or "", e.label])


def read_expected(path: Path) -> list[Expected]:
    with path.open(newline="", encoding="utf-8-sig") as f:
        out = []
        for line, row in enumerate(csv.DictReader(f), start=2):
            if row["label"] not in LABELS:
                raise ValueError(f"{path.name} line {line}: unknown label {row['label']!r}")
            out.append(Expected(row["books_id"] or None, row["gstr2b_id"] or None, row["label"]))  # type: ignore[arg-type]
        return out
