# GST COPILOT 2.0 — FINAL PRE-COMMIT REVIEW (CORRECTNESS FREEZE)

**Document Version:** 2.1.0 (Correctness Freeze Pass)
**Audit Date:** 2026-11-01
**Status:** UNCOMMITTED WORKING TREE REVIEW
**Branch:** `main` (Ahead of `origin/main` by 5 local commits)
**Test Suite:** 337 passed, 8 deselected (PostgreSQL integration), 0 failed in 22.34s
**Static Analysis:** MyPy (0 issues across 62 source files), Ruff (All checks passed)

---

## 1. Audit Methodology & Verification Classifications

Every finding and capability in this review is classified under one of five strict evidence-based categories:

| Classification | Meaning | Evidence Standard |
| :--- | :--- | :--- |
| **`VERIFIED`** | Implemented in codebase and proven by automated tests. | Automated deterministic test passing in pytest with exact assertions. |
| **`FIXED`** | Defect or statutory discrepancy corrected during this review. | Code diff + accompanying regression test proving resolution. |
| **`PARTIALLY VERIFIED`** | Code paths verified, but dependent on external infrastructure. | Application code tested; infrastructure prerequisite documented. |
| **`NOT VERIFIED`** | Architectural roadmap capability not present in active code. | Confirmed absent from current DB schema and API endpoints. |
| **`REQUIRES GST REVIEW`**| Statutory interpretation subject to conflicting circular notes. | Statutory ambiguity documented with recommended conservative stance. |

---

## 2. GSTR-3B Statutory Scenario Verification Matrix

All statutory scenarios under **CBIC Circular No. 170/02/2022-GST** (dated 06.07.2022) and the **GSTN Advisory on Form GSTR-3B Table 4 Changes** were audited against `gst_copilot.recon.gstr3b.compile_table4`.

### A. Core Reconciliation & Statutory Availment Scenarios

