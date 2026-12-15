"""Notice Desk parsing and reply drafting (M13, ADR 0037). No database needed."""

from datetime import date
from decimal import Decimal
from pathlib import Path

from gst_copilot.notices.forms import FORMS, form_info
from gst_copilot.notices.parse import add_working_days, parse_notice
from gst_copilot.notices.reply import LawExtract, draft_reply

SAMPLE = (Path(__file__).parent / "fixtures" / "notice_asmt10_sample.txt").read_text()


def test_asmt10_sample_is_read() -> None:
    f = parse_notice(SAMPLE)
    assert f.form == "ASMT-10"
    assert f.reference_no == "ZD291126012345A"
    assert f.din == "20261112KA000000123456"
    assert f.gstin == "29ABCCE1234F1ZY"
    assert f.issued_on == date(2026, 11, 12)
    assert f.reply_due == date(2026, 12, 12) and f.reply_due_source == "notice_date"
    assert f.period and "2024-25" in f.period
    assert f.sections == ["61", "16(2)(aa)", "73", "74"]
    assert f.rules == ["99"]
    assert f.amount_demanded == Decimal("452300")


def test_working_days_deadline() -> None:
    text = (
        "FORM GST REG-17\nReference No: ZA0712260001\nDate: 03/12/2026\n"
        "Show cause notice for cancellation of registration under section 29.\n"
        "You are directed to furnish a reply within seven working days from the date of "
        "service of this notice."
    )
    f = parse_notice(text)
    assert f.form == "REG-17"
    assert f.issued_on == date(2026, 12, 3)
    assert f.reply_due == date(2026, 12, 14) and f.reply_due_source == "notice_days"


def test_typical_period_used_with_a_warning() -> None:
    text = "FORM GST DRC-01\nDate: 01/12/2026\nSummary of show cause notice under section 73."
    f = parse_notice(text)
    assert f.form == "DRC-01"
    assert f.reply_due_source == "typical"
    assert f.reply_due == date(2026, 12, 31)
    assert any("check" in w.lower() for w in f.warnings)


def test_unknown_text_warns() -> None:
    f = parse_notice("Dear sir, please find attached.")
    assert f.form is None and f.reply_due is None and f.reply_due_source == "none"
    assert f.warnings


def test_add_working_days_skips_weekends() -> None:
    assert add_working_days(date(2026, 12, 4), 1) == date(2026, 12, 7)  # Fri -> Mon


def test_catalogue_is_marked_unverified() -> None:
    assert FORMS and all(not i.verified for i in FORMS.values())
    info = form_info("asmt-10")
    assert info is not None and info.reply_form == "ASMT-11"


def test_reply_draft_has_structure_and_law() -> None:
    law = [LawExtract("Section 61", "CGST Act, 2017", "61. (1) The proper officer may ...", None)]
    text = draft_reply(
        form="ASMT-10",
        reference_no="ZD291126012345A",
        din="20261112KA000000123456",
        issued_on=date(2026, 11, 12),
        period="FY 2024-25",
        sections=["61"],
        rules=["99"],
        client_name="Acme Traders",
        client_gstin="29ABCCE1234F1ZY",
        firm_name="Sharma & Co",
        summary="ITC mismatch",
        law=law,
    )
    for part in ("ZD291126012345A", "Acme Traders", "Section 61", "ASMT-11", "[", "12-11-2026"):
        assert part in text
