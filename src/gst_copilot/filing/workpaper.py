# ruff: noqa: E501  (an HTML template: long lines read better unbroken)
"""The working paper for a return (ADR 0042): a printable record an auditor can file.

It holds the figures, the checks and assumptions, the review notes, who prepared,
reviewed and filed the return and when, the audit trail, and a SHA-256 of the return
JSON so the paper can be tied to the file uploaded to the portal.
"""

import hashlib
import json
from datetime import datetime
from html import escape
from typing import Any

FORM_TITLES = {
    "GSTR1": "GSTR-1: details of outward supplies",
    "GSTR3B": "GSTR-3B: summary return and payment of tax",
    "VAT201": "VAT 201: UAE VAT return",
    "TDS140": "Form 140: quarterly TDS statement, payments to residents other than salary",
    "TDS144": "Form 144: quarterly TDS statement, payments to non-residents",
    "TCS143": "Form 143: quarterly TCS statement, tax collected at source",
}
HEADS = ("igst", "cgst", "sgst", "cess")


def payload_hash(payload: dict[str, Any]) -> str:
    """SHA-256 of the JSON exactly as /filings/{id}/json serves it."""
    return hashlib.sha256(json.dumps(payload, separators=(",", ":")).encode()).hexdigest()


def _e(v: object) -> str:
    return escape("" if v is None else str(v))


def _num(v: object) -> str:
    if isinstance(v, int) and not isinstance(v, bool):
        return f"{v:,}"
    try:
        return f"{float(str(v)):,.2f}"
    except ValueError:
        return _e(v)


def _table(head: list[str], rows: list[list[object]], numeric_from: int = 1) -> str:
    th = "".join(
        f'<th class="{"n" if i >= numeric_from else ""}">{_e(h)}</th>' for i, h in enumerate(head)
    )
    body = "".join(
        "<tr>"
        + "".join(
            f'<td class="n">{_num(c)}</td>' if i >= numeric_from else f"<td>{_e(c)}</td>"
            for i, c in enumerate(r)
        )
        + "</tr>"
        for r in rows
    )
    return f"<table><thead><tr>{th}</tr></thead><tbody>{body}</tbody></table>"


def _heads_row(label: str, t: dict[str, Any] | None) -> list[object]:
    t = t or {}
    vals = [float(t.get(h) or 0) for h in HEADS]
    return [label, *vals, sum(vals)]


