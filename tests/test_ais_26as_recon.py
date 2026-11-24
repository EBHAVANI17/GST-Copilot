"""Tests for Income Tax Form 26AS / AIS Cross-Reconciliation Engine."""

import json
from datetime import date
from decimal import Decimal

from gst_copilot.recon.ais_26as import (
    AisTransaction,
    parse_ais_data,
    reconcile_gst_with_ais,
)
from gst_copilot.recon.models import Invoice


def test_parse_ais_json() -> None:
    sample_json = json.dumps(
        {
            "aisDetails": [
                {
                    "deductorPan": "AAACB1234F",
                    "deductorName": "Mega Corp",
                    "section": "194Q",
                    "date": "2026-05-20",
                    "grossAmount": "7500000.00",
                    "tdsDeposited": "7500.00",
                    "period": "Q1",
                }
            ]
        }
    ).encode("utf-8")

    txs = parse_ais_data(sample_json, "ais_statement.json")
    assert len(txs) == 1
    assert txs[0].deductor_pan == "AAACB1234F"
    assert txs[0].deductor_name == "Mega Corp"
    assert txs[0].gross_amount == Decimal("7500000.00")
    assert txs[0].tds_deposited == Decimal("7500.00")


def test_parse_26as_csv() -> None:
    sample_csv = (
        b"deductor_pan,deductor_name,section,transaction_date,gross_amount,tds_deposited,period\n"
        b"AAACB1234F,Mega Corp,194Q,2026-06-15,5000000.00,5000.00,Q1\n"
    )

    txs = parse_ais_data(sample_csv, "form26as.csv")
    assert len(txs) == 1
    assert txs[0].deductor_pan == "AAACB1234F"
    assert txs[0].gross_amount == Decimal("5000000.00")


def test_reconcile_gst_with_ais_matching() -> None:
    # 29AAACB1234F1Z5 -> PAN is AAACB1234F
    sales_inv = Invoice(
        row_id="S0001",
        source="books",
        supplier_gstin="29AAACB1234F1Z5",
        supplier_name="Mega Corp",
        invoice_no="SALES/001",
        invoice_date=date(2026, 5, 10),
        taxable_value=Decimal("5000000.00"),
        igst=Decimal("900000.00"),
    )
    ais_tx = AisTransaction(
        deductor_pan="AAACB1234F",
        deductor_name="Mega Corp",
        section_code="194Q",
        transaction_date=date(2026, 5, 10),
        gross_amount=Decimal("5000000.00"),
        tds_deposited=Decimal("5000.00"),
        period="Q1",
    )

    report = reconcile_gst_with_ais(
        gst_outward_invoices=[sales_inv],
        ais_transactions=[ais_tx],
        tolerance=Decimal("100.00"),
    )

    assert report.total_customers_analyzed == 1
    assert report.matched_customers_count == 1
    assert report.variance_customers_count == 0
    assert report.net_variance == Decimal("0.00")
    assert report.high_risk_unreported_gst_exposure == Decimal("0.00")

    sched = report.schedules[0]
    assert sched.status == "REVENUE_MATCHED"
    assert sched.audit_risk_level == "SAFE"


def test_reconcile_gst_with_ais_unreported_gst_risk() -> None:
    # GST reported only 30 Lakhs, but AIS reflects 50 Lakhs (20 Lakhs unbooked sales risk)
    sales_inv = Invoice(
        row_id="S0001",
        source="books",
        supplier_gstin="29AAACB1234F1Z5",
        supplier_name="Mega Corp",
        invoice_no="SALES/001",
        invoice_date=date(2026, 5, 10),
        taxable_value=Decimal("3000000.00"),
    )
    ais_tx = AisTransaction(
        deductor_pan="AAACB1234F",
        deductor_name="Mega Corp",
        section_code="194Q",
        transaction_date=date(2026, 5, 10),
        gross_amount=Decimal("5000000.00"),
        tds_deposited=Decimal("5000.00"),
        period="Q1",
    )

    report = reconcile_gst_with_ais(
        gst_outward_invoices=[sales_inv],
        ais_transactions=[ais_tx],
    )

    assert report.matched_customers_count == 0
    assert report.variance_customers_count == 1
    assert report.high_risk_unreported_gst_exposure == Decimal("2000000.00")

    sched = report.schedules[0]
    assert sched.status == "UNREPORTED_IN_GST_AUDIT_RISK"
    assert sched.audit_risk_level == "HIGH_NOTICE_RISK"
    assert "Under-reported by INR 2,000,000.00" in sched.statutory_explanation
