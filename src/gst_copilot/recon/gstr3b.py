"""Draft GSTR-3B Table 4 (Eligible ITC) Return Preparation (Milestone M4b, ADR 0027).

Compiles statutory Form GSTR-3B Table 4 (Eligible ITC) directly from the
reconciliation between the purchase register and GSTR-2B. The Table 4 row
mapping follows:
- CBIC Circular No. 170/02/2022-GST (dated 06.07.2022)
- GSTN Advisory on Table 4 Changes (dated 02.09.2022 / Notification No. 14/2022-CT)

Every rupee in Table 4 is traceable to specific invoice row IDs. Following the
circular's row mapping is not the same as a compliant return: see the statutory
scope exclusions below.

INPUT CONTRACT:
The annotation-driven branches read Invoice.extra keys such as blocked_section /
blocked, reversal_rule / reversal_amount, reclaim / reclaim_rule, disputed /
dispute_status / dispute_reason, statutory_treatment, tax_head_reason /
tax_head_action, pos_restricted, itc_restricted and the annual-return fields.
recon.csvio.parse_invoices populates Invoice.extra from validated optional CSV
columns (recon.annotations.SPEC), so these branches are reachable from POST
/reconcile and the CLI. Annotations absent from a file are absent from the model:
the engine then treats the row as an ordinary inward supply, which is why the
API exposes claim_date and reports section 16(4) as not evaluated when it cannot
be determined. Unsupported statutory-looking columns are rejected rather than
ignored; other unused columns are disclosed in ReconcileResponse.ignored_columns.

STATUTORY SCOPE & LIMITATIONS:
- Implemented Scope: Table 4 (Eligible ITC) draft compilation only.
- Outside Implemented Scope: Table 3.1 (Outward and reverse charge supplies),
  Table 3.2 (Inter-state supplies to unregistered/composition/UIN persons),
  Table 4(A)(3) (Inward supplies liable to reverse charge), and Table 5.1 (Interest
  and late fee under Section 50 / Rule 88B).
- Table4Row.tax is exact to paise for invoice-level traceability;
  Table4Row.rounded_tax is the section 170 nearest-rupee presentation of the same
  aggregate, each head rounded separately via recon.rounding.to_rupees. 4(C) is
  derived from the rounded 4(A) and 4(B) figures, as the form requires.
- Cess is an optional input column and flows through every head and every row.
- Section 16(4) is evaluated only when a claim date is supplied. The FY 2017-18
  proviso is not implemented and is reported as LEGAL_VERIFICATION_PENDING; see
  recon.eligibility. No statutory exception is assumed.
- This produces a draft aid for review by a qualified GST professional. It is
  not a filed return, not a certification of statutory correctness, and contains
  no human approval workflow.
"""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from gst_copilot.recon.eligibility import Restriction, section_16_4
from gst_copilot.recon.matcher import Result
from gst_copilot.recon.models import ZERO, Invoice
from gst_copilot.recon.rounding import to_paise, to_rupees


def _tax_of(inv: Invoice) -> "TaxBreakdown":
    """All four heads. Cess must not be dropped when an invoice carries it."""
    return TaxBreakdown(inv.igst, inv.cgst, inv.sgst, inv.cess)


def _allocate_reversal(inv: Invoice, amount: Decimal) -> "TaxBreakdown":
    """Split a proportionate rule 37 reversal across the heads that carry tax.

    Each head takes its share of the invoice's total tax. Every share is
    quantized to paise and the rounding residual is put on the largest head, so
    the four heads always sum back to `amount` exactly. Dividing by two without
    quantizing produced sub-paise values such as 50.005 that no return can carry.
    """
    heads = [inv.igst, inv.cgst, inv.sgst, inv.cess]
    total = sum(heads, ZERO)
    if total <= ZERO:
        return TaxBreakdown()
    shares = [to_paise(amount * h / total) for h in heads]
    residual = amount - sum(shares, ZERO)
    if residual:
        biggest = max(range(4), key=lambda i: heads[i])
        shares[biggest] += residual
    return TaxBreakdown(*shares)


