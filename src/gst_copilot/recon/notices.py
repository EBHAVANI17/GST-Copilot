"""Automated Vendor Discrepancy Notice Generator.

Statutory Basis:
- Section 16(2)(aa) of the CGST Act, 2017: A registered person is entitled to the credit
  of any input tax in respect of any supply of goods or services to him only if the details
  of the invoice or debit note in respect of the said supply has been furnished by the supplier
  in the statement of outward supplies (Form GSTR-1) and communicated to the recipient in
  Form GSTR-2B.
- Section 16(4) of the CGST Act, 2017: Strict cutoff date of 30th November following the end of
  the financial year, or furnishing of the annual return, whichever is earlier.
- Section 155 of the CGST Act, 2017: The burden of proving ITC eligibility lies on the recipient.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal

from gst_copilot.recon.matcher import Result
from gst_copilot.recon.models import ZERO, Invoice

CENT = Decimal("0.01")


def section_16_4_cutoff_for_date(d: date) -> date:
    """Return the statutory Section 16(4) cutoff date (30th November) for an invoice date."""
    cutoff_year = d.year + 1 if d.month >= 4 else d.year
    return date(cutoff_year, 11, 30)


UrgencyLevel = Literal[
    "EXPIRED_SECTION_16_4_FORFEITED",
    "EMERGENCY_FINAL_NOTICE",
    "CRITICAL_URGENT",
    "HIGH_PRIORITY",
    "STANDARD_INTIMATION",
]


@dataclass(frozen=True)
class NoticeDiscrepancyItem:
    """One mismatched or missing invoice included in a vendor notice."""

    invoice_no: str
    invoice_date: date
    taxable_value: Decimal
    books_tax: Decimal
    gstr2b_tax: Decimal
    tax_at_risk: Decimal
    discrepancy_type: str
    variance_details: dict[str, str]
    section_16_4_cutoff: date
    days_to_cutoff: int


@dataclass(frozen=True)
class VendorDiscrepancyNotice:
    """Formal statutory demand notice generated for a non-compliant or mismatched supplier."""

    notice_reference: str
    notice_date: date
    recipient_name: str
    recipient_gstin: str
    supplier_name: str
    supplier_gstin: str
    financial_year: str
    total_invoices_affected: int
    total_taxable_value: Decimal
    total_tax_at_risk: Decimal
    nearest_cutoff_date: date
    minimum_days_remaining: int
    urgency_level: UrgencyLevel
    items: list[NoticeDiscrepancyItem]
    notice_text: str
    notice_html: str


def _determine_urgency(days: int) -> UrgencyLevel:
    if days < 0:
        return "EXPIRED_SECTION_16_4_FORFEITED"
    if days <= 15:
        return "EMERGENCY_FINAL_NOTICE"
    if days <= 45:
        return "CRITICAL_URGENT"
    if days <= 90:
        return "HIGH_PRIORITY"
    return "STANDARD_INTIMATION"


def generate_vendor_notices(
    results: list[Result],
    books: list[Invoice] | None = None,
    gstr2b: list[Invoice] | None = None,
    recipient_gstin: str = "29TESTG1234F1Z5",
    recipient_name: str = "Corporate Enterprise Limited",
    reference_date: date | None = None,
) -> list[VendorDiscrepancyNotice]:
    """Inspect reconciliation results and generate formal legal demand notices for suppliers.

    Captures:
    - 'missing_in_2b': Invoices in books not furnished in GSTR-1 by supplier.
    - 'amount_diff': Invoices where supplier reported less tax in GSTR-1 than actual invoice.
    - 'tax_type': Place of supply errors or tax head discrepancies.
    - 'itc_unavailable': Supply declared ineligible by supplier.
    """
    ref_date = reference_date or date.today()
    books_map: dict[str, Invoice] = {b.row_id: b for b in (books or [])}
    twob_map: dict[str, Invoice] = {g.row_id: g for g in (gstr2b or [])}

    # Filter actionable discrepancy results
    actionable_labels = {"missing_in_2b", "amount_diff", "tax_type", "itc_unavailable"}
    discrepant_results = [r for r in results if r.label in actionable_labels]

    # Group by supplier GSTIN
    supplier_groups: dict[str, list[Result]] = {}
    for r in discrepant_results:
        b_inv = books_map.get(r.books_id) if r.books_id else None
        g_inv = twob_map.get(r.gstr2b_id) if r.gstr2b_id else None
        gstin = (b_inv.supplier_gstin if b_inv else "") or (g_inv.supplier_gstin if g_inv else "")
        if gstin:
            supplier_groups.setdefault(gstin, []).append(r)

    notices: list[VendorDiscrepancyNotice] = []

    for s_gstin, res_list in supplier_groups.items():
        items: list[NoticeDiscrepancyItem] = []
        tot_taxable = ZERO
        tot_tax_at_risk = ZERO
        min_days = 99999
        nearest_cutoff = date(2099, 12, 31)

        supplier_name = ""
        for r in res_list:
            b_inv = books_map.get(r.books_id) if r.books_id else None
            g_inv = twob_map.get(r.gstr2b_id) if r.gstr2b_id else None

            inv_no = (b_inv.invoice_no if b_inv else "") or (
                g_inv.invoice_no if g_inv else "UNKNOWN"
            )
            inv_date = b_inv.invoice_date if b_inv else (g_inv.invoice_date if g_inv else ref_date)
            taxable = b_inv.taxable_value if b_inv else (g_inv.taxable_value if g_inv else ZERO)
            b_tax = b_inv.total_tax if b_inv else ZERO
            g_tax = g_inv.total_tax if g_inv else ZERO

            if not supplier_name:
                supplier_name = (
                    b_inv.supplier_name if b_inv else (g_inv.supplier_name if g_inv else "")
                )

            # Calculate tax at risk
            if r.label == "missing_in_2b":
                tax_risk = b_tax
            elif r.label == "amount_diff":
                tax_risk = max(ZERO, b_tax - g_tax)
            elif r.label in ("tax_type", "itc_unavailable"):
                tax_risk = b_tax
            else:
                tax_risk = b_tax

            cutoff = section_16_4_cutoff_for_date(inv_date)
            days = (cutoff - ref_date).days
            if days < min_days:
                min_days = days
                nearest_cutoff = cutoff

            tot_taxable += taxable
            tot_tax_at_risk += tax_risk

            items.append(
                NoticeDiscrepancyItem(
                    invoice_no=inv_no,
                    invoice_date=inv_date,
                    taxable_value=taxable,
                    books_tax=b_tax,
                    gstr2b_tax=g_tax,
                    tax_at_risk=tax_risk,
                    discrepancy_type=r.label,
                    variance_details=dict(r.diffs),
                    section_16_4_cutoff=cutoff,
                    days_to_cutoff=days,
                )
            )

        if not supplier_name:
            supplier_name = "M/s Valued Supplier"

        urgency = _determine_urgency(min_days)
        ref_no = f"NOTC/GST/{s_gstin}/{ref_date.strftime('%Y%m%d')}"

        inv_cutoff_yr = nearest_cutoff.year
        fy_str = f"{inv_cutoff_yr - 1}-{str(inv_cutoff_yr)[-2:]}"

        text_notice = _render_text_notice(
            ref_no=ref_no,
            notice_date=ref_date,
            rec_name=recipient_name,
            rec_gstin=recipient_gstin,
            sup_name=supplier_name,
            sup_gstin=s_gstin,
            fy=fy_str,
            items=items,
            tot_taxable=tot_taxable,
            tot_tax_risk=tot_tax_at_risk,
            cutoff=nearest_cutoff,
            days_rem=min_days,
            urgency=urgency,
        )

        html_notice = _render_html_notice(
            ref_no=ref_no,
            notice_date=ref_date,
            rec_name=recipient_name,
            rec_gstin=recipient_gstin,
            sup_name=supplier_name,
            sup_gstin=s_gstin,
            fy=fy_str,
            items=items,
            tot_taxable=tot_taxable,
            tot_tax_risk=tot_tax_at_risk,
            cutoff=nearest_cutoff,
            days_rem=min_days,
            urgency=urgency,
        )

        notices.append(
            VendorDiscrepancyNotice(
                notice_reference=ref_no,
                notice_date=ref_date,
                recipient_name=recipient_name,
                recipient_gstin=recipient_gstin,
                supplier_name=supplier_name,
                supplier_gstin=s_gstin,
                financial_year=fy_str,
                total_invoices_affected=len(items),
                total_taxable_value=tot_taxable,
                total_tax_at_risk=tot_tax_at_risk,
                nearest_cutoff_date=nearest_cutoff,
                minimum_days_remaining=min_days,
                urgency_level=urgency,
                items=items,
                notice_text=text_notice,
                notice_html=html_notice,
            )
        )

    urgency_ranks = {
        "EXPIRED_SECTION_16_4_FORFEITED": 0,
        "EMERGENCY_FINAL_NOTICE": 1,
        "CRITICAL_URGENT": 2,
        "HIGH_PRIORITY": 3,
        "STANDARD_INTIMATION": 4,
    }
    notices.sort(key=lambda n: (urgency_ranks.get(n.urgency_level, 99), -n.total_tax_at_risk))
    return notices


def _render_text_notice(
    ref_no: str,
    notice_date: date,
    rec_name: str,
    rec_gstin: str,
    sup_name: str,
    sup_gstin: str,
    fy: str,
    items: list[NoticeDiscrepancyItem],
    tot_taxable: Decimal,
    tot_tax_risk: Decimal,
    cutoff: date,
    days_rem: int,
    urgency: UrgencyLevel,
) -> str:
    sched_header = (
        f"{'Invoice No':<18} {'Date':<12} {'Taxable (INR)':<15} "
        f"{'Tax Risk (INR)':<15} {'Discrepancy':<16}"
    )
    cutoff_str = cutoff.strftime("%d-%b-%Y")
    days_str = str(max(0, days_rem))
    lines = [
        "=" * 80,
        "STATUTORY INTIMATION / DEMAND NOTICE UNDER THE CGST / SGST / IGST ACT, 2017",
        "SUBJECT: NON-REFLECTION / UNDER-REPORTING OF TAX INVOICES IN FORM GSTR-2B",
        "=" * 80,
        f"Notice Ref: {ref_no}",
        f"Date:       {notice_date.strftime('%d-%b-%Y')}",
        f"Urgency:    {urgency.replace('_', ' ')}",
        "",
        "TO:",
        f"  {sup_name}",
        f"  GSTIN: {sup_gstin}",
        "",
        "FROM:",
        f"  {rec_name}",
        f"  GSTIN: {rec_gstin}",
        "",
        "Dear Sir / Madam,",
        "",
        f"On cross-reconciling our Books of Accounts for Financial Year {fy} against GSTR-2B,",
        "it has been observed that the tax invoices detailed in the Schedule below have either",
        "NOT been uploaded by you in Form GSTR-1, or have been furnished with discrepancies.",
        "",
        "STATUTORY CONSEQUENCES & LEGAL NOTICE:",
        "1. Section 16(2)(aa) of the CGST Act mandates that ITC can only be availed if the",
        "   supplier furnishes invoice details in GSTR-1 and it is reflected in GSTR-2B.",
        f"2. Section 16(4) of the CGST Act enforces a strict statutory cutoff date of {cutoff_str}",
        f"   ({days_str} days remaining) after which no ITC can be availed.",
        "3. Section 155 of the CGST Act places the burden of proof for ITC eligibility on us.",
        "4. Due to your failure/omission to properly furnish these invoices, Input Tax",
        f"   Credit of INR {tot_tax_risk:,.2f} is blocked and at risk of legal forfeiture.",
        "",
        "SCHEDULE OF DISCREPANT / UNREPORTED INVOICES:",
        "-" * 80,
        sched_header,
        "-" * 80,
    ]

    for itm in items:
        lines.append(
            f"{itm.invoice_no:<18} {itm.invoice_date.strftime('%d-%m-%Y'):<12} "
            f"{itm.taxable_value:>13,.2f}  {itm.tax_at_risk:>13,.2f}  {itm.discrepancy_type:<16}"
        )

    lines.extend(
        [
            "-" * 80,
            f"{'TOTAL:':<31} {tot_taxable:>13,.2f}  {tot_tax_risk:>13,.2f}",
            "-" * 80,
            "",
            "ACTION REQUIRED WITHIN 7 (SEVEN) DAYS:",
            "You are hereby called upon to immediately furnish or amend these invoices in",
            "your next Form GSTR-1 or through Form GSTR-1A, ensuring complete reflection in",
            "our Form GSTR-2B.",
            "",
            "NOTICE OF RECOVERY & PAYMENT WITHHOLDING:",
            "Please note that failing prompt rectification before the Section 16(4) cutoff date,",
            f"we shall withhold an amount equivalent to INR {tot_tax_risk:,.2f} plus statutory",
            "interest at 18% p.a. under Section 50 from pending vendor payments, and initiate",
            "commercial and legal proceedings for indemnification of tax loss.",
            "",
            "Yours faithfully,",
            f"For {rec_name}",
            "Authorized Tax / Accounts Payable Signatory",
            "=" * 80,
        ]
    )
    return "\n".join(lines)


def _render_html_notice(
    ref_no: str,
    notice_date: date,
    rec_name: str,
    rec_gstin: str,
    sup_name: str,
    sup_gstin: str,
    fy: str,
    items: list[NoticeDiscrepancyItem],
    tot_taxable: Decimal,
    tot_tax_risk: Decimal,
    cutoff: date,
    days_rem: int,
    urgency: UrgencyLevel,
) -> str:
    color_map = {
        "EXPIRED_SECTION_16_4_FORFEITED": "#dc2626",
        "EMERGENCY_FINAL_NOTICE": "#dc2626",
        "CRITICAL_URGENT": "#ea580c",
        "HIGH_PRIORITY": "#d97706",
        "STANDARD_INTIMATION": "#2563eb",
    }
    banner_color = color_map.get(urgency, "#2563eb")
    cutoff_str = cutoff.strftime("%d-%b-%Y")
    urgency_label = urgency.replace("_", " ")

    rows_html = "".join(
        f"<tr>"
        f"<td><strong>{itm.invoice_no}</strong></td>"
        f"<td>{itm.invoice_date.strftime('%d-%m-%Y')}</td>"
        f"<td style='text-align:right;'>&#8377; {itm.taxable_value:,.2f}</td>"
        f"<td style='text-align:right;'>&#8377; {itm.books_tax:,.2f}</td>"
        f"<td style='text-align:right;'>&#8377; {itm.gstr2b_tax:,.2f}</td>"
        f"<td style='text-align:right;color:#dc2626;font-weight:bold;'>"
        f"&#8377; {itm.tax_at_risk:,.2f}</td>"
        f"<td><span style='background:#fee2e2;color:#991b1b;padding:2px 6px;"
        f"border-radius:4px;font-size:11px;font-weight:600;'>{itm.discrepancy_type}</span></td>"
        f"</tr>"
        for itm in items
    )

    return f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<title>Statutory Demand Notice - {ref_no}</title>
<style>
  @page {{ size: A4 portrait; margin: 12mm 15mm; }}
  body {{
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Arial, sans-serif;
    color: #0f172a; line-height: 1.55; background: #f1f5f9; margin: 0; padding: 24px 12px;
  }}
  .action-bar {{
    max-width: 860px; margin: 0 auto 16px auto; display: flex; justify-content: space-between;
    align-items: center; background: #ffffff; padding: 10px 18px; border-radius: 6px;
    border: 1px solid #cbd5e1; box-shadow: 0 1px 3px rgba(0,0,0,0.05);
  }}
  .action-bar button {{
    background: #1e3a8a; color: #ffffff; border: none; padding: 8px 16px;
    border-radius: 5px; font-size: 13px; font-weight: 600; cursor: pointer;
  }}
  .action-bar button:hover {{ background: #1d4ed8; }}
  .letter-container {{
    max-width: 860px; margin: 0 auto; background: #ffffff; padding: 48px 56px;
    border: 1px solid #cbd5e1; border-radius: 4px; box-shadow: 0 4px 12px rgba(0,0,0,0.06);
  }}
  .letterhead {{
    border-bottom: 3px double #0f172a; padding-bottom: 14px; margin-bottom: 20px;
  }}
  .company-name {{
    font-size: 22px; font-weight: 800; color: #0f172a; text-transform: uppercase;
    letter-spacing: 0.5px; margin: 0;
  }}
  .company-meta {{ font-size: 12px; color: #475569; margin-top: 3px; font-weight: 500; }}
  .dispatch-tag {{
    float: right; font-size: 11px; font-weight: 700; color: #1e3a8a; background: #eff6ff;
    border: 1px solid #bfdbfe; padding: 4px 8px; border-radius: 4px; text-transform: uppercase;
  }}
  .meta-grid {{
    display: grid; grid-template-columns: 1fr 1fr; gap: 16px; background: #f8fafc;
    border: 1px solid #e2e8f0; padding: 14px 18px; border-radius: 6px; margin: 18px 0;
    font-size: 13px;
  }}
  .subject-box {{
    background: #f8fafc; border-left: 4px solid #0f172a; padding: 10px 14px;
    margin: 18px 0; font-size: 13px; font-weight: 700; color: #0f172a; text-transform: uppercase;
  }}
  .badge {{
    display: inline-block; padding: 3px 8px; border-radius: 4px; color: #ffffff;
    font-size: 11px; font-weight: 700; background: {banner_color};
  }}
  .legal-box {{
    background: #fef2f2; border: 1px solid #fecaca; border-left: 4px solid #dc2626;
    padding: 12px 16px; margin: 16px 0; font-size: 13px; color: #991b1b;
  }}
  .legal-body {{ font-size: 13px; text-align: justify; line-height: 1.6; margin: 16px 0; }}
  .legal-body p {{ margin-bottom: 10px; }}
  .legal-body ol {{ margin: 8px 0 12px 20px; padding: 0; }}
  .legal-body li {{ margin-bottom: 6px; }}
  table.sched-table {{ width: 100%; border-collapse: collapse; font-size: 12px; margin: 18px 0; }}
  table.sched-table th, table.sched-table td {{ border: 1px solid #cbd5e1; padding: 8px 10px; }}
  table.sched-table th {{
    background: #f1f5f9; color: #0f172a; font-weight: 700;
    text-transform: uppercase; font-size: 11px;
  }}
  table.sched-table tr.total-row td {{
    font-weight: 700; background: #f8fafc;
    border-top: 2px solid #0f172a; border-bottom: 3px double #0f172a;
  }}
  .signoff-section {{
    margin-top: 36px; display: flex; justify-content: space-between; align-items: flex-end;
  }}
  .signoff-block {{ font-size: 13px; }}
  .seal-box {{
    border: 2px dashed #94a3b8; padding: 12px 16px; border-radius: 6px; text-align: center;
    font-size: 10px; color: #64748b; text-transform: uppercase; letter-spacing: 0.5px;
    width: 180px;
  }}
  @media print {{
    body {{ background: #ffffff; padding: 0; }}
    .action-bar {{ display: none !important; }}
    .letter-container {{
      border: none !important; box-shadow: none !important; padding: 0 !important;
      max-width: 100% !important;
    }}
  }}
</style>
</head>
<body>
  <div class="action-bar">
    <div><strong>GST Copilot 2.0 &bull; Statutory Letterhead Preview</strong></div>
    <div>
      <button type="button" onclick="window.print()">Print / Save as PDF</button>
    </div>
  </div>

  <div class="letter-container">
    <div class="letterhead">
      <div class="dispatch-tag">Transmitted via Registered Email &amp; Speed Post</div>
      <h1 class="company-name">{rec_name}</h1>
      <div class="company-meta">
        Corporate Taxation, Indirect Taxes &amp; Accounts Payable Division &bull;
        <strong>GSTIN:</strong> {rec_gstin}
      </div>
    </div>

    <div class="meta-grid">
      <div>
        <strong>TO (SUPPLIER / VENDOR):</strong><br>
        {sup_name}<br>
        <strong>GSTIN:</strong> {sup_gstin}
      </div>
      <div>
        <strong>NOTICE REF:</strong> {ref_no}<br>
        <strong>DATE OF ISSUE:</strong> {notice_date.strftime("%d-%b-%Y")}<br>
        <strong>FINANCIAL YEAR:</strong> {fy}<br>
        <strong>STATUS:</strong>
        <span class="badge">{urgency_label} &mdash; {max(0, days_rem)} Days to Cutoff</span>
      </div>
    </div>

    <div class="subject-box">
      SUBJECT: STATUTORY DEMAND NOTICE UNDER SECTION 16(2)(aa) &amp; SECTION 16(4) OF THE CGST ACT,
      2017 READ WITH SECTION 155 AND SECTION 50 &mdash; NON-REFLECTION OF TAX INVOICES IN GSTR-2B
    </div>

    <div class="legal-body">
      <p>Dear Sir / Madam,</p>
      <p>
        On cross-reconciling our Books of Accounts for Financial Year {fy} against Form GSTR-2B
        generated by the GST Common Portal, it has been observed that the tax invoices detailed in
        the enclosed Schedule have either <strong>not been uploaded</strong> by you in Form GSTR-1,
        or have been reported with material tax discrepancies.
      </p>

      <div class="legal-box">
        <strong>CRITICAL STATUTORY NOTICE:</strong>
        Input Tax Credit amounting to <strong>&#8377; {tot_tax_risk:,.2f}</strong> is currently
        blocked and disallowed to us on account of your non-compliance. Under Section 16(4) of the
        CGST Act, the absolute statutory deadline for rectification is
        <strong>{cutoff_str}</strong>. Post this date, credit is permanently forfeited by statute.
      </div>

      <p>Please note the following statutory provisions governing this intimation:</p>
      <ol>
        <li>
          <strong>Section 16(2)(aa) of the CGST Act, 2017:</strong> No registered person shall be
          entitled to Input Tax Credit unless the details of the invoice or debit note have been
          furnished by the supplier in Form GSTR-1 and such details have been communicated to the
          recipient in Form GSTR-2B.
        </li>
        <li>
          <strong>Section 16(4) of the CGST Act, 2017:</strong> A registered person shall not be
          entitled to take input tax credit in respect of any invoice or debit note after 30th
          November following the end of the financial year to which such invoice pertains
          (Statutory deadline: <strong>{cutoff_str}</strong> &mdash;
          <strong>{max(0, days_rem)} days remaining</strong>).
        </li>
        <li>
          <strong>Section 155 of the CGST Act, 2017:</strong> The burden of proof to prove that
          input tax credit has been legitimately claimed lies entirely upon the registered person.
        </li>
      </ol>
    </div>

    <table class="sched-table">
      <thead>
        <tr>
          <th>Invoice No</th>
          <th>Invoice Date</th>
          <th style="text-align:right;">Taxable Value (&#8377;)</th>
          <th style="text-align:right;">Books Tax (&#8377;)</th>
          <th style="text-align:right;">GSTR-2B Tax (&#8377;)</th>
          <th style="text-align:right;">Tax at Risk (&#8377;)</th>
          <th>Discrepancy Nature</th>
        </tr>
      </thead>
      <tbody>
        {rows_html}
        <tr class="total-row">
          <td colspan="2">TOTAL DISCREPANCY</td>
          <td style="text-align:right;">&#8377; {tot_taxable:,.2f}</td>
          <td colspan="2"></td>
          <td style="text-align:right;color:#dc2626;">&#8377; {tot_tax_risk:,.2f}</td>
          <td></td>
        </tr>
      </tbody>
    </table>

    <div class="legal-body">
      <p>
        <strong>MANDATORY CURE PERIOD WITHIN 7 (SEVEN) DAYS:</strong><br>
        You are hereby called upon to immediately furnish or amend these invoices in your next Form
        GSTR-1 or through Form GSTR-1A, ensuring complete reflection in our Form GSTR-2B.
      </p>
      <p>
        <strong>NOTICE OF PAYMENT WITHHOLDING &amp; STATUTORY INTEREST:</strong><br>
        Failing prompt rectification before the Section 16(4) cutoff date, please take notice that
        we shall withhold an amount equivalent to <strong>&#8377; {tot_tax_risk:,.2f}</strong> along
        with statutory interest at 18% per annum under Section 50 of the CGST Act, 2017 from your
        pending or future payment disbursements, and initiate appropriate commercial and legal
        remedies for full indemnification of tax loss.
      </p>
    </div>

    <div class="signoff-section">
      <div class="signoff-block">
        Yours faithfully,<br>
        <strong>For and on behalf of {rec_name}</strong><br><br><br>
        __________________________________________<br>
        <strong>Authorized Signatory</strong><br>
        Corporate Taxation &amp; Accounts Payable
      </div>
      <div class="seal-box">
        Official Corporate Seal<br>
        Digital Tax Verification<br>
        Ref: {ref_no[:18]}
      </div>
    </div>
  </div>
</body>
</html>"""