| # | Scenario Name | Source Invoice Facts | Statutory Provision | Table 4 Impact | Expected (Rs) | Actual (Rs) | Test Proving Result | Status |
| :-: | :--- | :--- | :--- | :--- | :-: | :-: | :--- | :-: |
| **1** | **Eligible Matched Invoice** | Books: Rs 100k (IGST 18k)<br>2B: Rs 100k (IGST 18k)<br>Match status: `matched` | Section 16(1), 16(2)(aa), 16(2)(c) CGST Act | 4(A)(5) += 18k<br>4(B) = 0<br>4(C) Net = 18k<br>4(D) = 0 | 4(A)(5): 18,000<br>4(C): 18,000 | 4(A)(5): 18,000<br>4(C): 18,000 | `tests/test_gstr3b_scenarios.py::<br>test_scenario_01_eligible_matched` | **`VERIFIED`** |
| **2** | **Section 17(5) Blocked ITC** | Books: Rs 50k (IGST 9k)<br>2B: Rs 50k (IGST 9k)<br>`blocked_section="17(5)"` | Section 17(5) CGST Act;<br>Circular 170 Para 4.3(B) | 4(A)(5) += 9k (gross)<br>4(B)(1) += 9k (perm)<br>4(C) Net = 0<br>4(D) = 0 | 4(A)(5): 9,000<br>4(B)(1): 9,000<br>4(C): 0.00 | 4(A)(5): 9,000<br>4(B)(1): 9,000<br>4(C): 0.00 | `tests/test_gstr3b_scenarios.py::<br>test_scenario_02_section_17_5_blocked` | **`VERIFIED`** |
| **3** | **Rule 37 180-Day Reversal** | Books: Rs 40k (IGST 7.2k)<br>2B: Rs 40k (IGST 7.2k)<br>`reversal_rule="37"` | Proviso 2 to s.16(2);<br>Rule 37; Circular 170 Para 4.3(D) | 4(A)(5) += 7.2k<br>4(B)(2) += 7.2k (temp)<br>4(C) Net = 0<br>4(D) = 0 | 4(A)(5): 7,200<br>4(B)(2): 7,200<br>4(C): 0.00 | 4(A)(5): 7,200<br>4(B)(2): 7,200<br>4(C): 0.00 | `tests/test_gstr3b_scenarios.py::<br>test_scenario_03_rule_37_180_day_reversal` | **`VERIFIED`** |
| **4** | **Reclaim of Rule 37 Reversal** | Books: Rs 40k (IGST 7.2k)<br>2B: None (claimed prior)<br>`reclaim="true"` | Proviso to s.16(2);<br>Rule 37(1); Circular 170 Para 4.3(E) | 4(A)(5) += 7.2k<br>4(B) = 0<br>4(C) Net = 7.2k<br>4(D)(1) += 7.2k | 4(A)(5): 7,200<br>4(C): 7,200<br>4(D)(1): 7,200 | 4(A)(5): 7,200<br>4(C): 7,200<br>4(D)(1): 7,200 | `tests/test_gstr3b_scenarios.py::<br>test_scenario_04_rule_37_reclaim` | **`FIXED`** / **`VERIFIED`** |
| **5** | **Invoice Not Received (In-Transit)** | Books: Not recorded<br>2B: Rs 25k (IGST 4.5k)<br>Label: `missing_in_books` | Section 16(2)(b) CGST Act;<br>Circular 170 Para 4.3(C) | 4(A)(5) += 4.5k (auto)<br>4(B)(2) += 4.5k (temp)<br>4(C) Net = 0<br>4(D) = 0 | 4(A)(5): 4,500<br>4(B)(2): 4,500<br>4(C): 0.00 | 4(A)(5): 4,500<br>4(B)(2): 4,500<br>4(C): 0.00 | `tests/test_gstr3b_scenarios.py::<br>test_scenario_05_invoice_not_received_in_transit` | **`VERIFIED`** |
| **6** | **Invoice Missing from GSTR-2B** | Books: Rs 30k (IGST 5.4k)<br>2B: Supplier not filed<br>Label: `missing_in_2b` | Section 16(2)(aa) CGST Act;<br>Rule 36(4) CGST Rules | Strictly excluded from Table 4 for current tax period | All Table 4 rows: 0.00 | All Table 4 rows: 0.00 | `tests/test_gstr3b_scenarios.py::<br>test_scenario_06_invoice_missing_from_gstr2b` | **`VERIFIED`** |
| **7** | **Section 16(4) Time-Barred ITC** | Books: Rs 60k (IGST 10.8k)<br>2B: `itc_available=False`<br>Label: `itc_unavailable` | Section 16(4) CGST Act;<br>Circular 170 Para 4.3(A) & (F) | Excluded from 4(A)<br>4(B) = 0<br>4(C) = 0<br>4(D)(2) += 10.8k | 4(A)(5): 0.00<br>4(C): 0.00<br>4(D)(2): 10,800 | 4(A)(5): 0.00<br>4(C): 0.00<br>4(D)(2): 10,800 | `tests/test_gstr3b_scenarios.py::<br>test_scenario_07_section_16_4_time_barred` | **`VERIFIED`** |
| **8** | **Place of Supply Restriction** | Books: Karnataka hotel<br>2B: CGST 1.8k + SGST 1.8k<br>`itc_available=False` | Section 12(3) IGST Act;<br>Circular 170 Para 4.3(F) | Excluded from 4(A)<br>4(B) = 0<br>4(C) = 0<br>4(D)(2) += 3.6k | 4(A)(5): 0.00<br>4(C): 0.00<br>4(D)(2): 3,600 | 4(A)(5): 0.00<br>4(C): 0.00<br>4(D)(2): 3,600 | `tests/test_gstr3b_scenarios.py::<br>test_scenario_08_place_of_supply_restriction` | **`VERIFIED`** |

---

### B. Tax-Head Mismatch Dissection (Correctness Freeze Pass)

The compiler has been corrected to **eliminate premature automatic 4(B)(2) reversals** for tax-head mismatches without a verified statutory basis.

