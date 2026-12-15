"""Draft GSTR-1 tables and GSTR-3B Tables 3.1 and 3.2 from one sales register (ADR 0033).

Everything here is arithmetic over the uploaded rows: no figure is invented. Where the
law sets a number that this repository cannot check against the official text (the B2CL
invoice value limit, the HSN summary split), the number is a parameter, the draft says
which value it used, and the assumption is listed as unverified.
"""

import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from gst_copilot.returns.sales import ZERO, SalesLine

# Large inter-state invoices to unregistered buyers go to B2CL instead of B2CS. The limit
# was Rs 2,50,000 and, as we read the 2024 amendment to rule 59, Rs 1,00,000 from
# 1 August 2024. Unverified here: a firm can pass its own value.
B2CL_LIMIT_OLD = Decimal("250000")
B2CL_LIMIT_NEW = Decimal("100000")
B2CL_LIMIT_FROM = date(2024, 8, 1)

ZERO_RATED = {"export_wpay", "export_wopay", "sez_wpay", "sez_wopay"}
NIL_EXEMPT_NON_GST = {"nil", "exempt", "non_gst"}
FOREIGN_POS = "96"

DISCLAIMER = (
    "Draft return preparation aid, not tax advice. Every figure is a sum of rows in the "
    "uploaded sales register; check it against your books and the portal before filing."
)


def b2cl_limit_on(day: date) -> Decimal:
    return B2CL_LIMIT_NEW if day >= B2CL_LIMIT_FROM else B2CL_LIMIT_OLD


@dataclass
class Amounts:
    taxable_value: Decimal = ZERO
    igst: Decimal = ZERO
    cgst: Decimal = ZERO
    sgst: Decimal = ZERO
    cess: Decimal = ZERO

    def add(self, line: SalesLine, sign: int = 1) -> None:
        self.taxable_value += sign * line.taxable_value
        self.igst += sign * line.igst
        self.cgst += sign * line.cgst
        self.sgst += sign * line.sgst
        self.cess += sign * line.cess

    @property
    def tax(self) -> Decimal:
        return self.igst + self.cgst + self.sgst + self.cess

    def as_dict(self) -> dict[str, str]:
        return {
            "taxable_value": f"{self.taxable_value:.2f}",
            "igst": f"{self.igst:.2f}",
            "cgst": f"{self.cgst:.2f}",
            "sgst": f"{self.sgst:.2f}",
            "cess": f"{self.cess:.2f}",
        }


@dataclass
class HsnEntry:
    quantity: Decimal = ZERO
    amounts: Amounts = field(default_factory=Amounts)


@dataclass
class Document:
    """One invoice or note: its lines grouped by doc_no."""

    doc_type: str
    doc_no: str
    doc_date: date
    place_of_supply: str
    recipient_gstin: str | None
    recipient_name: str | None
    supply_type: str
    reverse_charge: bool
    original_doc_no: str | None
    lines: list[SalesLine] = field(default_factory=list)
    by_rate: dict[Decimal, Amounts] = field(default_factory=dict)

    @property
    def value(self) -> Decimal:
        return sum((ln.taxable_value + ln.tax + ln.cess for ln in self.lines), ZERO)

    @property
    def row_ids(self) -> list[str]:
        return [ln.row_id for ln in self.lines]


@dataclass
class Draft:
    supplier_state: str
    b2cl_limit: Decimal
    b2b: list[dict[str, object]]
    b2cl: list[dict[str, object]]
    b2cs: list[dict[str, object]]
    exports: list[dict[str, object]]
    cdnr: list[dict[str, object]]
    cdnur: list[dict[str, object]]
    nil_exempt: list[dict[str, object]]
    hsn_b2b: list[dict[str, object]]
    hsn_b2c: list[dict[str, object]]
    documents: list[dict[str, object]]
    table_3_1: dict[str, dict[str, str]]
    table_3_2: list[dict[str, str]]
    warnings: list[str]
    assumptions: list[dict[str, object]]
    counts: dict[str, int]
    disclaimer: str = DISCLAIMER


def rate_of(line: SalesLine) -> Decimal:
    """The line's total GST rate: as given, else worked out from tax / taxable value."""
    if line.rate is not None:
        return line.rate
    if line.taxable_value == 0:
        return ZERO
    pct = (line.tax / line.taxable_value * 100).quantize(Decimal("0.01"))
    # Round to the nearest quarter point: 2.5, 5, 12, 18, 28, 40 and 0.25 all survive.
    return (pct * 4).quantize(Decimal("1")) / 4


