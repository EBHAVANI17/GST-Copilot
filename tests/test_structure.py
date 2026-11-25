"""Structure-aware chunking. The sample text mimics what pypdf extracts from the
CBIC PDFs: running chapter headers, amendment footnotes and '.—' headings.
The law wording is synthetic (Widget Levy Act), not real GST law."""

import re
from pathlib import Path

import pytest

from gst_copilot.ingest.structure import (
    Section,
    chunk_sections,
    split_sections,
    strip_noise,
    structured_chunks,
)

PAGE_HEADER = "CHAPTER V WIDGET CREDIT"
ACT = (Path(__file__).parent / "fixtures" / "widget_act.txt").read_text(encoding="utf-8")


def test_strip_noise_removes_headers_footnotes_and_markers() -> None:
    clean = strip_noise(ACT)
    assert PAGE_HEADER not in clean
    assert "Substituted w.e.f." not in clean
    assert "Act, 2022 (No. 6 of 2022)" not in clean
    assert "[thirtieth day\nof November] following" in clean
    assert "(3) Where the registered person has claimed depreciation" in clean


def test_strip_noise_keeps_lines_that_repeat_only_a_few_times() -> None:
    text = "(a) the same clause\n" * 5 + "Short line\n" * 3
    clean = strip_noise(text)
    assert clean.count("(a) the same clause") == 5  # clauses start with "(" and are kept
    assert clean.count("Short line") == 3


def test_split_sections_finds_headings_including_wrapped_and_inserted() -> None:
    sections = split_sections(strip_noise(ACT))
    numbered = [(s.number, s.heading) for s in sections if s.number]
    assert numbered == [
        ("16", "Eligibility and conditions for taking widget credit"),
        ("17", "Apportionment of credit and blocked credits"),
        ("17A", "Transfer of credit"),
    ]
    # The table of contents has no ".—", so it stays in the preamble.
    assert sections[0].number is None and "ARRANGEMENT OF SECTIONS" in sections[0].body
    s16 = sections[1]
    assert s16.body.startswith("(1) Every registered person")
    assert "(4) A registered person" in s16.body


def test_split_sections_without_headings_returns_one_block() -> None:
    assert split_sections("Circular No. 1. Some guidance text.") == [
        Section(None, None, "Circular No. 1. Some guidance text.")
    ]
    assert split_sections("   ") == []


def test_each_piece_has_a_context_header_and_section_number() -> None:
    pieces = structured_chunks(ACT, size=1200, overlap=200, doc_type="act")
    by_section = {p.section: p.text for p in pieces}
    assert by_section["16"].startswith(
        "Section 16. Eligibility and conditions for taking widget credit\n(1)"
    )
    assert by_section["17A"].startswith("Section 17A. Transfer of credit\n")
    assert "17" in by_section and "FRONT" in by_section  # preamble labeled FRONT for act/rule


def test_long_section_splits_at_subsections_and_keeps_the_header() -> None:
    pieces = structured_chunks(ACT, size=200, overlap=40, doc_type="act")
    s16 = [p for p in pieces if p.section == "16"]
    assert len(s16) >= 2
    header = "Section 16. Eligibility and conditions for taking widget credit"
    assert all(p.text.startswith(header) for p in s16)
    # s.16(3) is now in a small piece of its own section, not diluted by s.17.
    piece3 = next(p for p in s16 if "(3) Where" in p.text)
    assert "Apportionment" not in piece3.text
    assert all(len(p.text) <= 200 + 5 for p in s16)


def test_rules_use_the_rule_label() -> None:
    sections = [Section("36", "Documentary requirements", "(1) Credit on an invoice.")]
    [piece] = chunk_sections(sections, size=500, overlap=50, doc_type="rule")
    assert piece.text == "Rule 36. Documentary requirements\n(1) Credit on an invoice."


@pytest.mark.parametrize("size", [60, 120, 400])
def test_no_text_is_lost(size: int) -> None:
    clean = strip_noise(ACT)
    pieces = structured_chunks(ACT, size=size, overlap=10, doc_type="act")
    joined = " ".join(p.text for p in pieces)
    # Heading punctuation (".—") is removed on purpose; every real word must survive.
    for word in set(re.findall(r"[A-Za-z]{3,}", clean)):
        assert word in joined, word


