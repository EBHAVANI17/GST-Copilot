"""Section 194Q TDS & Section 206C(1H) TCS Threshold Monitor & Compliance Engine.

Statutory Framework:
- Section 194Q (Income-tax Act, 1961): Any person being a buyer who is responsible for
  paying any sum to any resident seller for purchase of any goods of the value or aggregate
  of such value exceeding fifty lakh rupees (INR 50,00,000) in any previous year, shall at
  the time of credit of such sum to the account of the seller or at the time of payment
  thereof by any mode, whichever is earlier, deduct an amount equal to 0.1 per cent of such
  sum exceeding fifty lakh rupees as income-tax.
- Section 206C(1H): Tax Collected at Source (TCS) on sale of goods exceeding INR 50,00,000.
- CBDT Circular No. 13 of 2021 (Guidelines under section 194Q):
  - Precedence Rule (Question 4.8): Section 194Q has priority over Section 206C(1H). If buyer
    is liable to deduct tax under Section 194Q, tax shall not be collected under 206C(1H).
  - Tax Base Calculation: TDS is to be deducted on the purchase value excluding GST if GST
    is indicated separately in the invoice/credit note.
  - Section 206AA Penalty Rate: If the seller does not furnish PAN, TDS is deductible at 5.0%.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Literal

from gst_copilot.recon.gstin import pan_from_gstin
from gst_copilot.recon.models import Invoice

ZERO = Decimal("0.00")
CENT = Decimal("0.01")
THRESHOLD_50_LAKHS = Decimal("5000000.00")
STANDARD_TDS_RATE = Decimal("0.001")  # 0.1%
PENALTY_TDS_RATE_206AA = Decimal("0.05")  # 5.0%

_PAN_REGEX = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")


def is_valid_pan(pan: str) -> bool:
    """Validate 10-character alphanumeric Indian Permanent Account Number (PAN)."""
    return bool(_PAN_REGEX.match(pan.strip().upper()))


def financial_year_for_date(d: date) -> str:
    """Return statutory Indian Financial Year string (e.g. '2026-27') for a given date."""
    if d.month >= 4:
        next_yr_suffix = str(d.year + 1)[-2:]
        return f"{d.year}-{next_yr_suffix}"
    prev_yr = d.year - 1
    curr_yr_suffix = str(d.year)[-2:]
    return f"{prev_yr}-{curr_yr_suffix}"


@dataclass(frozen=True)
class SupplierTdsSummary:
    """Cumulative financial-year analysis for a supplier under Section 194Q/206C(1H)."""

    financial_year: str
    supplier_pan: str
    supplier_name: str
    gstins: list[str]
    invoice_count: int
    total_taxable_value: Decimal
    total_tax_amount: Decimal
    total_invoice_value: Decimal
    threshold_limit: Decimal
    threshold_breached: bool
    excess_over_threshold: Decimal
    tds_rate: Decimal
    mandatory_tds_amount: Decimal
    pan_valid: bool
    status: Literal["EXEMPT_BELOW_50L", "THRESHOLD_BREACHED_TDS_MANDATORY"]
    action_required: str
    tcs_206c1h_applicable: bool
    conflict_note: str
    invoice_numbers: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class TdsTcsComplianceReport:
    """Consolidated compliance report across all vendors for an enterprise."""

    financial_year: str
    total_suppliers_analyzed: int
    suppliers_breaching_threshold: int
    total_turnover_analyzed: Decimal
    total_excess_subject_to_tds: Decimal
    total_mandatory_tds_liability: Decimal
    buyer_turnover_exceeds_10cr: bool
    supplier_summaries: list[SupplierTdsSummary]


def analyze_section_194q_compliance(
    invoices: list[Invoice],
    buyer_turnover_exceeds_10cr: bool = True,
    target_fy: str | None = None,
) -> TdsTcsComplianceReport:
    """Analyze inward purchase register invoices for Section 194Q TDS threshold liability.

    Args:
        invoices: Inward purchase invoices (books).
        buyer_turnover_exceeds_10cr: Whether buyer's gross turnover exceeded INR 10 Crores
            in the immediately preceding financial year (making 194Q mandatory).
        target_fy: Optional filter for a specific financial year (e.g. '2026-27'). If None,
            the most prevalent FY in the invoice batch is evaluated.
    """
    if not invoices:
        fy = target_fy or financial_year_for_date(date.today())
        return TdsTcsComplianceReport(
            financial_year=fy,
            total_suppliers_analyzed=0,
            suppliers_breaching_threshold=0,
            total_turnover_analyzed=ZERO,
            total_excess_subject_to_tds=ZERO,
            total_mandatory_tds_liability=ZERO,
            buyer_turnover_exceeds_10cr=buyer_turnover_exceeds_10cr,
            supplier_summaries=[],
        )

    # Determine financial year
    if not target_fy:
        fy_counts: dict[str, int] = {}
        for inv in invoices:
            fy_str = financial_year_for_date(inv.invoice_date)
            fy_counts[fy_str] = fy_counts.get(fy_str, 0) + 1
        target_fy = max(fy_counts.items(), key=lambda kv: kv[1])[0]

    # Group by supplier PAN (aggregating multiple GSTINs under the same entity)
    pan_groups: dict[str, list[Invoice]] = {}
    for inv in invoices:
        if financial_year_for_date(inv.invoice_date) != target_fy:
            continue
        pan = pan_from_gstin(inv.supplier_gstin) or "UNKNOWN_PAN"
        pan_groups.setdefault(pan, []).append(inv)

    supplier_summaries: list[SupplierTdsSummary] = []
    tot_turnover = ZERO
    tot_excess = ZERO
    tot_tds = ZERO
    breached_count = 0

    for pan, invs in pan_groups.items():
        # Aggregate amounts
        agg_taxable = sum((inv.taxable_value for inv in invs), ZERO)
        agg_tax = sum((inv.total_tax for inv in invs), ZERO)
        agg_total_val = agg_taxable + agg_tax
        tot_turnover += agg_taxable

        gstins = sorted({inv.supplier_gstin for inv in invs if inv.supplier_gstin})
        supplier_name = invs[0].supplier_name or "Unknown Supplier"
        inv_numbers = [inv.invoice_no for inv in invs]
        pan_ok = is_valid_pan(pan)

        breached = agg_taxable > THRESHOLD_50_LAKHS
        status: Literal["EXEMPT_BELOW_50L", "THRESHOLD_BREACHED_TDS_MANDATORY"]

        if breached:
            breached_count += 1
            excess = agg_taxable - THRESHOLD_50_LAKHS
            tot_excess += excess

            if not buyer_turnover_exceeds_10cr:
                # Buyer turnover <= 10 Cr: exempt from 194Q. Seller may collect TCS under 206C(1H)
                tds_rate = ZERO
                tds_amt = ZERO
                status = "EXEMPT_BELOW_50L"
                action = (
                    "Buyer turnover <= 10 Cr in preceding FY; Section 194Q TDS is NOT mandatory. "
                    "Seller may collect 0.1% TCS under Section 206C(1H) if seller turnover > 10 Cr."
                )
                tcs_applicable = True
                conflict_note = "Seller TCS under 206C(1H) permitted as Buyer is exempt from 194Q."
            else:
                # Buyer turnover > 10 Cr: Section 194Q is mandatory!
                # If PAN invalid or missing, Section 206AA penalty rate (5.0%) applies.
                tds_rate = STANDARD_TDS_RATE if pan_ok else PENALTY_TDS_RATE_206AA
                tds_amt = (excess * tds_rate).quantize(CENT)
                tot_tds += tds_amt
                status = "THRESHOLD_BREACHED_TDS_MANDATORY"
                pan_warning = (
                    "" if pan_ok else " CRITICAL: Invalid PAN triggers Sec 206AA rate (5.0%)!"
                )
                action = (
                    f"Deduct 0.1% TDS (INR {tds_amt:,.2f}) under Section 194Q on excess purchase "
                    f"value of INR {excess:,.2f} at time of credit/payment.{pan_warning} "
                    f"Deposit via Challan ITNS 281 by 7th of subsequent month and file Form 26Q."
                )
                tcs_applicable = False
                conflict_note = (
                    "Section 194Q overrides Section 206C(1H) per CBDT Circular 13/2021. "
                    "Seller is legally prohibited from charging TCS once Buyer deducts 194Q TDS."
                )
        else:
            excess = ZERO
            tds_rate = ZERO
            tds_amt = ZERO
            status = "EXEMPT_BELOW_50L"
            rem = THRESHOLD_50_LAKHS - agg_taxable
            action = (
                f"Cumulative FY turnover is INR {agg_taxable:,.2f} "
                f"(INR {rem:,.2f} head-room remaining before INR 50 Lakhs threshold). "
                f"No TDS under Section 194Q currently required."
            )
            tcs_applicable = False
            conflict_note = "Below threshold; neither 194Q nor 206C(1H) triggered."

        summary = SupplierTdsSummary(
            financial_year=target_fy,
            supplier_pan=pan,
            supplier_name=supplier_name,
            gstins=gstins,
            invoice_count=len(invs),
            total_taxable_value=agg_taxable,
            total_tax_amount=agg_tax,
            total_invoice_value=agg_total_val,
            threshold_limit=THRESHOLD_50_LAKHS,
            threshold_breached=breached,
            excess_over_threshold=excess,
            tds_rate=tds_rate,
            mandatory_tds_amount=tds_amt,
            pan_valid=pan_ok,
            status=status,
            action_required=action,
            tcs_206c1h_applicable=tcs_applicable,
            conflict_note=conflict_note,
            invoice_numbers=inv_numbers,
        )
        supplier_summaries.append(summary)

    # Sort summaries: breached suppliers first, then by taxable value descending
    supplier_summaries.sort(key=lambda s: (not s.threshold_breached, -s.total_taxable_value))

    return TdsTcsComplianceReport(
        financial_year=target_fy,
        total_suppliers_analyzed=len(supplier_summaries),
        suppliers_breaching_threshold=breached_count,
        total_turnover_analyzed=tot_turnover,
        total_excess_subject_to_tds=tot_excess,
        total_mandatory_tds_liability=tot_tds,
        buyer_turnover_exceeds_10cr=buyer_turnover_exceeds_10cr,
        supplier_summaries=supplier_summaries,
    )
