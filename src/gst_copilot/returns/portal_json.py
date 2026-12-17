"""Turn an outward draft into GSTR-1 JSON in the GST portal's format (ADR 0039).

The layout follows the GSTN GSTR-1 schema used by the portal's JSON upload and by GSP
APIs: ``b2b``, ``b2cl``, ``b2cs``, ``exp``, ``cdnr``, ``cdnur``, ``nil``, ``hsn`` and
``doc_issue``. Every amount comes from the draft; nothing is invented. The schema changes
from time to time (the HSN split of 2025 is the latest we know of), so the result lists
what it assumed and the firm should open it in the portal's offline tool, or upload it
and read the portal's error report, before filing.
"""

import re
from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Any

from gst_copilot.returns.outward import Draft

GSTIN_RE = re.compile(r"^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
PERIOD_RE = re.compile(r"^(\d{4})-(\d{2})$")

INV_TYP = {
    "Regular": "R",
    "SEZ supplies with payment": "SEWP",
    "SEZ supplies without payment": "SEWOP",
    "Deemed exports": "DE",
}
NOTE_TYPE = {"credit_note": "C", "debit_note": "D"}
DOC_NUM = {"invoice": 1, "debit_note": 4, "credit_note": 5}
DOC_NAME = {1: "Invoices for outward supply", 4: "Debit Note", 5: "Credit Note"}
NIL_TYPE = {
    ("Inter-state", "registered"): "INTRB2B",
    ("Inter-state", "unregistered"): "INTRB2C",
    ("Intra-state", "registered"): "INTRAB2B",
    ("Intra-state", "unregistered"): "INTRAB2C",
}
ASSUMPTIONS = [
    "Layout of the GSTN GSTR-1 schema as we know it (HSN summary split into hsn_b2b and "
    "hsn_b2c); not checked against the current offline tool version.",
    "Shipping bill details of exports are left out: add them on the portal if you have them.",
    "Item numbers (num) run 1, 2, 3 within each document.",
]


def amt(value: object) -> float:
    """A rupee amount as the portal wants it: a number with at most 2 decimals."""
    return float(Decimal(str(value)).quantize(Decimal("0.01")))


def portal_date(iso: object) -> str:
    return date.fromisoformat(str(iso)).strftime("%d-%m-%Y")


def return_period(period: str) -> str:
    """'2026-11' -> '112026', the portal's fp."""
    m = PERIOD_RE.match(period)
    if not m or not 1 <= int(m.group(2)) <= 12:
        raise ValueError("Period must be YYYY-MM.")
    return f"{m.group(2)}{m.group(1)}"


def _items(rates: Any, *, intra_tax: bool = True) -> list[dict[str, Any]]:
    out = []
    for n, r in enumerate(rates, start=1):
        det: dict[str, Any] = {"txval": amt(r["taxable_value"]), "rt": amt(r["rate"])}
        det["iamt"] = amt(r["igst"])
        if intra_tax:
            det["camt"] = amt(r["cgst"])
            det["samt"] = amt(r["sgst"])
        det["csamt"] = amt(r["cess"])
        out.append({"num": n, "itm_det": det})
    return out


def build_gstr1(draft: Draft, gstin: str, period: str) -> tuple[dict[str, Any], list[str]]:
    """The GSTR-1 JSON for one GSTIN and month, and warnings to show before upload."""
    gstin = gstin.strip().upper()
    if not GSTIN_RE.match(gstin):
        raise ValueError(f"{gstin}: not a valid GSTIN.")
    fp = return_period(period)
    warnings: list[str] = []
    if gstin[:2] != draft.supplier_state:
        warnings.append(
            f"GSTIN {gstin} is registered in state {gstin[:2]} but the draft used "
            f"state {draft.supplier_state}."
        )
    data: dict[str, Any] = {"gstin": gstin, "fp": fp}

    b2b: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in draft.b2b:
        b2b[str(row["recipient_gstin"])].append(
            {
                "inum": row["doc_no"],
                "idt": portal_date(row["doc_date"]),
                "val": amt(row["value"]),
                "pos": row["place_of_supply"],
                "rchrg": "Y" if row.get("reverse_charge") else "N",
                "inv_typ": INV_TYP.get(str(row.get("invoice_type")), "R"),
                "itms": _items(row["rates"]),
            }
        )
    if b2b:
        data["b2b"] = [{"ctin": k, "inv": v} for k, v in sorted(b2b.items())]

    b2cl: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in draft.b2cl:
        b2cl[str(row["place_of_supply"])].append(
            {
                "inum": row["doc_no"],
                "idt": portal_date(row["doc_date"]),
                "val": amt(row["value"]),
                "itms": _items(row["rates"], intra_tax=False),
            }
        )
    if b2cl:
        data["b2cl"] = [{"pos": k, "inv": v} for k, v in sorted(b2cl.items())]

    b2cs = []
    for row in draft.b2cs:
        inter = row["supply"] == "Inter-state"
        entry: dict[str, Any] = {
            "sply_ty": "INTER" if inter else "INTRA",
            "pos": row["place_of_supply"],
            "typ": "OE",
            "rt": amt(row["rate"]),
            "txval": amt(row["taxable_value"]),
        }
        if inter:
            entry["iamt"] = amt(row["igst"])
        else:
            entry["camt"] = amt(row["cgst"])
            entry["samt"] = amt(row["sgst"])
        entry["csamt"] = amt(row["cess"])
        if entry["txval"] < 0:
            warnings.append(
                f"B2CS {row['place_of_supply']} at {row['rate']}%: credit notes exceed sales "
                "(negative value); the portal will reject this row."
            )
        b2cs.append(entry)
    if b2cs:
        data["b2cs"] = b2cs

    exp: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in draft.exports:
        exp[str(row["export_type"])].append(
            {
                "inum": row["doc_no"],
                "idt": portal_date(row["doc_date"]),
                "val": amt(row["value"]),
                "itms": [
                    {
                        "txval": amt(r["taxable_value"]),
                        "rt": amt(r["rate"]),
                        "iamt": amt(r["igst"]),
                        "csamt": amt(r["cess"]),
                    }
                    for r in row["rates"]  # type: ignore[attr-defined]
                ],
            }
        )
    if exp:
        data["exp"] = [{"exp_typ": k, "inv": v} for k, v in sorted(exp.items())]

    cdnr: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in draft.cdnr:
        cdnr[str(row["recipient_gstin"])].append(
            {
                "ntty": NOTE_TYPE[str(row["note_type"])],
                "nt_num": row["doc_no"],
                "nt_dt": portal_date(row["doc_date"]),
                "val": amt(row["value"]),
                "pos": row["place_of_supply"],
                "rchrg": "Y" if row.get("reverse_charge") else "N",
                "inv_typ": "R",
                "itms": _items(row["rates"]),
            }
        )
    if cdnr:
        data["cdnr"] = [{"ctin": k, "nt": v} for k, v in sorted(cdnr.items())]

    cdnur = []
    for row in draft.cdnur:
        note: dict[str, Any] = {
            "typ": row["ur_type"],
            "ntty": NOTE_TYPE[str(row["note_type"])],
            "nt_num": row["doc_no"],
            "nt_dt": portal_date(row["doc_date"]),
            "val": amt(row["value"]),
        }
        if row["ur_type"] == "B2CL":
            note["pos"] = row["place_of_supply"]
        note["itms"] = _items(row["rates"], intra_tax=False)
        cdnur.append(note)
    if cdnur:
        data["cdnur"] = cdnur

    nil = []
    for row in draft.nil_exempt:
        desc = str(row["description"])
        where = "Inter-state" if desc.startswith("Inter") else "Intra-state"
        who = "unregistered" if "unregistered" in desc else "registered"
        nil.append(
            {
                "sply_ty": NIL_TYPE[(where, who)],
                "nil_amt": amt(row["nil"]),
                "expt_amt": amt(row["exempt"]),
                "ngsup_amt": amt(row["non_gst"]),
            }
        )
    if nil:
        data["nil"] = {"inv": nil}

    def hsn_rows(rows: list[dict[str, object]]) -> list[dict[str, Any]]:
        return [
            {
                "num": n,
                "hsn_sc": r["hsn"],
                "uqc": r["uqc"],
                "qty": amt(r["quantity"]),
                "rt": amt(r["rate"]),
                "txval": amt(r["taxable_value"]),
                "iamt": amt(r["igst"]),
                "camt": amt(r["cgst"]),
                "samt": amt(r["sgst"]),
                "csamt": amt(r["cess"]),
            }
            for n, r in enumerate(rows, start=1)
        ]

    hsn: dict[str, Any] = {}
    if draft.hsn_b2b:
        hsn["hsn_b2b"] = hsn_rows(draft.hsn_b2b)
    if draft.hsn_b2c:
        hsn["hsn_b2c"] = hsn_rows(draft.hsn_b2c)
    if hsn:
        data["hsn"] = hsn

    docs: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for row in draft.documents:
        kind = DOC_NUM[str(row["doc_type"])]
        docs[kind].append(
            {
                "num": len(docs[kind]) + 1,
                "from": row["from"],
                "to": row["to"],
                "totnum": row["total"],
                "cancel": row["cancelled"],
                "net_issue": row["net_issued"],
            }
        )
    if docs:
        data["doc_issue"] = {
            "doc_det": [
                {"doc_num": k, "doc_typ": DOC_NAME[k], "docs": v} for k, v in sorted(docs.items())
            ]
        }
    return data, warnings


def gstr1_totals(data: dict[str, Any]) -> dict[str, Any]:
    """Counts and tax totals of a GSTR-1 JSON, for the review screen."""
    tx = iamt = camt = samt = csamt = Decimal("0")

    def add(det: dict[str, Any], sign: int = 1) -> None:
        nonlocal tx, iamt, camt, samt, csamt
        tx += sign * Decimal(str(det.get("txval", 0)))
        iamt += sign * Decimal(str(det.get("iamt", 0)))
        camt += sign * Decimal(str(det.get("camt", 0)))
        samt += sign * Decimal(str(det.get("samt", 0)))
        csamt += sign * Decimal(str(det.get("csamt", 0)))

    counts = {}
    for party in data.get("b2b", []):
        for inv in party["inv"]:
            for it in inv["itms"]:
                add(it["itm_det"])
    counts["b2b_invoices"] = sum(len(p["inv"]) for p in data.get("b2b", []))
    for g in data.get("b2cl", []):
        for inv in g["inv"]:
            for it in inv["itms"]:
                add(it["itm_det"])
    counts["b2cl_invoices"] = sum(len(g["inv"]) for g in data.get("b2cl", []))
    for row in data.get("b2cs", []):
        add(row)
    counts["b2cs_rows"] = len(data.get("b2cs", []))
    for g in data.get("exp", []):
        for inv in g["inv"]:
            for it in inv["itms"]:
                add(it)
    counts["export_invoices"] = sum(len(g["inv"]) for g in data.get("exp", []))
    for party in data.get("cdnr", []):
        for nt in party["nt"]:
            for it in nt["itms"]:
                add(it["itm_det"], -1 if nt["ntty"] == "C" else 1)
    counts["cdnr_notes"] = sum(len(p["nt"]) for p in data.get("cdnr", []))
    for nt in data.get("cdnur", []):
        for it in nt["itms"]:
            add(it["itm_det"], -1 if nt["ntty"] == "C" else 1)
    counts["cdnur_notes"] = len(data.get("cdnur", []))
    tax = iamt + camt + samt + csamt
    return {
        "counts": counts,
        "taxable_value": f"{tx:.2f}",
        "igst": f"{iamt:.2f}",
        "cgst": f"{camt:.2f}",
        "sgst": f"{samt:.2f}",
        "cess": f"{csamt:.2f}",
        "total_tax": f"{tax:.2f}",
    }