@dataclass(frozen=True)
class TaxBreakdown:
    igst: Decimal = ZERO
    cgst: Decimal = ZERO
    sgst: Decimal = ZERO
    cess: Decimal = ZERO

    @property
    def total(self) -> Decimal:
        return self.igst + self.cgst + self.sgst + self.cess

    def __add__(self, other: "TaxBreakdown") -> "TaxBreakdown":
        return TaxBreakdown(
            igst=self.igst + other.igst,
            cgst=self.cgst + other.cgst,
            sgst=self.sgst + other.sgst,
            cess=self.cess + other.cess,
        )

    def __sub__(self, other: "TaxBreakdown") -> "TaxBreakdown":
        return TaxBreakdown(
            igst=self.igst - other.igst,
            cgst=self.cgst - other.cgst,
            sgst=self.sgst - other.sgst,
            cess=self.cess - other.cess,
        )


@dataclass(frozen=True)
class Table4Row:
    row_key: str
    description: str
    tax: TaxBreakdown
    invoice_count: int
    invoice_refs: list[str] = field(default_factory=list)
    # Section 170 return presentation: each head rounded to the nearest rupee.
    # `tax` stays exact to paise so invoice-level traceability is preserved.
    rounded_tax: TaxBreakdown = field(default_factory=TaxBreakdown)


@dataclass(frozen=True)
class DraftTable4:
    a5_all_other_itc: Table4Row
    b1_permanent_reversals: Table4Row
    b2_temporary_reversals: Table4Row
    c_net_itc: Table4Row
    d1_reclaimed: Table4Row
    d2_ineligible: Table4Row
    a1_import_goods: Table4Row | None = None
    a2_import_sez: Table4Row | None = None
    a4_isd_credit: Table4Row | None = None
    pending_review: Table4Row = field(
        default_factory=lambda: Table4Row(
            "REVIEW", "Exceptions requiring tax professional assessment", TaxBreakdown(), 0
        )
    )
    disclaimer: str = (
        "Draft GSTR-3B Table 4 (Eligible ITC) return preparation aid, not tax advice. "
        "Traceable to input invoices. Table 3.1, Table 4 RCM, and Table 5.1 interest "
        "are outside current implemented scope."
    )
    restrictions: list[Restriction] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def _rounded(tax: TaxBreakdown) -> TaxBreakdown:
    """Section 170 at the return-value boundary: each declared head separately."""
    return TaxBreakdown(
        to_rupees(tax.igst), to_rupees(tax.cgst), to_rupees(tax.sgst), to_rupees(tax.cess)
    )


