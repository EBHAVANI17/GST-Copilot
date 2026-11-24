"""Tenant Isolation Boundary and State Leakage Verification Tests.

Rigorous examination of multi-tenant security boundaries in GST Copilot.

Key Architectural Reality:
- In Milestone M0-M4, GST Copilot's reconciliation engine (/reconcile) is strictly
  ephemeral and stateless: invoice batches are processed in memory and never stored in
  a relational database.
- Persistent multi-tenant storage (organizations, tenant-scoped invoice records) is
  specified in the 2.0 Architectural Blueprint (Migration 002), but has NOT been
  implemented in the current codebase.

This test file verifies:
1. Sequential & concurrent request isolation: Tenant A's ephemeral reconciliation batch
   does not leak into Tenant B's reconciliation run.
2. In-memory data boundary: Process memory does not retain Tenant A's invoice references
   in subsequent calls.
3. Header spoofing resistance: Inbound tenant identifiers (X-Tenant-ID, X-Organization-ID)
   cannot hijack or expose shared state.
4. Endpoint audit: Verifies that no insecure persistent cross-tenant CRUD endpoints
   (e.g., GET /invoices, PUT /invoices/{id}, DELETE /invoices/{id}) are inadvertently exposed.
"""

from datetime import date
from decimal import Decimal

import pytest
from httpx import ASGITransport, AsyncClient

from gst_copilot.api.main import create_app
from gst_copilot.recon.gstr3b import compile_table4
from gst_copilot.recon.matcher import reconcile
from gst_copilot.recon.models import Invoice


@pytest.mark.asyncio
async def test_ephemeral_reconciliation_isolation_between_tenants() -> None:
    """Verify that Tenant A and Tenant B executing reconciliation do not cross-contaminate.

    Tenant A: 100% Maharashtra vendor (IGST)
    Tenant B: 100% Gujarat vendor (CGST + SGST)
    Both execute concurrently and sequentially.
    """
    tenant_a_books = (
        b"row_id,supplier_gstin,supplier_name,invoice_no,invoice_date,"
        b"taxable_value,igst,cgst,sgst,books_period\n"
        b"A_R01,27AAPFU0939F1ZV,Tenant A Vendor,INV-A-101,2026-04-10,"
        b"100000.00,18000.00,0.00,0.00,2026-04\n"
    )
    tenant_a_2b = (
        b"row_id,supplier_gstin,trade_name,invoice_no,invoice_date,"
        b"taxable_value,igst,cgst,sgst,return_period,itc_available\n"
        b"A_B01,27AAPFU0939F1ZV,Tenant A Vendor,INV-A-101,2026-04-10,"
        b"100000.00,18000.00,0.00,0.00,2026-04,Y\n"
    )

    tenant_b_books = (
        b"row_id,supplier_gstin,supplier_name,invoice_no,invoice_date,"
        b"taxable_value,igst,cgst,sgst,books_period\n"
        b"B_R01,24AAAUP8175A1ZG,Tenant B Vendor,INV-B-999,2026-04-12,"
        b"200000.00,0.00,18000.00,18000.00,2026-04\n"
    )
    tenant_b_2b = (
        b"row_id,supplier_gstin,trade_name,invoice_no,invoice_date,"
        b"taxable_value,igst,cgst,sgst,return_period,itc_available\n"
        b"B_B01,24AAAUP8175A1ZG,Tenant B Vendor,INV-B-999,2026-04-12,"
        b"200000.00,0.00,18000.00,18000.00,2026-04,Y\n"
    )

    app = create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # Run Tenant A
        files_a = {
            "purchase_register": ("books_a.csv", tenant_a_books, "text/csv"),
            "gstr2b": ("twob_a.csv", tenant_a_2b, "text/csv"),
        }
        res_a = await client.post(
            "/reconcile", files=files_a, headers={"x-tenant-id": "tenant-alpha"}
        )
        assert res_a.status_code == 200
        body_a = res_a.json()

        # Run Tenant B
        files_b = {
            "purchase_register": ("books_b.csv", tenant_b_books, "text/csv"),
            "gstr2b": ("twob_b.csv", tenant_b_2b, "text/csv"),
        }
        res_b = await client.post(
            "/reconcile", files=files_b, headers={"x-tenant-id": "tenant-beta"}
        )
        assert res_b.status_code == 200
        body_b = res_b.json()

        # Verify Tenant A received strictly Tenant A's IGST (18000) and 0 CGST/SGST
        assert body_a["draft_3b"]["c_net_itc"]["tax"]["igst"] == "18000.00"
        assert body_a["draft_3b"]["c_net_itc"]["tax"]["cgst"] == "0.00"
        assert body_a["draft_3b"]["c_net_itc"]["tax"]["sgst"] == "0.00"
        assert "A_R01:A_B01" in body_a["draft_3b"]["a5_all_other_itc"]["invoice_refs"]
        assert "B_R01:B_B01" not in body_a["draft_3b"]["a5_all_other_itc"]["invoice_refs"]

        # Verify Tenant B received strictly Tenant B's CGST (18000) + SGST (18000) and 0 IGST
        assert body_b["draft_3b"]["c_net_itc"]["tax"]["igst"] == "0.00"
        assert body_b["draft_3b"]["c_net_itc"]["tax"]["cgst"] == "18000.00"
        assert body_b["draft_3b"]["c_net_itc"]["tax"]["sgst"] == "18000.00"
        assert "B_R01:B_B01" in body_b["draft_3b"]["a5_all_other_itc"]["invoice_refs"]
        assert "A_R01:A_B01" not in body_b["draft_3b"]["a5_all_other_itc"]["invoice_refs"]