def _group(lines: list[SalesLine]) -> list[Document]:
    docs: dict[tuple[str, str], Document] = {}
    for ln in lines:
        key = (ln.doc_type, ln.doc_no)
        doc = docs.get(key)
        if doc is None:
            doc = docs[key] = Document(
                doc_type=ln.doc_type,
                doc_no=ln.doc_no,
                doc_date=ln.doc_date,
                place_of_supply=ln.place_of_supply,
                recipient_gstin=ln.recipient_gstin,
                recipient_name=ln.recipient_name,
                supply_type=ln.supply_type,
                reverse_charge=ln.reverse_charge,
                original_doc_no=ln.original_doc_no,
            )
        doc.lines.append(ln)
        doc.by_rate.setdefault(rate_of(ln), Amounts()).add(ln)
    return list(docs.values())


def _rates(doc: Document) -> list[dict[str, object]]:
    return [{"rate": f"{r:.2f}", **a.as_dict()} for r, a in sorted(doc.by_rate.items())]


def _doc_row(doc: Document, **extra: object) -> dict[str, object]:
    return {
        "doc_no": doc.doc_no,
        "doc_date": doc.doc_date.isoformat(),
        "recipient_gstin": doc.recipient_gstin,
        "recipient_name": doc.recipient_name,
        "place_of_supply": doc.place_of_supply,
        "value": f"{doc.value:.2f}",
        "rates": _rates(doc),
        "row_ids": doc.row_ids,
        **extra,
    }


INVOICE_TYPE = {
    "normal": "Regular",
    "sez_wpay": "SEZ supplies with payment",
    "sez_wopay": "SEZ supplies without payment",
    "deemed_export": "Deemed exports",
}


def _series(doc_no: str) -> str:
    """The series a number belongs to: everything but its trailing digits."""
    m = re.match(r"^(.*?)(\d+)$", doc_no)
    return m.group(1) if m else doc_no


def _number(doc_no: str) -> int:
    m = re.search(r"(\d+)$", doc_no)
    return int(m.group(1)) if m else 0