def compile_table4(
    books: list[Invoice],
    twob: list[Invoice],
    results: list[Result],
    claim_date: date | None = None,
) -> DraftTable4:
    """Compile Form GSTR-3B Table 4 from reconciliation results.

    claim_date is the date credit is taken (the return is furnished). It is
    required to evaluate the section 16(4) time limit; without it that condition
    is reported as not evaluated rather than assumed satisfied.
    """
    by_books = {inv.row_id: inv for inv in books}
    by_twob = {inv.row_id: inv for inv in twob}

    a1_tax = TaxBreakdown()
    a1_refs: list[str] = []

    a2_tax = TaxBreakdown()
    a2_refs: list[str] = []

    a4_tax = TaxBreakdown()
    a4_refs: list[str] = []

    a5_tax = TaxBreakdown()
    a5_refs: list[str] = []

    b1_tax = TaxBreakdown()
    b1_refs: list[str] = []

    b2_tax = TaxBreakdown()
    b2_refs: list[str] = []

    d1_tax = TaxBreakdown()
    d1_refs: list[str] = []

    d2_tax = TaxBreakdown()
    d2_refs: list[str] = []

    rev_tax = TaxBreakdown()
    rev_refs: list[str] = []

    restrictions: list[Restriction] = []
    unevaluated: list[str] = []

    def _add_to_4a(sec: str, t: TaxBreakdown, ref: str) -> None:
        nonlocal a1_tax, a2_tax, a4_tax, a5_tax, a1_refs, a2_refs, a4_refs, a5_refs
        if sec == "IMPG":
            a1_tax += t
            if ref:
                a1_refs.append(ref)
        elif sec == "IMPGSEZ":
            a2_tax += t
            if ref:
                a2_refs.append(ref)
        elif sec == "ISD":
            a4_tax += t
            if ref:
                a4_refs.append(ref)
        else:
            a5_tax += t
            if ref:
                a5_refs.append(ref)

    for r in results:
        # 0. Section 16 conditions that bar credit outright, checked before any
        # classification so a barred amount can never reach 4(A)(5).
        subject = by_books.get(r.books_id or "") or by_twob.get(r.gstr2b_id or "")
        if subject is not None:
            ref0 = r.books_id or r.gstr2b_id or subject.row_id
            g_for_restriction = by_twob.get(r.gstr2b_id or "")
            barred: tuple[str, str, str] | None = None
            # s.16(2)(ba): details communicated under s.38 have been restricted.
            if subject.extra.get("itc_restricted") == "true" or (
                g_for_restriction and g_for_restriction.extra.get("itc_restricted") == "true"
            ):
                barred = (
                    "s.16(2)(ba)",
                    "restricted",
                    "ITC details communicated under section 38 have been restricted",
                )
            else:
                filed = subject.extra.get("annual_return_filed_on")
                limit = section_16_4(
                    subject.invoice_date,
                    claim_date,
                    subject.extra.get("annual_return_status"),
                    date.fromisoformat(filed) if filed else None,
                )
                if limit.status == "time_barred":
                    barred = ("s.16(4)", "time_barred", limit.detail)
                elif limit.status == "not_evaluated":
                    unevaluated.append(ref0)
            if barred:
                basis, status, detail = barred
                barred_tax = _tax_of(g_for_restriction or subject)
                d2_tax += barred_tax
                d2_refs.append(ref0)
                restrictions.append(
                    Restriction(
                        row_id=ref0,
                        basis=basis,
                        status=status,  # type: ignore[arg-type]
                        detail=detail,
                        igst=barred_tax.igst,
                        cgst=barred_tax.cgst,
                        sgst=barred_tax.sgst,
                        cess=barred_tax.cess,
                    )
                )
                continue

        # 1. ITC Unavailable: GSTR-2B restricts credit under s.16(4) / PoS.
        # Circular 170 (Para 4.3(A) & (F)): Excluded from 4(A); reported in 4(D)(2).
        if r.label == "itc_unavailable":
            g_inv = by_twob[r.gstr2b_id or ""]
            d2_tax += _tax_of(g_inv)
            if r.gstr2b_id:
                d2_refs.append(r.gstr2b_id)
            continue

        # 2. Missing in GSTR-2B: In books only.
        # Under s.16(2)(aa) & r.36(4), standard inward invoices cannot be claimed in Table 4.
        # However, standalone reclaims (of prior period reversals) or reversals of past periods
        # originating from books are processed under 4(A)(5)+4(D)(1) or 4(B)(2).
        if r.label == "missing_in_2b":
            book_inv = by_books.get(r.books_id or "")
            if book_inv and (
                book_inv.extra.get("reclaim") == "true"
                or book_inv.extra.get("reclaim_rule") == "37"
            ):
                t = _tax_of(book_inv)
                a5_tax += t
                d1_tax += t
                if r.books_id:
                    a5_refs.append(r.books_id)
                    d1_refs.append(r.books_id)
            elif book_inv and book_inv.extra.get("reversal_rule") == "37":
                t = _tax_of(book_inv)
                b2_tax += t
                if r.books_id:
                    b2_refs.append(r.books_id)
            continue

        # 3. Missing in Books: In GSTR-2B, but invoice/goods not yet recorded.
        # Circular 170 (Para 4.3(C) & Annexure Note 3):
        # Gross in 4(A) (segregated by section), temporary reversal in 4(B)(2) when in-transit.
        # If disputed, routed to pending review queue.
        if r.label == "missing_in_books":
            g_inv = by_twob[r.gstr2b_id or ""]
            t = _tax_of(g_inv)
            if g_inv.extra.get("disputed") == "true":
                rev_tax += t
                if r.gstr2b_id:
                    rev_refs.append(r.gstr2b_id)
            else:
                sec = g_inv.extra.get("gstr2b_section", "")
                _add_to_4a(sec, t, r.gstr2b_id or "")
                b2_tax += t
                if r.gstr2b_id:
                    b2_refs.append(r.gstr2b_id)
            continue

        # 4. Period Difference: Reclaim of temporary reversal from earlier periods.
        # Circular 170 (Para 4.3(E) & Annexure Note 4): Avail in 4(A)(5), track in 4(D)(1).
        if r.label == "period_diff":
            inv = by_twob[r.gstr2b_id] if r.gstr2b_id else by_books[r.books_id or ""]
            t = _tax_of(inv)
            sec = inv.extra.get("gstr2b_section", "")
            _add_to_4a(sec, t, r.gstr2b_id or r.books_id or "")
            d1_tax += t
            ref = r.gstr2b_id or r.books_id or ""
            if ref:
                d1_refs.append(ref)
            continue

        # 5. Amount Difference: Tax mismatch between books and 2B.
        # Gross 2B enters 4(A). If 2B > books, reverse the excess in 4(B)(2).
        if r.label == "amount_diff":
            b_inv = by_books[r.books_id or ""]
            g_inv = by_twob[r.gstr2b_id or ""]
            ref = f"{r.books_id}:{r.gstr2b_id}"
            sec = g_inv.extra.get("gstr2b_section", "")
            _add_to_4a(sec, _tax_of(g_inv), ref)

            if g_inv.total_tax > b_inv.total_tax:
                excess_igst = max(ZERO, g_inv.igst - b_inv.igst)
                excess_cgst = max(ZERO, g_inv.cgst - b_inv.cgst)
                excess_sgst = max(ZERO, g_inv.sgst - b_inv.sgst)
                excess_cess = max(ZERO, g_inv.cess - b_inv.cess)
                b2_tax += TaxBreakdown(excess_igst, excess_cgst, excess_sgst, excess_cess)
                b2_refs.append(ref)
            continue

        # 6. Tax Type Mismatch: Conflict in tax heads (Place of Supply vs recipient registration).
        # Section 77 CGST Act / Section 19 IGST Act / Circular 170 (Para 4.3(F)):
        # - Place of supply restriction -> reported in Table 4(D)(2) as ineligible.
        # - Taxpayer elected reversal under s.77 -> reported in 4(A)(5) and reversed in 4(B)(2).
        # - Default (Supplier amendment pending in GSTR-1 / head under assessment):
        #   Held in pending_review. Excluded from automatic return claim or reversal.
        if r.label == "tax_type":
            g_inv = by_twob[r.gstr2b_id or ""]
            book_inv = by_books.get(r.books_id or "")
            t = _tax_of(g_inv)
            ref = f"{r.books_id}:{r.gstr2b_id}"

            # Case A: Explicit Place of Supply restriction (e.g. unregistered state)
            if (
                book_inv
                and book_inv.extra.get("tax_head_reason") in ("pos_restriction", "pos_ineligible")
            ) or (g_inv.extra.get("pos_restricted") == "true"):
                d2_tax += t
                d2_refs.append(ref)
            # Case B: Taxpayer explicitly elected Section 77 reversal
            elif book_inv and book_inv.extra.get("tax_head_action") == "reverse_4b2":
                a5_tax += t
                b2_tax += t
                a5_refs.append(ref)
                b2_refs.append(ref)
                rev_tax += t
                rev_refs.append(ref)
            # Case C: Default head mismatch (supplier amendment pending in GSTR-1 under s.37)
            else:
                rev_tax += t
                rev_refs.append(ref)
            continue

        # 7. Duplicate in Books: Present only once in GSTR-2B.
        # If matched to GSTR-2B, enters 4(A) once. The duplicate in books does not add extra.
        if r.label == "duplicate_in_books":
            if r.gstr2b_id and r.gstr2b_id in by_twob:
                g_inv = by_twob[r.gstr2b_id]
                sec = g_inv.extra.get("gstr2b_section", "")
                _add_to_4a(sec, _tax_of(g_inv), r.gstr2b_id)
            continue

        # 8. Matched, Invoice No Format, Supplier GSTIN Typo:
        inv = by_twob[r.gstr2b_id] if r.gstr2b_id else by_books[r.books_id or ""]
        book_inv = by_books.get(r.books_id or "")
        ref = (
            f"{r.books_id}:{r.gstr2b_id}"
            if (r.books_id and r.gstr2b_id)
            else (r.gstr2b_id or r.books_id or "")
        )
        sec = inv.extra.get("gstr2b_section", "")

        # Check for Section 17(5) blocked credit (Circular 170: 4(A) gross & 4(B)(1) permanent)
        if book_inv and (
            book_inv.extra.get("blocked_section") == "17(5)"
            or book_inv.extra.get("blocked") == "true"
        ):
            t = _tax_of(inv)
            _add_to_4a(sec, t, ref)
            b1_tax += t
            if ref:
                b1_refs.append(ref)
            continue

        # Check for disputed invoices: distinguish commercial disputes vs statutory conditions.
        # An internal disputed flag must not automatically force a statutory 4(B)(2) reversal.
        # - s.16(2)(b) goods not received -> 4(A) auto-populated & 4(B)(2) temporary reversal.
        # - Explicit reversal election -> 4(A) gross & 4(B)(2) reversal & pending_review.
        # - Commercial dispute / supplier discrepancy / manual verification:
        #   Held in pending_review WITHOUT premature return claim or reversal.
        if book_inv and (
            book_inv.extra.get("disputed") == "true"
            or book_inv.extra.get("dispute_status")
            or book_inv.extra.get("dispute_reason")
        ):
            t = _tax_of(inv)
            dispute_reason = (
                book_inv.extra.get("dispute_reason") or book_inv.extra.get("dispute_status") or ""
            )

            if dispute_reason == "goods_not_received":
                # Statutory basis: Section 16(2)(b) goods not received
                _add_to_4a(sec, t, ref)
                b2_tax += t
                if ref:
                    b2_refs.append(ref)
            elif book_inv.extra.get("statutory_treatment") == "reverse_4b2":
                # Taxpayer explicitly elected 4(B)(2) reversal pending resolution
                _add_to_4a(sec, t, ref)
                b2_tax += t
                rev_tax += t
                if ref:
                    b2_refs.append(ref)
                    rev_refs.append(ref)
            else:
                # Commercial dispute / supplier discrepancy / pending manual verification
                # Held in pending_review; not automatically claimed or reversed
                rev_tax += t
                if ref:
                    rev_refs.append(ref)
            continue

        # Check for reclaim of prior Rule 37 reversal or prior temporary reversal
        if book_inv and (
            book_inv.extra.get("reclaim") == "true" or book_inv.extra.get("reclaim_rule") == "37"
        ):
            t = _tax_of(inv)
            _add_to_4a(sec, t, ref)
            d1_tax += t
            if ref:
                d1_refs.append(ref)
            continue

        # Check for Rule 37 180-day vendor non-payment reversal (4(A) gross & 4(B)(2) reversal)
        # STATUTORY BOUNDARY (Section 50(3) / Table 5.1 Interest):
        # Under Section 50(3) read with Rule 88B(3) (amended retrospectively from 01.07.2017),
        # interest is levied only when ITC has been both availed and utilized. In Form GSTR-3B,
        # interest is declared in Table 5.1 (Interest & Late Fee), not in Table 4.
        # Computing interest requires access to the taxpayer's electronic credit ledger balance
        # history and determination of the interest start date, which involves statutory
        # interpretation requiring review by a qualified GST professional. Therefore, Table 5.1
        # interest calculation is an explicit engine limitation and is not auto-computed here.
        if book_inv and book_inv.extra.get("reversal_rule") == "37":
            # Supports full reversal or proportionate reversal on partial payment
            if "reversal_amount" in book_inv.extra:
                t_rev = _allocate_reversal(inv, Decimal(book_inv.extra["reversal_amount"]))
            else:
                t_rev = _tax_of(inv)
            _add_to_4a(sec, _tax_of(inv), ref)
            b2_tax += t_rev
            if ref:
                b2_refs.append(ref)
            continue

        # Standard eligible inward supply or section-specific ITC:
        _add_to_4a(sec, _tax_of(inv), ref)

    # 4(C) Net ITC Available = 4(A) - [4(B)(1) + 4(B)(2)]
    total_a_tax = a1_tax + a2_tax + a4_tax + a5_tax
    c_tax = total_a_tax - (b1_tax + b2_tax)
    # In the form, 4(C) is derived from the rounded 4(A) and 4(B) actually entered.
    c_rounded = _rounded(total_a_tax) - _rounded(b1_tax) - _rounded(b2_tax)

    notes: list[str] = []
    if unevaluated:
        notes.append(
            f"Section 16(4) time limit not evaluated for {len(unevaluated)} invoice(s): "
            "supply the claim date and the annual-return position. Eligibility has not "
            "been assumed for these rows."
        )

    return DraftTable4(
        a5_all_other_itc=Table4Row(
            row_key="4(A)(5)",
            description="ITC Available: (5) All other ITC",
            tax=a5_tax,
            invoice_count=len(a5_refs),
            invoice_refs=a5_refs,
            rounded_tax=_rounded(a5_tax),
        ),
        b1_permanent_reversals=Table4Row(
            row_key="4(B)(1)",
            description="ITC Reversed: (1) As per rules 38, 42 & 43 and section 17(5)",
            tax=b1_tax,
            invoice_count=len(b1_refs),
            invoice_refs=b1_refs,
            rounded_tax=_rounded(b1_tax),
        ),
        b2_temporary_reversals=Table4Row(
            row_key="4(B)(2)",
            description="ITC Reversed: (2) Others (temporary / reclaimable reversals)",
            tax=b2_tax,
            invoice_count=len(b2_refs),
            invoice_refs=b2_refs,
            rounded_tax=_rounded(b2_tax),
        ),
        c_net_itc=Table4Row(
            row_key="4(C)",
            description="Net ITC Available: 4(A) - 4(B)",
            tax=c_tax,
            invoice_count=len(a1_refs) + len(a2_refs) + len(a4_refs) + len(a5_refs),
            invoice_refs=a1_refs + a2_refs + a4_refs + a5_refs,
            rounded_tax=c_rounded,
        ),
        d1_reclaimed=Table4Row(
            row_key="4(D)(1)",
            description="Other Details: (1) ITC reclaimed which was reversed under 4(B)(2)",
            tax=d1_tax,
            invoice_count=len(d1_refs),
            invoice_refs=d1_refs,
            rounded_tax=_rounded(d1_tax),
        ),
        d2_ineligible=Table4Row(
            row_key="4(D)(2)",
            description="Other Details: (2) Ineligible ITC under section 16(4) & PoS",
            tax=d2_tax,
            invoice_count=len(d2_refs),
            invoice_refs=d2_refs,
            rounded_tax=_rounded(d2_tax),
        ),
        a1_import_goods=(
            Table4Row(
                row_key="4(A)(1)",
                description="ITC Available: (1) Import of goods",
                tax=a1_tax,
                invoice_count=len(a1_refs),
                invoice_refs=a1_refs,
                rounded_tax=_rounded(a1_tax),
            )
            if a1_refs
            else None
        ),
        a2_import_sez=(
            Table4Row(
                row_key="4(A)(2)",
                description="ITC Available: (2) Import of goods from SEZ",
                tax=a2_tax,
                invoice_count=len(a2_refs),
                invoice_refs=a2_refs,
                rounded_tax=_rounded(a2_tax),
            )
            if a2_refs
            else None
        ),
        a4_isd_credit=(
            Table4Row(
                row_key="4(A)(4)",
                description="ITC Available: (4) Inward supplies from ISD",
                tax=a4_tax,
                invoice_count=len(a4_refs),
                invoice_refs=a4_refs,
                rounded_tax=_rounded(a4_tax),
            )
            if a4_refs
            else None
        ),
        pending_review=Table4Row(
            row_key="REVIEW",
            description="Items requiring tax professional review (PoS / Disputed)",
            tax=rev_tax,
            invoice_count=len(rev_refs),
            invoice_refs=rev_refs,
            rounded_tax=_rounded(rev_tax),
        ),
        restrictions=restrictions,
        notes=notes,
    )
