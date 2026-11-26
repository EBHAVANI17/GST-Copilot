"""Income Tax Form 26AS & Annual Information Statement (AIS) Cross-Reconciliation Engine.

Statutory Context:
- Section 148 / 143(1) of the Income-tax Act, 1961: Computer-generated scrutiny notices
  triggered by mismatches between turnover reported in Income Tax Return (ITR) and
  data captured in Form 26AS / AIS.
- Rule 88C & Form GST DRC-01B / DRC-01C: Automated GST demand intimations triggered by
  discrepancies between outward liability reported in GSTR-1, tax paid in GSTR-3B,
  and turnover reflected in Income Tax systems.
- Tax Audit Form 3CD (Clause 44) & Form GSTR-9C (Table 5): Mandatory statutory reconciliation
  between Audited Financial Accounts turnover and GST reported turnover.
"""

from __future__ import annotations

import csv
import io
import json
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal

from gst_copilot.recon.gstin import pan_from_gstin
from gst_copilot.recon.models import ZERO, Invoice
from gst_copilot.recon.tds_tcs import financial_year_for_date

CENT = Decimal("0.01")

AisDiscrepancyLabel = Literal[
    "REVENUE_MATCHED",
    "TURNOVER_HIGHER_IN_GST",
    "UNREPORTED_IN_GST_AUDIT_RISK",
    "MISSING_IN_GST_BOOKS",
    "NO_TDS_REPORTED_IN_AIS",
]


@dataclass(frozen=True)
class AisTransaction:
    """One transaction record from Income Tax Form 26AS or AIS."""

    deductor_pan: str
    deductor_name: str
    section_code: str  # e.g. '194Q', '194C', '194J', '206C', 'GST-01'
    transaction_date: date
    gross_amount: Decimal  # gross consideration / turnover credited
    tds_deposited: Decimal  # tax deducted/collected at source
    period: str  # quarter or month e.g. 'Q1', '2026-05'
    source_type: str = "AIS_PART_B"


@dataclass(frozen=True)
class CustomerAisReconSchedule:
    """Reconciliation schedule for one customer/buyer PAN across GST and Income Tax AIS."""

    customer_pan: str
    customer_name: str
    gstins: list[str]
    financial_year: str
    gst_taxable_turnover: Decimal
    gst_invoices_count: int
    ais_reported_turnover: Decimal
    ais_transactions_count: int
    total_tds_deducted: Decimal
    variance_amount: Decimal  # gst_turnover - ais_turnover
    status: AisDiscrepancyLabel
    audit_risk_level: Literal["SAFE", "LOW_INFORMATIVE", "HIGH_NOTICE_RISK"]
    statutory_explanation: str
    recommended_action: str


@dataclass(frozen=True)
class AisGstReconciliationReport:
    """Consolidated statutory cross-reconciliation report between GST and Income Tax."""

    financial_year: str
    total_customers_analyzed: int
    matched_customers_count: int
    variance_customers_count: int
    total_gst_turnover: Decimal
    total_ais_turnover: Decimal
    net_variance: Decimal
    high_risk_unreported_gst_exposure: Decimal
    schedules: list[CustomerAisReconSchedule]


def parse_ais_data(data: bytes, filename: str) -> list[AisTransaction]:
    """Parse Income Tax AIS JSON or Form 26AS CSV data into AisTransaction records."""
    text = data.decode("utf-8-sig", errors="replace").strip()
    fn = filename.lower()

    if fn.endswith(".json") or text.startswith(("{", "[")):
        return _parse_ais_json(text)
    return _parse_26as_csv(text)


def _parse_ais_json(text: str) -> list[AisTransaction]:
    """Parse official Income Tax portal AIS JSON format."""
    parsed = json.loads(text)
    items: list[AisTransaction] = []

    # Handle both top-level list and wrapped structure (e.g. {"aisDetails": [...]})
    raw_list = (
        parsed
        if isinstance(parsed, list)
        else parsed.get("aisDetails")
        or parsed.get("tdsDetails")
        or parsed.get("transactions")
        or []
    )

    for row in raw_list:
        if not isinstance(row, dict):
            continue
        pan = (
            str(row.get("deductorPan") or row.get("pan") or row.get("deductor_pan") or "")
            .strip()
            .upper()
        )
        name = str(
            row.get("deductorName") or row.get("name") or row.get("deductor_name") or "Unknown"
        )
        sec = str(row.get("section") or row.get("sectionCode") or "194Q")

        amt_str = str(
            row.get("grossAmount") or row.get("amount") or row.get("gross_amount") or "0.00"
        )
        tds_str = str(
            row.get("tdsDeposited") or row.get("tds") or row.get("tds_deposited") or "0.00"
        )

        try:
            gross = Decimal(amt_str)
        except Exception:
            gross = ZERO
        try:
            tds = Decimal(tds_str)
        except Exception:
            tds = ZERO

        d_str = str(
            row.get("date") or row.get("transactionDate") or row.get("transaction_date") or ""
        )
        try:
            tx_date = date.fromisoformat(d_str[:10])
        except Exception:
            tx_date = date.today()

        period = str(row.get("period") or row.get("quarter") or "")

        items.append(
            AisTransaction(
                deductor_pan=pan,
                deductor_name=name,
                section_code=sec,
                transaction_date=tx_date,
                gross_amount=gross,
                tds_deposited=tds,
                period=period,
                source_type="AIS_JSON",
            )
        )
    return items