| # | Scenario Name | Facts & Classification | Statutory Ground | Table 4 Impact | Expected (Rs) | Actual (Rs) | Test Proving Result | Status |
| :-: | :--- | :--- | :--- | :--- | :-: | :-: | :--- | :-: |
| **9A** | **Supplier Amendment Pending (Default)** | Books: IGST 1,800<br>2B: CGST 900 + SGST 900<br>Mismatch under assessment | Section 37 / Section 77;<br>Supplier must amend GSTR-1 | Held in `pending_review`.<br>NOT claimed in 4(A)(5).<br>NOT reversed in 4(B)(2). | 4(A)(5): 0.00<br>4(B)(2): 0.00<br>Review: 1,800 | 4(A)(5): 0.00<br>4(B)(2): 0.00<br>Review: 1,800 | `tests/test_gstr3b_scenarios.py::<br>test_scenario_09a_tax_type_supplier_amendment_pending_review` | **`FIXED`** / **`VERIFIED`** |
| **9B** | **PoS Ineligibility Restriction** | Books: Recipient state A<br>2B: CGST 900 + SGST 900 state B<br>`tax_head_reason="pos_restriction"` | Section 12(3) IGST Act;<br>Circular 170 Para 4.3(F) | Excluded from 4(A).<br>Reported in Table 4(D)(2).<br>4(C) Net = 0. | 4(A)(5): 0.00<br>4(D)(2): 1,800<br>4(C): 0.00 | 4(A)(5): 0.00<br>4(D)(2): 1,800<br>4(C): 0.00 | `tests/test_gstr3b_scenarios.py::<br>test_scenario_09b_tax_type_pos_ineligible_reported_in_4d2` | **`FIXED`** / **`VERIFIED`** |
| **9C** | **Section 77 Reversal Elected** | Books: IGST 1,800<br>2B: CGST 900 + SGST 900<br>`tax_head_action="reverse_4b2"` | Section 77 CGST Act;<br>Taxpayer elects portal reversal | 4(A)(5) += 1,800<br>4(B)(2) += 1,800<br>4(C) Net = 0<br>`pending_review` += 1,800 | 4(A)(5): 1,800<br>4(B)(2): 1,800<br>Review: 1,800 | 4(A)(5): 1,800<br>4(B)(2): 1,800<br>Review: 1,800 | `tests/test_gstr3b_scenarios.py::<br>test_scenario_09c_tax_type_section_77_reversal_elected` | **`FIXED`** / **`VERIFIED`** |

---

### C. Credit Notes & Partial Payment Scenarios

| # | Scenario Name | Facts & Classification | Statutory Ground | Table 4 Impact | Expected (Rs) | Actual (Rs) | Test Proving Result | Status |
| :-: | :--- | :--- | :--- | :--- | :-: | :-: | :--- | :-: |
| **10A**| **Credit Note Netting** | Gross IGST: 18,000<br>Credit Note: -3,600 | Section 34(1) CGST Act;<br>Circular 170 Para 4.2 | 4(A)(5) directly nets<br>credit notes against gross | 4(A)(5): 14,400<br>4(C): 14,400 | 4(A)(5): 14,400<br>4(C): 14,400 | `tests/test_gstr3b_scenarios.py::<br>test_scenario_10_credit_note_and_partial_payment` | **`VERIFIED`** |
| **10B**| **Partial Payment Reversal** | Tax: 9,000<br>50% unpaid after 180 days<br>`reversal_amount="4500.00"` | Second proviso to s.16(2);<br>Rule 37 proportionate formula | 4(A)(5) += 9,000<br>4(B)(2) += 4,500 (unpaid)<br>4(C) Net = 4,500 (paid) | 4(A)(5): 9,000<br>4(B)(2): 4,500<br>4(C): 4,500 | 4(A)(5): 9,000<br>4(B)(2): 4,500<br>4(C): 4,500 | `tests/test_financial_arithmetic.py::<br>test_proportionate_rule_37_formula_precision` | **`REQUIRES GST REVIEW`** |

---

### D. Disputed Invoice Dissection (Correctness Freeze Pass)

An internal `disputed` flag **no longer triggers an automatic statutory 4(B)(2) reversal**. The compiler enforces distinct review states based on verifiable legal and commercial facts.

