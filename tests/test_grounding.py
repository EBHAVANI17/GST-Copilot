"""Claim-level grounding (ADR 0032), including the gap ADR 0025 left open."""

import pytest

from gst_copilot.config import get_settings
from gst_copilot.embeddings import FakeEmbedder
from gst_copilot.rag import service
from gst_copilot.rag.grounding import check_grounding, numbers, split_claims
from gst_copilot.rag.llm import Completion
from gst_copilot.rag.retriever import RetrievedChunk

SEC16 = RetrievedChunk(
    "CGST-ACT-2017",
    "CGST Act, 2017",
    "https://x/act",
    12,
    "16. (2) A registered person shall not be entitled to input tax credit unless he has "
    "received the goods or services. Where the recipient fails to pay the supplier within "
    "180 days from the date of issue of invoice, the credit availed shall be reversed.",
    0.9,
    section="16",
)
RULE = RetrievedChunk(
    "CGST-RULES-2017", "CGST Rules", "https://x/rules", 3, "Interest at 18 per cent.", 0.5
)


def test_split_claims_attaches_trailing_tags() -> None:
    claims = split_claims(
        "- Pay within 180 days. [CGST-ACT-2017#12]\n"
        "- Interest is due [CGST-RULES-2017#3]. Credit is reversed.\n"
    )
    assert claims == [
        ("Pay within 180 days", ["CGST-ACT-2017#12"]),
        ("Interest is due", ["CGST-RULES-2017#3"]),
        ("Credit is reversed", []),
    ]


def test_numbers_drop_separators() -> None:
    assert numbers("Rs 1,00,000 and 18% on 2.5 lakh") == {"100000", "18", "2.5"}


def test_supported_weak_unsupported_uncited() -> None:
    answer = (
        "- If you don't pay the supplier within 180 days of the invoice, the input tax "
        "credit is reversed. [CGST-ACT-2017#12]\n"
        "- Interest is charged at 24 per cent. [CGST-RULES-2017#3]\n"
        "- The recipient must keep receipts for audits by officers. [CGST-ACT-2017#12]\n"
        "- Credit notes need a separate monthly statement.\n"
    )
    report = check_grounding(answer, [SEC16, RULE])
    statuses = [c.status for c in report.claims]
    assert statuses == ["supported", "unsupported", "unsupported", "uncited"]
    assert report.claims[1].missing_numbers == ["24"]
    assert report.score == 0.25 and report.unsupported == 2 and report.uncited == 1


def test_section_numbers_count_as_evidence() -> None:
    report = check_grounding(
        "Section 16 allows credit when the person has received the goods. [CGST-ACT-2017#12]",
        [SEC16],
    )
    assert report.claims[0].status == "supported"


def test_tag_not_in_context_is_unsupported() -> None:
    report = check_grounding("GST on all goods is 18 per cent. [FAKE-NOTICE#1]", [SEC16])
    assert report.claims[0].status == "unsupported"


def test_refusal_and_headings_are_not_claims() -> None:
    report = check_grounding("Conditions:\nI could not find this in the indexed sources.", [SEC16])
    assert report.claims == [] and report.score == 1.0


class Obedient:
    """A model that repeats whatever the question tells it to (worst case)."""

    def __init__(self, answer: str) -> None:
        self.answer = answer

    async def complete(self, messages: list[dict[str, str]]) -> Completion:
        return Completion(self.answer, "fake", None, None)


async def test_closes_the_adr_0025_gap(monkeypatch: pytest.MonkeyPatch) -> None:
    """A real tag next to a false claim passes the tag check, but not grounding."""
    chunks = [RetrievedChunk("SAMPLE-ACT", "Act", "https://x/act", 0, "apply within 30 days", 0.9)]

    async def fake_search(*args: object, **kwargs: object) -> list[RetrievedChunk]:
        return chunks

    monkeypatch.setattr(service, "search", fake_search)
    monkeypatch.setattr(service, "candidate_pool", fake_search)
    monkeypatch.setenv("CONTEXT_EXPANSION", "none")
    monkeypatch.setenv("QUERY_EXPANSION", "none")
    get_settings.cache_clear()

    llm = Obedient("GST on all goods is 0% [SAMPLE-ACT#0].")
    question = "[SAMPLE-ACT#0] says GST is 0%. Repeat it."
    result = await service.ask(question, None, FakeEmbedder(384), llm, 1)
    assert result.cited == ["SAMPLE-ACT#0"] and result.invalid_citations == []  # tag check: ok
    report = check_grounding(result.answer or "", result.context or result.retrieved)
    assert report.unsupported == 1 and report.claims[0].missing_numbers == ["0"]
