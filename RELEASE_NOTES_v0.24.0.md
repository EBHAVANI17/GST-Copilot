# Release Notes: GST Copilot v0.24.0

**Release Date:** 24 November 2026
**Status:** Production Ready
**Distribution Packages:**
- `dist/gst_copilot-0.24.0-py3-none-any.whl` (357 KB)
- `dist/gst_copilot-0.24.0.tar.gz` (405 KB)

---

## 1. Executive Summary

GST Copilot v0.24.0 is a milestone enterprise release delivering end-to-end statutory reconciliation, cross-tax intelligence (GST + Income Tax TDS/TCS), audit-grade legal notices, and an executive FinTech UI/UX with client-side cryptographic and seal authentication.

This version unites the indirect tax reconciliation engine with direct tax statutory checks (TDS under Section 194Q and AIS/Form 26AS cross-recon for Form 3CD Clause 44 compliance), packaged with an in-app document preview lightbox and high-fidelity print-to-PDF generation.

---

## 2. Key Modules & Capabilities

### A. Statutory GSTR-2B vs. Books Reconciliation
- **Deterministic 4-Tier Matching Engine:** Exact matching, normalized invoice number matching, fuzzy character distance, and multi-invoice aggregation.
- **Table 4 GSTR-3B Auto-Computation:** Computes Table 4(A)(5) All Other ITC, Table 4(B)(1) Ineligible/Blocked reversals under Rule 38, 42, 43 and Section 17(5), Table 4(B)(2) Temporary reversals, and Net ITC 4(C).
- **Statutory Cutoff Tracking:** Exact evaluation of Section 16(4) time-limits (30th November following the end of the financial year).

### B. Direct Tax & Cross-Reconciliation Intelligence
- **TDS Section 194Q Inward Purchase Compliance:**
  - Analyzes inward purchases per vendor exceeding the ₹50,00,000 threshold for buyers with prior FY turnover > ₹10 Cr.
  - Automatically calculates 0.1% mandatory TDS withholding liability on excess amounts.
- **AIS & Form 26AS Cross-Reconciliation (Form 3CD Clause 44):**
  - Cross-reconciles PAN-level inward supplies against Income Tax Annual Information Statement (AIS) and Form 26AS Part G/A.
  - Generates discrepancy flags for tax audit reporting under Tax Audit Clause 44.

### C. Statutory Vendor Demand Notice Engine & Letterhead
- **Automated Intimation / Demand Notices:**
  - Groups discrepancies by vendor GSTIN.
  - Formulates statutory citations: Section 16(2)(aa) [furnishing in GSTR-1], Section 16(4) [ITC expiry cutoff], Section 155 [burden of proof on recipient], and Section 50 [18% p.a. interest].
  - Includes a mandatory 7-day rectification notice and commercial payment withholding recovery clause.
- **In-App Document Preview Modal (Lightbox):**
  - Native in-page preview modal replacing external browser tabs.
  - High-resolution A4 document layout with isolated CSS typography.
  - Single consolidated "Print / Save as PDF" action bar.
- **Client-Side Signature & Corporate Seal Authentication:**
  - Secure in-browser upload of Authorized Signatory signature and company stamp/seal.
  - Persisted in browser `localStorage` and automatically embedded onto the letterhead.

### D. Executive UI/UX Design System
- **Emerald Green & Slate Architecture:** Built with modern CSS custom properties (`--primary: #059669`, `--primary-light: #10b981`, `--surface-card: #ffffff`, `--text-main: #0f172a`).
- **Typography & Tabular Numerals:** Font styling using `Plus Jakarta Sans` with `JetBrains Mono` for tabular figures (`font-variant-numeric: tabular-nums`).
- **Non-Intrusive Precision Cursor:** Custom dot cursor that automatically conceals and scales to zero over tables, text inputs, and numeric grids to ensure uninterrupted data review.
- **Zero-Emoji Cleanliness:** Complies strictly with enterprise typography standards and automated UI asset validation.

---

## 3. Quality & Assurance Metrics

| Test Suite / Metric | Result | Benchmark |
| :--- | :--- | :--- |
| **Total Test Suite** | **671 Passed, 0 Failed, 9 Deselected** | 100% Pass Rate |
| **Ruff Linter** | **Clean (0 errors, 0 warnings)** | Line length $\le$ 100 chars |
| **Frozen Spec SHA-256** | `56F2B858...FA7F` | Exact match |
| **Live Server Health** | `{"status": "ok", "version": "0.24.0"}` | HTTP 200 OK |
| **Live UI Pages** | `/`, `/ui`, `/login`, `/register` | HTTP 200 OK |
| **Notice Generation** | Multi-vendor A4 PDF letterhead | HTTP 200 OK |

---

## 4. Installation & Deployment

### Editable Development Installation
```bash
git checkout main
pip install -e .
```

### Wheel Installation
```bash
pip install dist/gst_copilot-0.24.0-py3-none-any.whl
```

### Starting the Production Service
```bash
uvicorn gst_copilot.api.main:create_app --factory --host 0.0.0.0 --port 8000
```