| # | Dispute Scenario | Specific Facts | Statutory / Business Ground | Compiler Action | Table 4 Impact | Test Proving Result | Status |
| :-: | :--- | :--- | :--- | :--- | :--- | :--- | :---: |
| **11A**| **Buyer Commercial Dispute** | Pricing, rate, or discount disputed with vendor (`commercial_dispute`) | Commercial dispute has no statutory 4(B)(2) reversal line | Held in `pending_review`.<br>NOT claimed in 4(A)(5).<br>NOT reversed in 4(B)(2). | 4(A)(5): 0.00<br>4(B)(2): 0.00<br>Review: 14,400 | `tests/test_gstr3b_scenarios.py::<br>test_scenario_11a_buyer_commercial_dispute_pending_review` | **`FIXED`** / **`VERIFIED`** |
| **11B**| **Goods Not Received** | Goods in transit / physical delivery missing (`goods_not_received`) | Section 16(2)(b) statutory condition failed | Circular 170 Para 4.3(C):<br>Auto-populates 4(A)(5).<br>Reversed in 4(B)(2). | 4(A)(5): 14,400<br>4(B)(2): 14,400<br>4(C): 0.00 | `tests/test_gstr3b_scenarios.py::<br>test_scenario_11b_dispute_goods_not_received_statutory_reversal` | **`FIXED`** / **`VERIFIED`** |
| **11C**| **Supplier Discrepancy** | Supplier reported incorrect invoice number / duplicate filing | Defective document requires supplier amendment | Held in `pending_review`.<br>Action: Supplier credit note or GSTR-1 amendment. | 4(A)(5): 0.00<br>4(B)(2): 0.00<br>Review: 14,400 | `tests/test_gstr3b_scenarios.py::<br>test_scenario_11c_supplier_filing_discrepancy_pending_review` | **`FIXED`** / **`VERIFIED`** |
| **11D**| **Manual Verification Required** | High-value invoice flagged for internal tax audit | Prudent financial control before claiming return | Held in `pending_review`.<br>Table 4 untouched until audit approval. | 4(A)(5): 0.00<br>4(B)(2): 0.00<br>Review: 90,000 | `tests/test_gstr3b_scenarios.py::<br>test_scenario_11d_manual_verification_required` | **`FIXED`** / **`VERIFIED`** |
| **11E**| **Dispute Reversal Elected** | Taxpayer explicitly elects 4(B)(2) reversal (`statutory_treatment="reverse_4b2"`) | Taxpayer administrative protection pending litigation | Gross in 4(A)(5).<br>Temporary reversal in 4(B)(2).<br>Flagged in `pending_review`. | 4(A)(5): 14,400<br>4(B)(2): 14,400<br>Review: 14,400 | `tests/test_gstr3b_scenarios.py::<br>test_scenario_11e_dispute_taxpayer_reversal_elected` | **`FIXED`** / **`VERIFIED`** |

---

## 3. Calculation-Level Traceability Audit

Every rupee compiled into Form GSTR-3B Table 4 is strictly traceable back to specific source invoice row IDs, tax periods, and calculations:

```python
# Traceability structure in Table4Row:
@dataclass(frozen=True)
class Table4Row:
    row_key: str  # e.g. "4(A)(5)", "4(B)(2)", "REVIEW"
    description: str  # Statutory description
    tax: TaxBreakdown  # Decimal arithmetic breakdown (IGST, CGST, SGST, Cess)
    invoice_count: int  # Number of source invoices
    invoice_refs: list[str]  # ["R0001:B0001", "B0005", ...]
```

- **All Other ITC (`4(A)(5)`):** Traceable to matched inward invoices and GSTR-2B row IDs (`a5_refs`).
- **Permanent Reversals (`4(B)(1)`):** Traceable to Section 17(5) blocked invoices (`b1_refs`).
- **Temporary Reversals (`4(B)(2)`):** Traceable to in-transit goods, Rule 37 reversals, and elected reversals (`b2_refs`).
- **Net ITC Available (`4(C)`):** Deterministically computed as:
  $$\text{Net ITC}_{4(C)} = \text{Gross ITC}_{4(A)} - \left(\text{Permanent Reversals}_{4(B)(1)} + \text{Temporary Reversals}_{4(B)(2)}\right)$$
- **Reclaimed ITC (`4(D)(1)`):** Traceable to reclaims of prior Rule 37 reversals upon vendor payment (`d1_refs`).
- **Ineligible ITC (`4(D)(2)`):** Traceable to Section 16(4) time-barred and Place of Supply restricted items (`d2_refs`).
- **Exceptions Pending Review (`pending_review`):** Traceable to commercial disputes, wrong tax heads, and supplier discrepancies (`rev_refs`).

---

## 4. Tenant Isolation Architectural Status

### Status: `NOT VERIFIED (SEPARATE FUTURE ARCHITECTURE MILESTONE — PHASE 2)`