def _figures(form: str, s: dict[str, Any]) -> str:
    if form == "GSTR1":
        c = s.get("counts", {})
        return _table(
            ["", "Amount (Rs)"],
            [["Taxable value", s.get("taxable_value")], ["IGST", s.get("igst")],
             ["CGST", s.get("cgst")], ["SGST", s.get("sgst")], ["Cess", s.get("cess")],
             ["Total tax", s.get("total_tax")]],
        ) + _table(["Documents", "Count"], [[k.replace("_", " "), v] for k, v in c.items()])  # fmt: skip
    if form == "GSTR3B":
        head = ["Rs", "IGST", "CGST", "SGST", "Cess", "Total"]
        itc = s.get("itc", {})
        used = s.get("setoff", {}).get("used", {})
        return (
            "<h3>Liability: Table 3.1</h3>"
            + _table(head, [_heads_row("Outward supplies, 3.1(a) and (b)", s.get("outward_liability")),
                            _heads_row("Reverse charge, 3.1(d)", s.get("reverse_charge_liability"))])
            + f"<h3>Input tax credit: Table 4 ({_e(s.get('itc_source'))})</h3>"
            + _table(head, [_heads_row(k, itc.get(k)) for k in
                            ("4(A)(3)", "4(A)(5)", "4(B)(1)", "4(B)(2)", "4(C)", "4(D)(1)", "4(D)(2)")]
                     + [_heads_row("Opening credit", s.get("opening_credit"))])
            + "<h3>Set-off: Table 6.1</h3>"
            + _table(head, [_heads_row(f"{h.upper()} credit", used.get(h)) for h in HEADS]
                     + [_heads_row("Paid in cash", s.get("cash_tax")),
                        _heads_row(f"Interest ({s.get('days_late', 0)} day(s) late)", s.get("interest")),
                        _heads_row("Late fee", s.get("late_fee")),
                        _heads_row("Cash to pay", s.get("payable"))])
        )  # fmt: skip
    if form == "VAT201":
        boxes = s.get("boxes", {})
        order = ["1a", "1b", "1c", "1d", "1e", "1f", "1g", "2", "3", "4", "5", "6", "7", "8",
                 "9", "10", "11"]  # fmt: skip
        return _table(
            ["Box", "Amount (AED)", "VAT (AED)"],
            [[k, boxes.get(k, {}).get("amount"), boxes.get(k, {}).get("vat")] for k in order],
        ) + _table(
            ["Net VAT", "AED"],
            [["12 Total due tax", boxes.get("12", {}).get("vat")],
             ["13 Recoverable tax", boxes.get("13", {}).get("vat")],
             ["14 Payable (negative: excess credit)", s.get("box14_payable")],
             ["Late return penalty (estimate)", s.get("late_return_penalty")],
             ["Late payment penalty (estimate)", s.get("late_payment_penalty")],
             ["Total to pay", s.get("total_payable")]],
        )  # fmt: skip
    if form in ("TDS140", "TDS144", "TCS143"):
        tax = s.get("tax", "TDS")
        party = s.get("party", "deductee")
        nat = s.get("by_nature", {})
        exc = s.get("exceptions", [])
        return (
            f"<p>Financial year {_e(s.get('financial_year'))}, {_e(s.get('quarter'))}: "
            f"{_e(s.get('rows'))} rows for {_e(s.get('deductees'))} {party}s; "
            f"{_e(s.get('below_threshold', 0))} below the threshold.</p>"
            + _table(["Nature (old section)", "Rate %", "Rows", "Amount", f"{tax} actual", f"{tax} expected"],
                     [[f"{v['label']} ({v['old_section']})", v.get("rate", ""), v["rows"], v["amount"],
                       v["tds"], v["expected"]] for v in nat.values()], numeric_from=1)
            + "<h3>Exceptions</h3>"
            + (_table(["Line", party.capitalize(), "Issue", "Amount", "Interest"],
                      [[e["line"], e["deductee"], e["issue"], e["amount"], e["interest"]] for e in exc],
                      numeric_from=3) if exc else "<p>None.</p>")
            + (f"<p>The firm's own rates or thresholds were used for: "
               f"{_e(', '.join(s['rates_overridden']))}.</p>" if s.get("rates_overridden") else "")
            + _table(["Liability", "Rs"],
                     [[f"{tax} short", s.get("short_deduction")],
                      [f"Interest on {tax} short ({_e(s.get('short_rate', '1'))}% a month)",
                       s.get("interest_short_deduction")],
                      [f"{tax} not deposited", s.get("not_deposited")],
                      [f"Interest on late deposit ({_e(s.get('late_rate', '1.5'))}% a month)",
                       s.get("interest_late_deposit")],
                      ["Late statement fee", s.get("late_fee")],
                      ["Total to pay", s.get("total_payable")]])
        )  # fmt: skip
    return f"<pre>{_e(json.dumps(s, indent=2))}</pre>"