def compile_outward(
    lines: list[SalesLine], supplier_state: str, b2cl_limit: Decimal | None = None
) -> Draft:
    warnings: list[str] = []
    live = [ln for ln in lines if not ln.cancelled]
    docs = _group(live)
    by_no = {d.doc_no: d for d in docs if d.doc_type == "invoice"}
    first_day = min((ln.doc_date for ln in lines), default=date.today())
    limit = b2cl_limit if b2cl_limit is not None else b2cl_limit_on(first_day)

    def inter(doc: Document) -> bool:
        return doc.place_of_supply != supplier_state

    def is_b2cl(doc: Document) -> bool:
        return inter(doc) and doc.value > limit

    for ln in live:
        intra = ln.place_of_supply == supplier_state
        where = f"row {ln.row_id} ({ln.doc_no})"
        if ln.supply_type in ZERO_RATED or ln.supply_type in NIL_EXEMPT_NON_GST:
            if ln.supply_type in {"export_wopay", "sez_wopay"} | NIL_EXEMPT_NON_GST and ln.tax:
                warnings.append(f"{where}: {ln.supply_type} carries tax; expected none.")
            if ln.supply_type in {"export_wpay", "sez_wpay"} and (ln.cgst or ln.sgst):
                warnings.append(f"{where}: exports and SEZ supplies take IGST, not CGST/SGST.")
            if ln.supply_type.startswith("export") and ln.registered:
                warnings.append(f"{where}: an export with a recipient GSTIN; check the type.")
            continue
        if intra and ln.igst:
            warnings.append(f"{where}: place of supply is your state but IGST is charged.")
        if not intra and (ln.cgst or ln.sgst):
            warnings.append(f"{where}: inter-state supply charged CGST/SGST; expected IGST.")
        if ln.cgst != ln.sgst:
            warnings.append(f"{where}: CGST {ln.cgst} and SGST {ln.sgst} differ.")
        if ln.reverse_charge and ln.tax:
            warnings.append(f"{where}: reverse charge supply shows tax; the buyer pays it.")
        if ln.registered and len(ln.recipient_gstin or "") != 15:
            warnings.append(f"{where}: recipient GSTIN is not 15 characters.")

    b2b: list[dict[str, object]] = []
    b2cl: list[dict[str, object]] = []
    exports: list[dict[str, object]] = []
    cdnr: list[dict[str, object]] = []
    cdnur: list[dict[str, object]] = []
    b2cs: dict[tuple[str, Decimal], Amounts] = defaultdict(Amounts)
    nil: dict[tuple[str, str], dict[str, Decimal]] = {}

    def nil_add(doc: Document, sign: int) -> None:
        key = (
            "Inter-state" if inter(doc) else "Intra-state",
            "registered" if doc.recipient_gstin else "unregistered",
        )
        bucket = nil.setdefault(key, {"nil": ZERO, "exempt": ZERO, "non_gst": ZERO})
        for ln in doc.lines:
            bucket[ln.supply_type] += sign * ln.taxable_value

    for doc in docs:
        sign = -1 if doc.doc_type == "credit_note" else 1
        note = doc.doc_type != "invoice"
        if doc.supply_type in NIL_EXEMPT_NON_GST:
            nil_add(doc, sign)
            continue
        if doc.supply_type.startswith("export"):
            if note:
                cdnur.append(
                    _doc_row(
                        doc,
                        note_type=doc.doc_type,
                        original_doc_no=doc.original_doc_no,
                        ur_type="EXPWP" if doc.supply_type == "export_wpay" else "EXPWOP",
                    )
                )
            else:
                exports.append(
                    _doc_row(
                        doc, export_type="WPAY" if doc.supply_type == "export_wpay" else "WOPAY"
                    )
                )
            continue
        if doc.recipient_gstin:
            if note:
                cdnr.append(
                    _doc_row(
                        doc,
                        note_type=doc.doc_type,
                        original_doc_no=doc.original_doc_no,
                        reverse_charge=doc.reverse_charge,
                    )
                )
            else:
                b2b.append(
                    _doc_row(
                        doc,
                        reverse_charge=doc.reverse_charge,
                        invoice_type=INVOICE_TYPE.get(doc.supply_type, "Regular"),
                    )
                )
            continue
        if doc.supply_type in {"sez_wpay", "sez_wopay", "deemed_export"}:
            warnings.append(f"{doc.doc_no}: {doc.supply_type} needs the recipient's GSTIN.")
        if note:
            orig = by_no.get(doc.original_doc_no or "")
            if orig is not None and is_b2cl(orig):
                cdnur.append(
                    _doc_row(
                        doc,
                        note_type=doc.doc_type,
                        original_doc_no=doc.original_doc_no,
                        ur_type="B2CL",
                    )
                )
                continue
            if orig is None and doc.original_doc_no is None and is_b2cl(doc):
                warnings.append(f"{doc.doc_no}: large inter-state note with no original_doc_no.")
            for ln in doc.lines:
                b2cs[(doc.place_of_supply, rate_of(ln))].add(ln, sign)
            continue
        if is_b2cl(doc):
            b2cl.append(_doc_row(doc))
            continue
        for ln in doc.lines:
            b2cs[(doc.place_of_supply, rate_of(ln))].add(ln)

    b2cs_rows: list[dict[str, object]] = [
        {
            "place_of_supply": pos,
            "supply": "Inter-state" if pos != supplier_state else "Intra-state",
            "rate": f"{rate:.2f}",
            **a.as_dict(),
        }
        for (pos, rate), a in sorted(b2cs.items())
    ]
    nil_rows: list[dict[str, object]] = [
        {
            "description": f"{k[0]} supplies to {k[1]} persons",
            **{t: f"{v:.2f}" for t, v in vals.items()},
        }
        for k, vals in sorted(nil.items())
    ]

    # HSN summary, split by buyer kind.
    hsn: dict[tuple[str, str, str, Decimal], HsnEntry] = defaultdict(HsnEntry)
    for ln in live:
        if ln.supply_type == "non_gst":
            continue
        if not ln.hsn:
            warnings.append(
                f"row {ln.row_id} ({ln.doc_no}): no HSN/SAC; left out of the HSN summary."
            )
            continue
        kind = "b2b" if ln.registered else "b2c"
        key = (kind, ln.hsn, ln.uqc or "OTH", rate_of(ln))
        hsn[key].quantity += ln.sign * ln.quantity
        hsn[key].amounts.add(ln, ln.sign)

    def hsn_rows(kind: str) -> list[dict[str, object]]:
        return [
            {
                "hsn": h,
                "uqc": u,
                "rate": f"{r:.2f}",
                "quantity": f"{e.quantity:.2f}",
                **e.amounts.as_dict(),
            }
            for (k, h, u, r), e in sorted(hsn.items())
            if k == kind
        ]

    # Document summary (Table 13): every number, cancelled ones included.
    series: dict[tuple[str, str], list[SalesLine]] = defaultdict(list)
    seen: set[tuple[str, str]] = set()
    for ln in lines:
        if (ln.doc_type, ln.doc_no) in seen:
            continue
        seen.add((ln.doc_type, ln.doc_no))
        series[(ln.doc_type, _series(ln.doc_no))].append(ln)
    doc_rows: list[dict[str, object]] = []
    for (dtype, _prefix), items in sorted(series.items()):
        items.sort(key=lambda x: _number(x.doc_no))
        cancelled = sum(1 for x in items if x.cancelled)
        doc_rows.append(
            {
                "doc_type": dtype,
                "from": items[0].doc_no,
                "to": items[-1].doc_no,
                "total": len(items),
                "cancelled": cancelled,
                "net_issued": len(items) - cancelled,
            }
        )
        nums = [_number(x.doc_no) for x in items]
        gaps = (nums[-1] - nums[0] + 1) - len(set(nums))
        if gaps > 0:
            warnings.append(
                f"{dtype} series {items[0].doc_no}..{items[-1].doc_no}: "
                f"{gaps} number(s) missing; list cancelled ones as cancelled."
            )

    t31, t32 = _table_3(docs, supplier_state)
    return Draft(
        supplier_state=supplier_state,
        b2cl_limit=limit,
        b2b=b2b,
        b2cl=b2cl,
        b2cs=b2cs_rows,
        exports=exports,
        cdnr=cdnr,
        cdnur=cdnur,
        nil_exempt=nil_rows,
        hsn_b2b=hsn_rows("b2b"),
        hsn_b2c=hsn_rows("b2c"),
        documents=doc_rows,
        table_3_1=t31,
        table_3_2=t32,
        warnings=warnings,
        assumptions=[
            {
                "rule": "b2cl_limit",
                "value": f"{limit:.2f}",
                "verified": False,
                "note": "Inter-state invoices to unregistered buyers above this value go to "
                "B2CL. Rs 2,50,000 before 1 Aug 2024 and Rs 1,00,000 from then, as we "
                "read the rule 59 amendment; pass b2cl_limit to override.",
            },
            {
                "rule": "hsn_split",
                "verified": False,
                "note": "HSN summary is split by registered (B2B) and unregistered (B2C) "
                "buyers, as the portal asks for recent periods.",
            },
            {
                "rule": "reverse_charge_outward",
                "verified": False,
                "note": "Outward supplies on which the buyer pays tax are left out of "
                "GSTR-3B 3.1(a) and shown in counts only; confirm where your firm "
                "reports them.",
            },
        ],
        counts={
            "rows": len(lines),
            "cancelled_rows": len(lines) - len(live),
            "documents": len(docs),
            "b2b": len(b2b),
            "b2cl": len(b2cl),
            "exports": len(exports),
            "cdnr": len(cdnr),
            "cdnur": len(cdnur),
            "reverse_charge_documents": sum(1 for d in docs if d.reverse_charge),
        },
    )