- **Codebase Reality:** The active codebase (Milestone M0–M4) implements a **stateless, in-memory reconciliation engine**.
- **Database Schema:** PostgreSQL models (`src/gst_copilot/db/models.py`) contain only public legal documents (`Document`, `Chunk`) and query telemetry (`AskLog`). No tables for `organizations`, `tenants`, `users`, or `invoices` exist in current Alembic migrations.
- **Audited Tests (`tests/test_tenant_isolation.py`):**
  - Confirms pure in-process memory isolation between sequential/concurrent requests.
  - Confirms rejection of `X-Tenant-ID` headers against nonexistent persistent routes (HTTP 404).
- **Milestone Reclassification:**
  > [!IMPORTANT]
  > Database-level multi-tenancy, Row-Level Security (RLS), and organization authentication are **NOT IMPLEMENTED in Milestone M0–M4**. They are formally scheduled as **Phase 2 of the Enterprise Roadmap**.

---

## 5. Privacy Verification: Application vs Deployment Boundary

| Boundary | Behavior / Mechanism | Audit Finding | Status |
| :--- | :--- | :--- | :--- |
| **Application** | 5MB Upload Cap | Uploads > 5MB rejected with HTTP 413 without memory exhaustion. | **`VERIFIED`** (`test_oversized_upload_rejected`) |
| **Application** | Binary File Rejection | Non-UTF8 files rejected with HTTP 422. | **`VERIFIED`** (`test_non_utf8_binary_rejected`) |
| **Application** | Zero Raw PII Logging | Logs contain only row counts and rule IDs; zero vendor names, invoice numbers, or PANs. | **`VERIFIED`** (`test_zero_raw_invoice_logging`) |
| **Application** | In-Memory PDF Extraction | PDF parsing uses `io.BytesIO` in RAM; no files written to disk. | **`VERIFIED`** (`src/gst_copilot/invoice/extract.py`) |
| **Deployment** | `tmpfs` RAM Mount | Starlette `SpooledTemporaryFile` buffers > 1MB write to `/tmp`. Requires host `--tmpfs /tmp` RAM mount. | **`NOT YET TESTED (INFRASTRUCTURE REQUIREMENT)`** |
| **Deployment** | Proxy Buffering | Reverse proxy (Nginx/Envoy) must configure `client_body_buffer_size 10m` to prevent disk buffering. | **`NOT YET TESTED (INFRASTRUCTURE REQUIREMENT)`** |
| **Deployment** | Crash Dump Shielding | Host OS must disable core dumps (`ulimit -c 0`) to prevent RAM state dumping on segmentation fault. | **`NOT YET TESTED (INFRASTRUCTURE REQUIREMENT)`** |

---

## 6. Decimal Arithmetic Verification