def render(
    *,
    firm: str,
    filing: dict[str, Any],
    notes: list[dict[str, Any]],
    trail: list[dict[str, Any]],
    generated_by: str,
    generated_at: datetime,
) -> str:
    f = filing
    form = f["form"]
    sign = [
        ["Prepared", f.get("prepared_by") or "-", f.get("prepared_at") or "-"],
        ["Reviewed and approved", f.get("approved_by") or "-", f.get("approved_at") or "-"],
        ["Filed", f.get("filed_by") or "-",
         f"{f.get('filed_on')}, {f.get('reference_label')} {f.get('arn')}" if f.get("arn") else "-"],
    ]  # fmt: skip
    open_n = sum(1 for n in notes if n["status"] == "open")
    notes_html = (
        _table(
            ["#", "Review point", "Raised by", "Response", "Status"],
            [
                [
                    i + 1,
                    n["text"],
                    f"{n['author']} {n['created_at']}",
                    n.get("response") or "",
                    f"{n['status']} {n.get('cleared_by') or ''} {n.get('cleared_at') or ''}".strip(),
                ]
                for i, n in enumerate(notes)
            ],
            numeric_from=99,
        )  # fmt: skip
        if notes
        else "<p>No review points were raised.</p>"
    )
    warn = "".join(f"<li>{_e(w)}</li>" for w in f.get("warnings", [])) or "<li>None.</li>"
    assum = "".join(f"<li>{_e(a)}</li>" for a in f.get("assumptions", []))
    trail_html = _table(
        ["When", "Who", "What"],
        [[t["created_at"], t["user"], t["summary"]] for t in trail],
        numeric_from=99,
    )
    draft = (
        ""
        if f["status"] in ("approved", "uploaded", "filed")
        else ('<div class="draft">DRAFT: not yet approved</div>')
    )
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>Working paper: {_e(form)} {_e(f["period"])} {_e(f["client_name"])}</title>
<style>
  body {{ font: 13px/1.45 -apple-system, "Segoe UI", Roboto, Arial, sans-serif; color: #1c2419; margin: 32px auto; max-width: 980px; padding: 0 24px; }}
  h1 {{ font-size: 20px; margin: 0 0 2px; }} h2 {{ font-size: 15px; margin: 26px 0 8px; border-bottom: 1px solid #d9cdb8; padding-bottom: 4px; }}
  h3 {{ font-size: 13px; margin: 14px 0 6px; }}
  .meta {{ display: grid; grid-template-columns: 170px 1fr 170px 1fr; gap: 4px 12px; margin-top: 12px; }}
  .meta dt {{ color: #6b6355; }} .meta dd {{ margin: 0; font-weight: 600; }}
  table {{ border-collapse: collapse; width: 100%; margin: 6px 0 10px; }}
  th, td {{ border: 1px solid #e2d8c6; padding: 4px 8px; text-align: left; vertical-align: top; }}
  th {{ background: #f5ecdf; font-size: 12px; }} .n {{ text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }}
  .draft {{ border: 2px solid #b45309; color: #b45309; font-weight: 700; padding: 6px 10px; display: inline-block; margin: 10px 0; }}
  .hash {{ font-family: ui-monospace, Menlo, monospace; font-size: 11px; word-break: break-all; }}
  .foot {{ color: #6b6355; font-size: 11px; margin-top: 24px; }}
  .sig td:first-child {{ width: 190px; font-weight: 600; }}
  @media print {{ body {{ margin: 0; max-width: none; }} a {{ color: inherit; }} }}
</style></head><body>
<p class="foot">{_e(firm)} - working paper</p>
<h1>{_e(FORM_TITLES.get(form, form))}</h1>
{draft}
<dl class="meta">
  <dt>Client</dt><dd>{_e(f["client_name"])}</dd><dt>{_e(f["tax_id_label"])}</dt><dd>{_e(f["gstin"])}</dd>
  <dt>Tax period</dt><dd>{_e(f["period"])}</dd><dt>Status</dt><dd>{_e(f["status"])}{" (practice run)" if f.get("practice") else ""}</dd>
  <dt>Open review points</dt><dd>{open_n}</dd><dt>Filing method</dt><dd>{_e(f.get("method") or "-")}</dd>
</dl>
<h2>1. Figures</h2>
{_figures(form, f.get("summary", {}))}
<h2>2. Checks and warnings</h2><ul>{warn}</ul>
<h2>3. Review points</h2>
{notes_html}
<h2>4. Sign-off</h2>
{_table(["Step", "By", "When"], sign, numeric_from=99).replace("<table>", '<table class="sig">', 1)}
<h2>5. Return file</h2>
<p>SHA-256 of the return JSON (as downloaded from GST Copilot):</p>
<p class="hash">{_e(f["payload_sha256"])}</p>
<h2>6. Audit trail</h2>
{trail_html}
<h2>7. Assumptions</h2><ul>{assum}</ul>
<p class="foot">Generated by {_e(generated_by)} on {generated_at:%d %b %Y %H:%M} UTC from GST Copilot.
{_e(f.get("disclaimer", ""))}</p>
</body></html>"""