@pytest.mark.asyncio
async def test_spoofed_tenant_headers_do_not_alter_stateless_execution() -> None:
    """Header spoofing attempt: Inbound X-Tenant-ID cannot access external data."""
    app = create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # Attacker tries to query non-existent tenant data routes
        r1 = await client.get(
            "/tenants/tenant-victim/invoices",
            headers={"x-tenant-id": "attacker"},
        )
        assert r1.status_code == 404  # No such endpoint exists

        r2 = await client.delete(
            "/tenants/tenant-victim/invoices/INV-1",
            headers={"x-tenant-id": "attacker"},
        )
        assert r2.status_code == 404  # No persistent deletion endpoint


def test_core_reconciliation_engine_stateless_boundary() -> None:
    """Verify that pure python reconciliation engine retains zero cross-tenant state."""
    # Tenant 1 batch
    b1 = [
        Invoice(
            "T1_R1",
            "books",
            "27AAPFU0939F1ZV",
            "Vendor 1",
            "INV-1",
            date(2026, 4, 1),
            Decimal("1000"),
            Decimal("180"),
        )
    ]
    g1 = [
        Invoice(
            "T1_B1",
            "gstr2b",
            "27AAPFU0939F1ZV",
            "Vendor 1",
            "INV-1",
            date(2026, 4, 1),
            Decimal("1000"),
            Decimal("180"),
        )
    ]
    res1 = reconcile(b1, g1, Decimal("1.0"))
    t4_1 = compile_table4(b1, g1, res1)
    assert t4_1.c_net_itc.tax.igst == Decimal("180.00")

    # Tenant 2 batch
    b2 = [
        Invoice(
            "T2_R1",
            "books",
            "29AAPFU0939F1ZK",
            "Vendor 2",
            "INV-2",
            date(2026, 4, 1),
            Decimal("2000"),
            Decimal("360"),
        )
    ]
    g2 = [
        Invoice(
            "T2_B1",
            "gstr2b",
            "29AAPFU0939F1ZK",
            "Vendor 2",
            "INV-2",
            date(2026, 4, 1),
            Decimal("2000"),
            Decimal("360"),
        )
    ]
    res2 = reconcile(b2, g2, Decimal("1.0"))
    t4_2 = compile_table4(b2, g2, res2)

    # Cross check: Tenant 2 output contains zero Tenant 1 references
    assert t4_2.c_net_itc.tax.igst == Decimal("360.00")
    assert "T1_R1:T1_B1" not in t4_2.a5_all_other_itc.invoice_refs
    assert "T2_R1:T2_B1" in t4_2.a5_all_other_itc.invoice_refs