The financial arithmetic test suite ([`tests/test_financial_arithmetic.py`](file:///c:/Users/Bhavani/GST/gst-copilot-m0/gst-copilot/tests/test_financial_arithmetic.py)) was expanded to 8 independent calculation cases:

1. **IEEE-754 Float Drift vs Decimal:** Proves binary representation error (`0.1 + 0.1 + 0.1 != 0.3`) vs exact Decimal arithmetic (`test_float_drift_vs_decimal_exactness`).
2. **Standard Commercial Rounding:** Proves `ROUND_HALF_UP` 2-decimal quantization (`test_quantization_round_half_up_boundary`).
3. **Segregated Tax Heads:** Proves strict independence across IGST, CGST, SGST, and Cess (`test_tax_breakdown_independent_heads`).
4. **Credit Note Netting:** Proves negative tax amounts cleanly reduce gross totals (`test_credit_note_negative_values`).
5. **Golden Financial Vector Batch:** Proves exact reconciliation across multi-tax batches (`test_golden_financial_vector_comparison`).
6. **Rule 37 Proportionate Formula:** Proves fractional calculation:
   $$\text{Reversal} = \text{Total Tax} \times \frac{\text{Unpaid Amount}}{\text{Total Invoice Value}} = 18,000 \times \frac{47,200}{118,000} = 7,200.00$$
   tested in `test_proportionate_rule_37_formula_precision`.
7. **Sub-Paise Cumulative Drift Elimination:** Proves summing 1,000 quantized sub-paise lines avoids drift (`test_sub_paise_cumulative_exactness`).
8. **Complex Debit/Credit Note Netting:** Proves algebraic netting across upward debit notes and downward credit notes (`test_complex_credit_debit_note_batch`).

---

## 7. Repository Integrity & Quality Gate Results

### Full Pytest Run Summary

```
================ 337 passed, 8 deselected, 1 warning in 22.34s ================
```

- **Passing Tests:** 337 passed (+9 new tests added during this freeze pass; up from 328).
- **Deselected Tests:** 8 deselected (`-m 'not integration'` requiring live PostgreSQL container in `test_integration_rag.py`).
- **Failed Tests:** 0.
- **Weakened / Removed Tests:** None.
- **Static Analysis (MyPy):** `Success: no issues found in 62 source files`.
- **Linter & Formatter (Ruff):** `All checks passed!` across 147 files.

### Uncommitted Working Tree State

```
On branch main
Your branch is ahead of 'origin/main' by 5 commits.

Changes not staged for commit:
    modified:   src/gst_copilot/api/reconcile.py
    modified:   src/gst_copilot/recon/gstin.py
    modified:   src/gst_copilot/recon/gstr3b.py
    modified:   src/gst_copilot/ui/app.js
    modified:   src/gst_copilot/ui/index.html
    modified:   tests/test_gstr3b_draft.py

Untracked files:
    GST_COPILOT_P0_CORRECTION_REPORT.md
    GST_COPILOT_PRE_COMMIT_REVIEW.md
    tests/test_financial_arithmetic.py
    tests/test_gstin_provenance.py
    tests/test_gstr3b_scenarios.py
    tests/test_tenant_isolation.py
    tests/test_tenant_privacy.py
```

---

## 8. Summary of Corrections Made in Freeze Pass

1. **Disputed Invoices:** Eliminated automatic 4(B)(2) reversals on internal `disputed` flags. Commercial disputes, supplier discrepancies, and manual verification items are held in `pending_review` without affecting Table 4 net credit. Only verified statutory conditions (e.g. s.16(2)(b) goods not received) or explicit taxpayer reversal elections generate return lines.
2. **Tax-Head Mismatches:** Eliminated automatic 4(B)(2) reversals for head mismatches. Default head mismatches requiring supplier GSTR-1 amendment are held in `pending_review`. Place of supply restrictions are mapped to Table 4(D)(2).
3. **Decimal Calculations:** Added tests for Rule 37 proportionate fractional reversals, sub-paise line summing, and debit/credit note netting.
4. **Multi-Tenancy & Infrastructure Boundaries:** Reclassified persistent database-level isolation as a Phase 2 roadmap milestone, and documented that infrastructure zero-persistence requires host environment testing.
5. **Zero Emojis & Clean Typography:** All artifacts and reports maintain clean technical typography.

---

## 9. Release Blocker Correction Pass Addendum

1. **Hardcoded Test Metric Badges Removed:** Removed `295 TESTS PASSING` and replaced `PASSING (295 TESTS)` with `CURATED BENCHMARK` in `src/gst_copilot/ui/index.html`. Removed hardcoded count in `src/gst_copilot/ui/app.js`. No invented or static test counts are displayed.
2. **GSTR-3B Table 4 Product Scope Clarified:** Defined return output strictly as "GSTR-3B Table 4 (Eligible ITC) Draft" across UI, endpoint responses, and domain models. Explicitly documented that Table 3.1 (Outward supplies), Table 3.2 (Inter-state supplies to unregistered), Table 4(A)(3) (RCM), and Table 5.1 (Interest & Late Fee) are outside current implemented scope.
3. **Rule 37 & Section 50 Interest Legal Boundary:** Preserved Decimal calculations while documenting that Section 50 interest under Rule 88B(3) is declared in Table 5.1 (not Table 4) and depends on electronic credit ledger balance history and interest start date interpretation, which requires determination by a qualified GST professional.
4. **Table 4(A)(5) Portal Discrepancy Guidance:** Added prominent UI advisory banner explaining why software Table 4(A)(5) may be lower than GST Portal auto-population (conservative withholding of disputed or unverified head items into `pending_review`). Clarified that portal warnings are advisories, not evidence of statutory error, and items cannot be moved into claimable ITC without factual basis.
5. **Upload Privacy & Spooling Disclosure:** Documented in both UI and `_read` API handler that Starlette `UploadFile` utilizes Python's `SpooledTemporaryFile(max_size=1024*1024)`. Files > 1MB spool to OS temporary storage (`/tmp`), requiring a RAM-backed tmpfs mount and proxy buffer tuning to achieve true zero disk persistence in production.

**Strict Boundary Adherence & Recommendation:**
HOLD — do not stage or commit yet. The codebase remains frozen in an uncommitted state awaiting user instruction.