def _table_3(
    docs: list[Document], supplier_state: str
) -> tuple[dict[str, dict[str, str]], list[dict[str, str]]]:
    """GSTR-3B 3.1 (outward rows) and 3.2 (inter-state supplies to unregistered persons)."""
    a, b, c, e = Amounts(), Amounts(), Amounts(), Amounts()
    unreg: dict[str, Amounts] = defaultdict(Amounts)
    for doc in docs:
        sign = -1 if doc.doc_type == "credit_note" else 1
        for ln in doc.lines:
            if ln.supply_type in ZERO_RATED:
                b.add(ln, sign)
            elif ln.supply_type in {"nil", "exempt"}:
                c.add(ln, sign)
            elif ln.supply_type == "non_gst":
                e.add(ln, sign)
            elif not ln.reverse_charge:
                a.add(ln, sign)
                if not ln.registered and ln.place_of_supply not in (supplier_state, FOREIGN_POS):
                    unreg[ln.place_of_supply].add(ln, sign)
    t31 = {
        "a_outward_taxable": a.as_dict(),
        "b_zero_rated": b.as_dict(),
        "c_nil_exempt": c.as_dict(),
        "d_inward_reverse_charge": {
            **Amounts().as_dict(),
            "note": "From the purchase side; not in a sales register.",
        },
        "e_non_gst": e.as_dict(),
    }
    t32 = [
        {
            "place_of_supply": pos,
            "taxable_value": f"{amt.taxable_value:.2f}",
            "igst": f"{amt.igst:.2f}",
        }
        for pos, amt in sorted(unreg.items())
    ]
    return t31, t32