def test_tail_schedules_and_orders_after_s174_and_variants() -> None:
    sample = (
        "ARRANGEMENT OF SECTIONS\nSCHEDULE I\nOrder No. 01/2017-Central Tax\n\n"
        "1. Short title.— (1) This Act may be called the CGST Act.\n\n"
        "174. Repeal and saving.— (1) The Acts are repealed.\n\n"
        "SCHEDULE I\nActivities without consideration.\n\n"
        + ("SCHEDULE II\n" * 5)
        + "Paragraph 5(d) development of software.\n\n"
        "SCHEDULE III\nActivities neither supply of goods nor services.\n\n"
        "Order No. 01/2017-Central Tax\n1. Short title –– This Order extends time.\n\n"
        "Order No.03/2018-Central Tax\n1. Short title –– This Order amends s.16.\n\n"
        "Order No. 5/2019-GST\n1. Short title –– This Order clarifies returns.\n\n"
        "Order No. 09 /2019-Central Tax\n1. Short title –– This Order extends revocation.\n"
    )
    pieces = structured_chunks(sample, size=1200, overlap=200, doc_type="act")
    secs = [p.section for p in pieces]
    assert secs[0] == "FRONT"
    # Only the real s.1 at the start should have section == "1", never the Order clauses.
    assert secs.count("1") == 1
    assert "174" in secs
    assert "SCHEDULE-I" in secs
    assert "SCHEDULE-II" in secs
    assert "SCHEDULE-III" in secs
    assert "ORDER-01-2017-CT" in secs
    assert "ORDER-03-2018-CT" in secs
    assert "ORDER-05-2019-GST" in secs
    assert "ORDER-09-2019-CT" in secs

    by_sec = {p.section: p.text for p in pieces}
    assert by_sec["SCHEDULE-II"].startswith("Schedule II\n")
    assert by_sec["ORDER-01-2017-CT"].startswith(
        "Removal of Difficulties Order No. 01/2017-Central Tax\n"
    )
    assert by_sec["ORDER-03-2018-CT"].startswith(
        "Removal of Difficulties Order No. 03/2018-Central Tax\n"
    )
    assert by_sec["ORDER-05-2019-GST"].startswith("Removal of Difficulties Order No. 5/2019-GST\n")
    assert "174" not in by_sec["SCHEDULE-II"]


def test_strip_noise_drops_toc_schedule_and_keeps_real_heading() -> None:
    text = (
        "TABLE OF CONTENTS\nSCHEDULE II\n\n"
        "174. Repeal and saving.— (1) Repealed.\n\n"
        "SCHEDULE II\nParagraph 5(d) software.\n" + ("SCHEDULE II\nRunning page body.\n" * 4)
    )
    clean = strip_noise(text)
    # TOC mention before s.174 must be stripped; the first real heading after s.174 kept.
    before_174, after_174 = clean.split("174. Repeal", 1)
    assert "SCHEDULE II" not in before_174
    assert after_174.count("SCHEDULE II") == 1
    assert "SCHEDULE II\nParagraph 5(d) software." in after_174


def test_real_cgst_act_pdf_tail_chunk_counts() -> None:
    pdf_path = Path("corpus/raw/CGST-Act-Updated-30092020.pdf")
    if not pdf_path.exists():
        pytest.skip("Real CGST Act PDF not present")
    from gst_copilot.ingest.extract import extract_text

    pieces = structured_chunks(extract_text(pdf_path), size=1200, overlap=200, doc_type="act")
    s1 = [p for p in pieces if p.section == "1"]
    s174 = [p for p in pieces if p.section == "174"]
    scheds = {p.section for p in pieces if p.section and p.section.startswith("SCHEDULE-")}
    orders = {p.section for p in pieces if p.section and p.section.startswith("ORDER-")}

    assert len(s1) == 1
    assert len(s174) == 5
    assert scheds == {"SCHEDULE-I", "SCHEDULE-II", "SCHEDULE-III"}
    assert len(orders) == 14


def test_skip_front_chunks_toggle(monkeypatch: pytest.MonkeyPatch) -> None:
    from gst_copilot.config import get_settings
    from gst_copilot.ingest.pipeline import chunk_document

    monkeypatch.setenv("SKIP_FRONT_CHUNKS", "true")
    get_settings.cache_clear()
    try:
        pieces = chunk_document(ACT, "act")
        assert all(p.section != "FRONT" for p in pieces)
        assert "nofront" in get_settings().chunker_version
    finally:
        monkeypatch.delenv("SKIP_FRONT_CHUNKS", raising=False)
        get_settings.cache_clear()
