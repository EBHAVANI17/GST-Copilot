"""What each common GST notice form is, as we read the CGST Act and Rules.

None of this is verified against the official text in this repository: every entry is
marked verified=False and shown to the user as a hint. The reply deadline written in the
notice itself always wins over `typical_days`.
"""

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class FormInfo:
    form: str
    title: str
    provisions: tuple[str, ...]  # e.g. ("section 61", "rule 99")
    reply_form: str | None
    typical_days: int | None  # usual time to reply, if the notice does not say
    working_days: bool = False
    is_order: bool = False  # an order, not a notice: the next step is an appeal
    checklist: tuple[str, ...] = ()
    verified: bool = False


_RECON = "Reconciliation of GSTR-1, GSTR-3B and GSTR-2B for the period"
FORMS: dict[str, FormInfo] = {
    f.form: f
    for f in [
        FormInfo(
            "ASMT-10",
            "Notice of discrepancies found in scrutiny of returns",
            ("section 61", "rule 99"),
            "ASMT-11",
            30,
            checklist=(
                _RECON,
                "Explanation for each discrepancy listed in the notice",
                "Copies of invoices, credit notes and e-way bills relied on",
                "Proof of tax paid (DRC-03) if any amount is accepted",
            ),
        ),
        FormInfo(
            "DRC-01",
            "Show cause notice: demand of tax",
            ("section 73", "section 74", "rule 142"),
            "DRC-06",
            30,
            checklist=(
                "Point-by-point reply to each allegation",
                _RECON,
                "Documents and ledgers supporting each point",
                "Request for personal hearing",
                "Legal grounds and case law relied on",
            ),
        ),
        FormInfo(
            "DRC-01A",
            "Intimation of tax ascertained before a show cause notice",
            ("rule 142(1A)",),
            "DRC-01A Part B",
            30,
            checklist=("Agree (pay through DRC-03) or disagree with reasons", _RECON),
        ),
        FormInfo(
            "DRC-01B",
            "Intimation of difference between GSTR-1 and GSTR-3B liability",
            ("rule 88C",),
            "DRC-01B Part B",
            7,
            checklist=(
                "Month-wise GSTR-1 vs GSTR-3B liability statement",
                "Explanation of the difference or proof of payment",
            ),
        ),
        FormInfo(
            "DRC-01C",
            "Intimation of ITC in GSTR-3B exceeding GSTR-2B",
            ("rule 88D",),
            "DRC-01C Part B",
            7,
            checklist=(
                "GSTR-3B vs GSTR-2B ITC statement (Reconcile ITC tab)",
                "Explanation of the excess or proof of reversal",
            ),
        ),
        FormInfo(
            "GSTR-3A",
            "Notice to a return defaulter",
            ("section 46", "rule 68"),
            None,
            15,
            checklist=("File the pending return(s) with late fee and interest",),
        ),
        FormInfo(
            "REG-03",
            "Notice seeking clarification on a registration application",
            ("rule 9",),
            "REG-04",
            7,
            working_days=True,
            checklist=("Clarification asked for", "Documents asked for"),
        ),
        FormInfo(
            "REG-17",
            "Show cause notice for cancellation of registration",
            ("section 29", "rule 22"),
            "REG-18",
            7,
            working_days=True,
            checklist=(
                "Reasons the registration should not be cancelled",
                "Proof of business activity and of returns filed",
            ),
        ),
        FormInfo(
            "REG-23",
            "Show cause notice for rejection of revocation application",
            ("section 30", "rule 23"),
            "REG-24",
            7,
            working_days=True,
        ),
        FormInfo(
            "CMP-05",
            "Show cause notice about composition eligibility",
            ("section 10", "rule 6"),
            "CMP-06",
            15,
        ),
        FormInfo(
            "ADT-01",
            "Notice for conduct of audit",
            ("section 65", "rule 101"),
            None,
            None,
            checklist=(
                "Books of account and records for the audit period",
                "Returns, reconciliations and annual return",
            ),
        ),
        FormInfo(
            "ASMT-14",
            "Show cause notice before assessment of an unregistered person",
            ("section 63", "rule 100"),
            None,
            15,
        ),
        FormInfo(
            "DRC-07",
            "Summary of the demand order",
            ("section 73", "section 74", "section 107"),
            "APL-01 (appeal)",
            90,
            is_order=True,
            checklist=(
                "Decide: pay, or appeal with pre-deposit",
                "Grounds of appeal",
                "Certified copy of the order",
            ),
        ),
    ]
}

GENERAL_CHECKLIST = (
    "Copy of the notice and its DIN",
    "Authorisation for the person signing the reply",
)


def form_info(form: str | None) -> FormInfo | None:
    """Look up a form as typed: "asmt 10", "GST ASMT-10" and "ASMT-10" are the same."""
    if not form:
        return None
    code = re.sub(r"\s+", " ", form.upper()).strip()
    code = re.sub(r"^(FORM\s+)?(GST\s+)?", "", code)
    code = re.sub(r"^([A-Z]+)[\s-]*(\d+)([A-Z]?)$", r"\1-\2\3", code)
    return FORMS.get(code)
