"""Unit tests for the Stale-Law Guardrail and Statutory Amendment Registry (Phase 7)."""

from __future__ import annotations

from unittest.mock import patch

from gst_copilot.rag.retriever import RetrievedChunk
from gst_copilot.rag.service import _without_llm
from gst_copilot.rag.stale_law import (
    AmendmentEntry,
    check_stale_law,
    load_amended_register,
)


def _make_chunk(doc_id: str, section: str, text: str) -> RetrievedChunk:
    return RetrievedChunk(
        doc_id=doc_id,
        title="Test Doc",
        source_url="https://example.com",
        chunk_index=1,
        text=text,
        section=section,
        score=0.9,
    )


def test_load_amended_register() -> None:
    load_amended_register.cache_clear()
    corpus_as_of, register = load_amended_register()
    assert corpus_as_of == "2021-08-31"
    assert len(register) >= 6

    secs = [(r.doc_id, r.section, r.sub_clause) for r in register]
    assert ("CGST-ACT-2017", "16", "(4)") in secs
    assert ("CGST-ACT-2017", "16", "(2)(aa)") in secs
    assert ("CGST-ACT-2017", "34", "(2)") in secs
    assert ("CGST-ACT-2017", "37", "(3)") in secs
    assert ("CGST-ACT-2017", "39", "(9)") in secs
    assert ("CGST-ACT-2017", "50", "(3)") in secs
    assert ("CGST-RULES-2017", "37a", "") in secs
    assert ("CGST-RULES-2017", "88b", "") in secs
    assert ("CGST-ACT-2017", "129", "") in secs

    # All entries default to unverified until primary sources are downloaded
    for entry in register:
        assert entry.status == "unverified"


def test_unverified_entries_are_non_warning() -> None:
    """Unverified entries should match section tracking but MUST NOT emit warnings."""
    chunk_16_4 = _make_chunk(
        "CGST-ACT-2017",
        "16",
        (
            "Section 16. Eligibility and conditions for taking input tax credit\n"
            "(4) A registered person shall not be entitled to take input tax credit "
            "after thirtieth day of November..."
        ),
    )
    audit = check_stale_law([chunk_16_4])
    # Matched section is tracked for telemetry/audit
    assert "CGST-ACT-2017 s.16(4)" in audit.matched_sections
    # BUT has_amendments and warnings are False / empty because status is unverified
    assert audit.has_amendments is False
    assert len(audit.warnings) == 0
    assert audit.warning_banner is None
    assert audit.corpus_as_of == "2021-08-31"


def test_verified_entry_triggers_warning() -> None:
    """When an entry is verified against a fetched primary source, it emits a warning."""
    verified_entry = AmendmentEntry(
        doc_id="CGST-ACT-2017",
        section="16",
        sub_clause="(4)",
        title="Cutoff date",
        amended_by="Finance Act 2022",
        source_url="https://example.com/fa2022.pdf",
        status="verified",
        summary="Extended to 30th November",
        warning="STATUTORY NOTICE: Section 16(4) was amended by Finance Act 2022.",
    )
    with patch(
        "gst_copilot.rag.stale_law.load_amended_register",
        return_value=("2021-08-31", [verified_entry]),
    ):
        chunk_16_4 = _make_chunk(
            "CGST-ACT-2017",
            "16",
            "Section 16(4) cutoff date after 30th November",
        )
        audit = check_stale_law([chunk_16_4])
        assert audit.has_amendments is True
        assert len(audit.warnings) == 1
        assert "Finance Act 2022" in audit.warnings[0]
        assert audit.warning_banner == verified_entry.warning


def test_check_stale_law_sub_clause_filter() -> None:
    # Section 16 chunk but without sub-section (4)
    chunk_16_1 = _make_chunk(
        "CGST-ACT-2017",
        "16",
        (
            "Section 16. Eligibility and conditions for taking input tax credit\n"
            "(1) Every registered person shall, subject to such conditions..."
        ),
    )
    audit = check_stale_law([chunk_16_1])
    assert audit.has_amendments is False
    assert len(audit.warnings) == 0


def test_check_stale_law_no_match() -> None:
    chunk_other = _make_chunk(
        "CGST-ACT-2017",
        "107",
        "Section 107. Appeals to Appellate Authority\n(1) Any person aggrieved by any decision...",
    )
    audit = check_stale_law([chunk_other])
    assert audit.has_amendments is False
    assert audit.warning_banner is None


def test_without_llm_carries_corpus_as_of() -> None:
    chunk = _make_chunk(
        "CGST-ACT-2017",
        "107",
        "Section 107. Appeals",
    )
    res = _without_llm(
        query="What is section 107?",
        chunks=[chunk],
        context=[chunk],
        timings={"retrieve": 10.0},
    )
    assert res.corpus_as_of == "2021-08-31"
    assert res.stale_law_warning is None