def _parse_26as_csv(text: str) -> list[AisTransaction]:
    """Parse Form 26AS tabular CSV export."""
    reader = csv.DictReader(io.StringIO(text))
    items: list[AisTransaction] = []

    for row in reader:
        # Standardize keys
        clean = {k.strip().lower().replace(" ", "_"): v.strip() for k, v in row.items() if k}
        pan = clean.get("deductor_pan") or clean.get("pan") or ""
        name = clean.get("deductor_name") or clean.get("name") or "Unknown Deductor"
        sec = clean.get("section") or clean.get("section_code") or "194Q"

        amt_val = (
            clean.get("gross_amount") or clean.get("amount") or clean.get("paid_credited") or "0.00"
        )
        tds_val = (
            clean.get("tds_deposited") or clean.get("tds") or clean.get("tax_deducted") or "0.00"
        )

        try:
            gross = Decimal(amt_val)
        except Exception:
            gross = ZERO
        try:
            tds = Decimal(tds_val)
        except Exception:
            tds = ZERO

        d_str = clean.get("date") or clean.get("transaction_date") or ""
        try:
            tx_date = date.fromisoformat(d_str[:10])
        except Exception:
            tx_date = date.today()

        period = clean.get("period") or clean.get("quarter") or ""

        items.append(
            AisTransaction(
                deductor_pan=pan.upper(),
                deductor_name=name,
                section_code=sec,
                transaction_date=tx_date,
                gross_amount=gross,
                tds_deposited=tds,
                period=period,
                source_type="FORM_26AS_CSV",
            )
        )
    return items


