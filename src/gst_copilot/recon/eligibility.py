"""Section 16 ITC eligibility conditions, evaluated explicitly and traceably.

WHY SEPARATE FROM itc_unavailable
---------------------------------
The matcher's itc_unavailable label collapses several distinct statutory grounds
into one bucket. s.16(2)(aa), s.16(2)(ba) and s.16(4) are different conditions with
different cure paths, so each restriction is recorded here with its own basis
rather than being merged into a single ineligible total.

PRIMARY SOURCES (verified against the CBIC CGST Act text)
--------------------------------------------------------
s.16(2)(aa): credit requires that "the details of the invoice or debit note ...
has been furnished by the supplier in the statement of outward supplies and such
details have been communicated to the recipient ... in the manner specified under
section 37". Missing in GSTR-2B engages this clause.

s.16(2)(ba): credit requires that "the details of input tax credit in respect of
the said supply communicated to such registered person under section 38 has not
been restricted". This is a RESTRICTION on an invoice that IS present in the
s.38 statement, so it is a different fact from (aa) and is modelled separately.

s.16(4): "A registered person shall not be entitled to take input tax credit in
respect of any invoice or debit note ... after the thirtieth day of November
following the end of financial year to which such invoice or debit note pertains
or furnishing of the relevant annual return, whichever is earlier."

EVIDENCE DISCIPLINE
-------------------
A missing input is never treated as satisfaction of a condition. When the claim
date or the annual-return position is unknown the result is NOT_EVALUATED, not
"eligible". The draft still compiles, but the restriction is disclosed so nobody
reads silence as approval.

NOT IMPLEMENTED: the s.16(4) proviso for financial year 2017-18 (which extended
the window to the due date of the March 2019 return). Invoices from that year are
returned NOT_EVALUATED with verification LEGAL_VERIFICATION_PENDING rather than
being declared time-barred under a rule that does not apply to them.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal

Status = Literal["within_time", "time_barred", "not_evaluated", "restricted"]
Verification = Literal["VERIFIED", "LEGAL_VERIFICATION_PENDING"]

APRIL = 4
NOVEMBER = 11
FY_2017_START = 2017


@dataclass(frozen=True)
class TimeLimit:
    status: Status
    deadline: date | None
    detail: str
    verification: Verification = "VERIFIED"


def financial_year_start(invoice_date: date) -> int:
    """Indian financial year runs 1 April to 31 March; returns the starting year."""
    return invoice_date.year if invoice_date.month >= APRIL else invoice_date.year - 1


def november_deadline(invoice_date: date) -> date:
    """30 November following the end of the financial year the invoice pertains to."""
    return date(financial_year_start(invoice_date) + 1, NOVEMBER, 30)


def section_16_4(
    invoice_date: date,
    claim_date: date | None,
    annual_return_status: str | None = None,
    annual_return_filed_on: date | None = None,
) -> TimeLimit:
    """Evaluate the s.16(4) time limit for taking credit on this invoice.

    claim_date is the date the taxpayer takes the credit (furnishes the return).
    annual_return_status is "filed" or "not_filed"; "filed" requires the date.
    The deadline is the earlier of 30 November and the annual-return filing date.
    """
    fy = financial_year_start(invoice_date)
    if fy == FY_2017_START:
        return TimeLimit(
            "not_evaluated",
            None,
            "FY 2017-18: the section 16(4) proviso for that year is not implemented; "
            "refer to a GST professional",
            "LEGAL_VERIFICATION_PENDING",
        )
    nov30 = november_deadline(invoice_date)
    if annual_return_status == "filed":
        if annual_return_filed_on is None:
            return TimeLimit(
                "not_evaluated", nov30, "annual_return_status=filed but no filing date supplied"
            )
        deadline = min(nov30, annual_return_filed_on)
    elif annual_return_status == "not_filed":
        # No annual return has been furnished, so that limb cannot be earlier.
        deadline = nov30
    else:
        return TimeLimit(
            "not_evaluated",
            nov30,
            "annual-return position unknown: the deadline is the earlier of "
            f"{nov30.isoformat()} and the date the relevant annual return is furnished",
        )
    if claim_date is None:
        return TimeLimit(
            "not_evaluated", deadline, "claim date not supplied; section 16(4) not evaluated"
        )
    if claim_date > deadline:
        return TimeLimit(
            "time_barred",
            deadline,
            f"credit taken {claim_date.isoformat()} is after the section 16(4) "
            f"deadline {deadline.isoformat()}",
        )
    return TimeLimit(
        "within_time",
        deadline,
        f"credit taken {claim_date.isoformat()} is on or before the section 16(4) "
        f"deadline {deadline.isoformat()}",
    )


@dataclass(frozen=True)
class Restriction:
    """One invoice-level eligibility restriction, with its own statutory basis."""

    row_id: str
    basis: str
    status: Status
    detail: str
    igst: Decimal
    cgst: Decimal
    sgst: Decimal
    cess: Decimal
    verification: Verification = "VERIFIED"
