"""Multi-Tab Excel Reconciliation Pack Generator (ADR 0027, Enterprise Milestone M5).

Generates an audit-ready, multi-tab .xlsx workbook containing:
1. Executive Summary & GSTR-3B Table 4 Statutory Return Draft.
2. Matched Invoices Schedule (with deterministic match confidence scores).
3. Reconciliation Exceptions & Vendor Action Schedule (AP follow-up tasks).
4. Ineligible & Restricted Credits Schedule (Section 17(5), Section 16(4), PoS).
"""

import io
from decimal import Decimal

import xlsxwriter

from gst_copilot.recon.gstr3b import DraftTable4, Table4Row
from gst_copilot.recon.matcher import Result
from gst_copilot.recon.models import Invoice


def generate_reconciliation_excel_pack(
    books: list[Invoice],
    twob: list[Invoice],
    results: list[Result],
    draft_3b: DraftTable4,
    tolerance: Decimal = Decimal("1.00"),
) -> bytes:
    """Generate the comprehensive multi-tab Excel Reconciliation Pack."""
    buf = io.BytesIO()
    wb = xlsxwriter.Workbook(buf, {"in_memory": True})

    # Color Palette & Styles (Corporate Navy / Slate / Emerald / Amber)
    header_navy = wb.add_format(
        {
            "bold": True,
            "bg_color": "#1E3A8A",
            "font_color": "#FFFFFF",
            "border": 1,
            "align": "center",
            "valign": "vcenter",
        }
    )
    header_slate = wb.add_format(
        {
            "bold": True,
            "bg_color": "#334155",
            "font_color": "#FFFFFF",
            "border": 1,
            "align": "center",
            "valign": "vcenter",
        }
    )
    header_amber = wb.add_format(
        {
            "bold": True,
            "bg_color": "#9A3412",
            "font_color": "#FFFFFF",
            "border": 1,
            "align": "center",
            "valign": "vcenter",
        }
    )

    title_fmt = wb.add_format({"bold": True, "font_size": 13, "font_color": "#1E3A8A"})
    subtitle_fmt = wb.add_format({"italic": True, "font_color": "#475569", "font_size": 9})
    kpi_label_fmt = wb.add_format({"bold": True, "bg_color": "#F1F5F9", "border": 1})
    kpi_val_fmt = wb.add_format({"border": 1, "align": "right", "bold": True})
    num_fmt = wb.add_format({"num_format": "#,##0.00", "border": 1})
    num_bold_fmt = wb.add_format(
        {"bold": True, "num_format": "#,##0.00", "border": 1, "bg_color": "#F8FAFC"}
    )
    cell_fmt = wb.add_format({"border": 1})
    center_fmt = wb.add_format({"border": 1, "align": "center"})
    bold_fmt = wb.add_format({"bold": True, "border": 1})

    by_books = {inv.row_id: inv for inv in books}
    by_twob = {inv.row_id: inv for inv in twob}

    # =========================================================================
    # TAB 1: Executive Summary & GSTR-3B Table 4
    # =========================================================================
    ws1 = wb.add_worksheet("Summary & 3B Draft")
    ws1.set_column(0, 0, 14)
    ws1.set_column(1, 1, 48)
    ws1.set_column(2, 6, 16)
    ws1.set_column(7, 7, 14)

    ws1.write(0, 0, "GST COPILOT 2.0 — RECONCILIATION & GSTR-3B TABLE 4 REPORT", title_fmt)
    ws1.write(
        1,
        0,
        f"Statutory Reconciliation Pack | Tolerance: ±₹{tolerance:.2f} | Circular 170 Compliant",
        subtitle_fmt,
    )

    # 1. KPI Blocks
    ws1.write(3, 0, "RECONCILIATION SUMMARY", bold_fmt)
    ws1.write(4, 0, "Purchase Register (Books) Rows", kpi_label_fmt)
    ws1.write(4, 1, len(books), kpi_val_fmt)
    ws1.write(5, 0, "GSTR-2B Statement Rows", kpi_label_fmt)
    ws1.write(5, 1, len(twob), kpi_val_fmt)

    matched_count = sum(1 for r in results if r.label == "matched")
    exceptions_count = sum(
        1
        for r in results
        if r.label in ("amount_diff", "missing_in_2b", "missing_in_books", "tax_type")
    )
    ws1.write(6, 0, "Matched Invoices", kpi_label_fmt)
    ws1.write(6, 1, matched_count, kpi_val_fmt)
    ws1.write(7, 0, "Exceptions Requiring Action", kpi_label_fmt)
    ws1.write(7, 1, exceptions_count, kpi_val_fmt)
    ws1.write(8, 0, "Net ITC Available (4C)", kpi_label_fmt)
    ws1.write(8, 1, float(draft_3b.c_net_itc.tax.total), num_bold_fmt)

    # 2. Form GSTR-3B Table 4 Schedule
    ws1.write(11, 0, "FORM GSTR-3B TABLE 4 (ELIGIBLE ITC) DRAFT", bold_fmt)
    headers_t4 = [
        "Table 4 Row",
        "Description",
        "Integrated Tax (₹)",
        "Central Tax (₹)",
        "State Tax (₹)",
        "Cess (₹)",
        "Total Tax (₹)",
        "Invoice Count",
    ]
    for col_idx, h in enumerate(headers_t4):
        ws1.write(12, col_idx, h, header_navy)

    t4_rows: list[tuple[str, Table4Row | None]] = [
        ("4(A)(1)", draft_3b.a1_import_goods),
        ("4(A)(2)", draft_3b.a2_import_sez),
        ("4(A)(4)", draft_3b.a4_isd_credit),
        ("4(A)(5)", draft_3b.a5_all_other_itc),
        ("4(B)(1)", draft_3b.b1_permanent_reversals),
        ("4(B)(2)", draft_3b.b2_temporary_reversals),
        ("4(C)", draft_3b.c_net_itc),
        ("4(D)(1)", draft_3b.d1_reclaimed),
        ("4(D)(2)", draft_3b.d2_ineligible),
    ]

    r_idx = 13
    for key, row in t4_rows:
        if row is None:
            continue
        is_highlight = key == "4(C)"
        cf = num_bold_fmt if is_highlight else num_fmt
        bf = bold_fmt if is_highlight else cell_fmt

        ws1.write(r_idx, 0, row.row_key, center_fmt)
        ws1.write(r_idx, 1, row.description, bf)
        ws1.write(r_idx, 2, float(row.tax.igst), cf)
        ws1.write(r_idx, 3, float(row.tax.cgst), cf)
        ws1.write(r_idx, 4, float(row.tax.sgst), cf)
        ws1.write(r_idx, 5, float(row.tax.cess), cf)
        ws1.write(r_idx, 6, float(row.tax.total), cf)
        ws1.write(r_idx, 7, row.invoice_count, center_fmt)
        r_idx += 1

    ws1.write(
        r_idx + 2,
        0,
        "Note: Draft preparation aid only; not a filed return. Check before filing.",
        subtitle_fmt,
    )

    # =========================================================================
    # TAB 2: Matched Invoices Schedule
    # =========================================================================
    ws2 = wb.add_worksheet("Matched Schedule")
    headers_matched = [
        "Books ID",
        "GSTR-2B ID",
        "Match Status",
        "Confidence",
        "Supplier GSTIN",
        "Supplier Name",
        "Invoice No",
        "Invoice Date",
        "Books Taxable",
        "2B Taxable",
        "Books Tax",
        "2B Tax",
        "Variance",
    ]
    for col_idx, h in enumerate(headers_matched):
        ws2.write(0, col_idx, h, header_slate)
    ws2.set_column(0, 1, 12)
    ws2.set_column(2, 3, 14)
    ws2.set_column(4, 4, 18)
    ws2.set_column(5, 5, 26)
    ws2.set_column(6, 7, 14)
    ws2.set_column(8, 12, 14)

    row_count = 1
    matched_labels = ("matched", "invoice_no_format", "gstin_typo", "duplicate_in_books")
    for r in results:
        if r.label not in matched_labels:
            continue
        b = by_books.get(r.books_id or "")
        g = by_twob.get(r.gstr2b_id or "")
        inv = g or b
        if not inv:
            continue

        b_tx = float(b.taxable_value) if b else 0.0
        g_tx = float(g.taxable_value) if g else 0.0
        b_tax = float(b.total_tax) if b else 0.0
        g_tax = float(g.total_tax) if g else 0.0
        var = b_tax - g_tax if (b and g) else 0.0

        ws2.write(row_count, 0, r.books_id or "-", center_fmt)
        ws2.write(row_count, 1, r.gstr2b_id or "-", center_fmt)
        ws2.write(row_count, 2, r.label, cell_fmt)
        ws2.write(row_count, 3, float(r.confidence), num_fmt)
        ws2.write(row_count, 4, inv.supplier_gstin, center_fmt)
        ws2.write(row_count, 5, inv.supplier_name, cell_fmt)
        ws2.write(row_count, 6, inv.invoice_no, cell_fmt)
        ws2.write(row_count, 7, str(inv.invoice_date), center_fmt)
        ws2.write(row_count, 8, b_tx, num_fmt)
        ws2.write(row_count, 9, g_tx, num_fmt)
        ws2.write(row_count, 10, b_tax, num_fmt)
        ws2.write(row_count, 11, g_tax, num_fmt)
        ws2.write(row_count, 12, var, num_fmt)
        row_count += 1

    # =========================================================================
    # TAB 3: Exceptions & Vendor Action Schedule
    # =========================================================================
    ws3 = wb.add_worksheet("Exceptions & Action")
    headers_exc = [
        "Books ID",
        "GSTR-2B ID",
        "Discrepancy Category",
        "Supplier GSTIN",
        "Supplier Name",
        "Invoice No",
        "Invoice Date",
        "Taxable (₹)",
        "Tax Amount (₹)",
        "Discrepancy Details",
        "Recommended Action",
    ]
    for col_idx, h in enumerate(headers_exc):
        ws3.write(0, col_idx, h, header_amber)
    ws3.set_column(0, 1, 12)
    ws3.set_column(2, 2, 18)
    ws3.set_column(3, 3, 18)
    ws3.set_column(4, 4, 24)
    ws3.set_column(5, 6, 14)
    ws3.set_column(7, 8, 14)
    ws3.set_column(9, 9, 28)
    ws3.set_column(10, 10, 40)

    exc_row = 1
    action_map = {
        "missing_in_2b": "Notify supplier to file GSTR-1. ITC ineligible under s.16(2)(aa).",
        "missing_in_books": "Verify goods receipt. Reverse in 4(B)(2) until invoice booked.",
        "amount_diff": "Request Credit Note or Debit Note for tax variance.",
        "tax_type": "Place of Supply dispute. Request amendment in GSTR-1.",
        "itc_unavailable": "Statutory restriction (s.16(4) cutoff or PoS). Excluded.",
    }

    for r in results:
        if r.label not in action_map:
            continue
        b = by_books.get(r.books_id or "")
        g = by_twob.get(r.gstr2b_id or "")
        inv = b or g
        if not inv:
            continue

        details_str = "; ".join(f"{k}: {v}" for k, v in r.diffs.items()) or r.label
        act = action_map.get(r.label, "Manual verification required.")

        ws3.write(exc_row, 0, r.books_id or "-", center_fmt)
        ws3.write(exc_row, 1, r.gstr2b_id or "-", center_fmt)
        ws3.write(exc_row, 2, r.label, cell_fmt)
        ws3.write(exc_row, 3, inv.supplier_gstin, center_fmt)
        ws3.write(exc_row, 4, inv.supplier_name, cell_fmt)
        ws3.write(exc_row, 5, inv.invoice_no, cell_fmt)
        ws3.write(exc_row, 6, str(inv.invoice_date), center_fmt)
        ws3.write(exc_row, 7, float(inv.taxable_value), num_fmt)
        ws3.write(exc_row, 8, float(inv.total_tax), num_fmt)
        ws3.write(exc_row, 9, details_str, cell_fmt)
        ws3.write(exc_row, 10, act, cell_fmt)
        exc_row += 1

    # =========================================================================
    # TAB 4: Ineligible & Restricted Schedule
    # =========================================================================
    ws4 = wb.add_worksheet("Ineligible & Restricted")
    headers_inel = [
        "Record ID",
        "Source",
        "Restriction Category",
        "Supplier GSTIN",
        "Invoice No",
        "Invoice Date",
        "Tax Amount (₹)",
        "Statutory Basis",
    ]
    for col_idx, h in enumerate(headers_inel):
        ws4.write(0, col_idx, h, header_slate)
    ws4.set_column(0, 1, 14)
    ws4.set_column(2, 2, 22)
    ws4.set_column(3, 3, 18)
    ws4.set_column(4, 5, 14)
    ws4.set_column(6, 6, 14)
    ws4.set_column(7, 7, 40)

    inel_row = 1
    # Add restrictions from DraftTable4
    for rest in draft_3b.restrictions:
        ws4.write(inel_row, 0, rest.row_id, center_fmt)
        ws4.write(inel_row, 1, "GSTR-2B" if rest.row_id.startswith("G") else "Books", center_fmt)
        ws4.write(inel_row, 2, rest.basis, cell_fmt)
        ws4.write(inel_row, 3, "-", center_fmt)
        ws4.write(inel_row, 4, "-", center_fmt)
        ws4.write(inel_row, 5, "-", center_fmt)
        tot_tax = float(rest.igst + rest.cgst + rest.sgst + rest.cess)
        ws4.write(inel_row, 6, tot_tax, num_fmt)
        ws4.write(inel_row, 7, rest.detail, cell_fmt)
        inel_row += 1

    # Also list any 4(D)(2) or 17(5) items
    for r in results:
        if r.label == "itc_unavailable":
            g = by_twob.get(r.gstr2b_id or "")
            if g:
                ws4.write(inel_row, 0, g.row_id, center_fmt)
                ws4.write(inel_row, 1, "GSTR-2B", center_fmt)
                ws4.write(inel_row, 2, "GSTR-2B Restricted (4D2)", cell_fmt)
                ws4.write(inel_row, 3, g.supplier_gstin, center_fmt)
                ws4.write(inel_row, 4, g.invoice_no, cell_fmt)
                ws4.write(inel_row, 5, str(g.invoice_date), center_fmt)
                ws4.write(inel_row, 6, float(g.total_tax), num_fmt)
                ws4.write(
                    inel_row,
                    7,
                    g.extra.get("itc_reason") or "Ineligible per GSTR-2B communication",
                    cell_fmt,
                )
                inel_row += 1

    wb.close()
    buf.seek(0)
    return buf.getvalue()
