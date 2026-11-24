"""Phase 1E: section 16(4) time-limit evaluation, against the verified statute.

Primary source (CBIC CGST Act text, s.16(4)): credit may not be taken after the
thirtieth day of November following the end of the financial year to which the
invoice pertains, or furnishing of the relevant annual return, whichever is
earlier.

The evidence discipline under test is the important part: an unknown claim date
or an unknown annual-return position must yield NOT_EVALUATED, never an implicit
"eligible". The FY 2017-18 proviso is not implemented and must stay
LEGAL_VERIFICATION_PENDING rather than being guessed.
"""

from datetime import date

import pytest

from gst_copilot.recon.eligibility import (
    financial_year_start,
    november_deadline,
    section_16_4,
)

FY24 = date(2024, 5, 10)  # financial year 2024-25 -> deadline 2025-11-30
NOV30 = date(2025, 11, 30)


@pytest.mark.parametrize(
    "invoice_date, start",
    [
        (date(2024, 4, 1), 2024),
        (date(2025, 3, 31), 2024),
        (date(2024, 3, 31), 2023),
        (date(2025, 1, 15), 2024),
        (date(2024, 12, 31), 2024),
    ],
)
def test_financial_year_runs_april_to_march(invoice_date: date, start: int) -> None:
    assert financial_year_start(invoice_date) == start


@pytest.mark.parametrize(
    "invoice_date, deadline",
    [
        (date(2024, 4, 1), date(2025, 11, 30)),
        (date(2025, 3, 31), date(2025, 11, 30)),
        (date(2025, 1, 15), date(2025, 11, 30)),
        (date(2024, 4, 10), date(2025, 11, 30)),
        (date(2023, 6, 1), date(2024, 11, 30)),
    ],
)
def test_deadline_is_thirtieth_november_after_the_financial_year(
    invoice_date: date, deadline: date
) -> None:
    assert november_deadline(invoice_date) == deadline


def test_claim_on_the_deadline_is_within_time_and_one_day_late_is_barred() -> None:
    on = section_16_4(FY24, NOV30, "not_filed")
    late = section_16_4(FY24, date(2025, 12, 1), "not_filed")
    assert on.status == "within_time" and on.deadline == NOV30
    assert late.status == "time_barred" and late.deadline == NOV30
    assert "2025-11-30" in late.detail and "2025-12-01" in late.detail


def test_earlier_annual_return_filing_shortens_the_window() -> None:
    filed = date(2025, 9, 15)
    result = section_16_4(FY24, date(2025, 10, 1), "filed", filed)
    assert result.status == "time_barred" and result.deadline == filed
    assert "2025-09-15" in result.detail


def test_november_still_wins_when_the_annual_return_is_filed_later() -> None:
    result = section_16_4(FY24, date(2025, 12, 1), "filed", date(2025, 12, 31))
    assert result.status == "time_barred" and result.deadline == NOV30


def test_annual_return_filed_on_the_deadline_keeps_credit_taken_that_day() -> None:
    result = section_16_4(FY24, NOV30, "filed", NOV30)
    assert result.status == "within_time" and result.deadline == NOV30


@pytest.mark.parametrize(
    "status, filed_on",
    [
        (None, None),
        ("", None),
        ("unknown", None),
        ("filed", None),
    ],
)
def test_missing_annual_return_evidence_is_not_evaluated_not_assumed_eligible(
    status: str | None, filed_on: date | None
) -> None:
    result = section_16_4(FY24, date(2025, 6, 1), status, filed_on)
    assert result.status == "not_evaluated"
    assert result.status != "within_time"


def test_filed_without_a_date_is_not_evaluated() -> None:
    result = section_16_4(FY24, date(2025, 6, 1), "filed")
    assert result.status == "not_evaluated"
    assert "no filing date" in result.detail


def test_missing_claim_date_is_not_evaluated_even_with_a_known_deadline() -> None:
    result = section_16_4(FY24, None, "not_filed")
    assert result.status == "not_evaluated" and result.deadline == NOV30
    assert "claim date not supplied" in result.detail


def test_no_inputs_at_all_is_not_evaluated() -> None:
    result = section_16_4(FY24, None)
    assert result.status == "not_evaluated"


@pytest.mark.parametrize(
    "invoice_date",
    [date(2017, 7, 1), date(2017, 4, 1), date(2018, 3, 31), date(2018, 1, 15)],
)
def test_fy_2017_18_proviso_is_unverified_and_never_authorises_a_result(
    invoice_date: date,
) -> None:
    result = section_16_4(invoice_date, date(2019, 6, 1), "not_filed")
    assert result.status == "not_evaluated"
    assert result.verification == "LEGAL_VERIFICATION_PENDING"
    assert result.deadline is None
    assert "2017-18" in result.detail


def test_fy_2018_19_onwards_is_evaluated_under_the_general_rule() -> None:
    result = section_16_4(date(2018, 4, 1), date(2019, 12, 1), "not_filed")
    assert result.status == "time_barred"
    assert result.deadline == date(2019, 11, 30)
    assert result.verification == "VERIFIED"


def test_evaluated_results_carry_verified_provenance() -> None:
    for claim in (date(2025, 6, 1), date(2025, 12, 1)):
        assert section_16_4(FY24, claim, "not_filed").verification == "VERIFIED"