def reconcile_gst_with_ais(
    gst_outward_invoices: list[Invoice],
    ais_transactions: list[AisTransaction],
    tolerance: Decimal = Decimal("100.00"),
    target_fy: str | None = None,
) -> AisGstReconciliationReport:
    """Cross-reconcile GST outward supplies against Income Tax Form 26AS / AIS data.

    Matches sales by Customer PAN (characters 3-12 of recipient GSTIN).
    """
    if not target_fy:
        if gst_outward_invoices:
            target_fy = financial_year_for_date(gst_outward_invoices[0].invoice_date)
        elif ais_transactions:
            target_fy = financial_year_for_date(ais_transactions[0].transaction_date)
        else:
            target_fy = financial_year_for_date(date.today())

    # Group GST outward invoices by customer PAN
    gst_by_pan: dict[str, list[Invoice]] = {}
    for inv in gst_outward_invoices:
        if financial_year_for_date(inv.invoice_date) != target_fy:
            continue
        c_pan = pan_from_gstin(inv.supplier_gstin) or "UNKNOWN_PAN"
        gst_by_pan.setdefault(c_pan, []).append(inv)

    # Group AIS transactions by deductor PAN
    ais_by_pan: dict[str, list[AisTransaction]] = {}
    for tx in ais_transactions:
        if financial_year_for_date(tx.transaction_date) != target_fy:
            continue
        c_pan = tx.deductor_pan.upper() if tx.deductor_pan else "UNKNOWN_PAN"
        ais_by_pan.setdefault(c_pan, []).append(tx)

    all_pans = sorted(set(gst_by_pan.keys()) | set(ais_by_pan.keys()))
    schedules: list[CustomerAisReconSchedule] = []

    tot_gst_turnover = ZERO
    tot_ais_turnover = ZERO
    high_risk_exposure = ZERO
    matched_count = 0
    variance_count = 0

    for pan in all_pans:
        invs = gst_by_pan.get(pan, [])
        txs = ais_by_pan.get(pan, [])

        gst_turnover = sum((i.taxable_value for i in invs), ZERO)
        ais_turnover = sum((t.gross_amount for t in txs), ZERO)
        tds_tot = sum((t.tds_deposited for t in txs), ZERO)

        tot_gst_turnover += gst_turnover
        tot_ais_turnover += ais_turnover

        diff = gst_turnover - ais_turnover
        gstins = sorted({i.supplier_gstin for i in invs if i.supplier_gstin})

        # Determine customer name
        cust_name = ""
        if invs and invs[0].supplier_name:
            cust_name = invs[0].supplier_name
        elif txs and txs[0].deductor_name:
            cust_name = txs[0].deductor_name
        else:
            cust_name = f"Customer PAN {pan}"

        # Classify variance
        risk: Literal["SAFE", "LOW_INFORMATIVE", "HIGH_NOTICE_RISK"]
        if abs(diff) <= tolerance:
            status: AisDiscrepancyLabel = "REVENUE_MATCHED"
            risk = "SAFE"
            expl = (
                f"Turnover matches within tolerance (GST: INR {gst_turnover:,.2f}, "
                f"AIS: INR {ais_turnover:,.2f}). Compliant for Form 3CD Clause 44."
            )
            action = "No adjustment needed. Ready for statutory return filing."
            matched_count += 1
        elif gst_turnover > ZERO and ais_turnover == ZERO:
            status = "NO_TDS_REPORTED_IN_AIS"
            risk = "LOW_INFORMATIVE"
            expl = (
                f"Turnover of INR {gst_turnover:,.2f} declared in GST, but no corresponding "
                "TDS under 194Q/194C reported by buyer in AIS."
            )
            action = "Verify if buyer turnover < 10 Cr or transaction exempt from TDS."
            variance_count += 1
        elif gst_turnover == ZERO and ais_turnover > ZERO:
            status = "MISSING_IN_GST_BOOKS"
            risk = "HIGH_NOTICE_RISK"
            exposure = ais_turnover
            high_risk_exposure += exposure
            expl = (
                f"CRITICAL: Buyer deducted TDS on INR {ais_turnover:,.2f}, but ZERO turnover "
                "reported in GST sales register! Automated scrutiny trigger (DRC-01B)."
            )
            action = "Urgent: Investigate unbooked sales or furnish supplementary GSTR-1."
            variance_count += 1
        elif gst_turnover < ais_turnover:
            status = "UNREPORTED_IN_GST_AUDIT_RISK"
            risk = "HIGH_NOTICE_RISK"
            exposure = ais_turnover - gst_turnover
            high_risk_exposure += exposure
            expl = (
                f"CRITICAL: AIS reflects INR {ais_turnover:,.2f} credited, but GST books reflect "
                f"only INR {gst_turnover:,.2f} (Under-reported by INR {exposure:,.2f})."
            )
            action = "Reconcile unbilled revenue or timing difference before annual return filing."
            variance_count += 1
        else:
            status = "TURNOVER_HIGHER_IN_GST"
            risk = "LOW_INFORMATIVE"
            excess = gst_turnover - ais_turnover
            expl = (
                f"GST turnover exceeds AIS by INR {excess:,.2f}. Buyer may not have deducted "
                "TDS or deducted under a different PAN."
            )
            action = "Obtain Form 16A certificates from customer to confirm deduction status."
            variance_count += 1

        schedules.append(
            CustomerAisReconSchedule(
                customer_pan=pan,
                customer_name=cust_name,
                gstins=gstins,
                financial_year=target_fy,
                gst_taxable_turnover=gst_turnover,
                gst_invoices_count=len(invs),
                ais_reported_turnover=ais_turnover,
                ais_transactions_count=len(txs),
                total_tds_deducted=tds_tot,
                variance_amount=diff,
                status=status,
                audit_risk_level=risk,
                statutory_explanation=expl,
                recommended_action=action,
            )
        )

    # Sort schedules: High risk notices first, then largest negative variance
    risk_ranks = {"HIGH_NOTICE_RISK": 0, "LOW_INFORMATIVE": 1, "SAFE": 2}
    schedules.sort(key=lambda s: (risk_ranks.get(s.audit_risk_level, 99), s.variance_amount))

    return AisGstReconciliationReport(
        financial_year=target_fy,
        total_customers_analyzed=len(schedules),
        matched_customers_count=matched_count,
        variance_customers_count=variance_count,
        total_gst_turnover=tot_gst_turnover,
        total_ais_turnover=tot_ais_turnover,
        net_variance=tot_gst_turnover - tot_ais_turnover,
        high_risk_unreported_gst_exposure=high_risk_exposure,
        schedules=schedules,
    )
