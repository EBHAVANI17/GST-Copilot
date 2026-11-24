"""Tests for the two implemented citation layers (validity, completeness, uncited claims)."""

from gst_copilot.rag.citations import audit_citations
from gst_copilot.rag.retriever import RetrievedChunk


def _chunk(ref: str, text: str) -> RetrievedChunk:
    doc_id, idx_str = ref.split("#")
    return RetrievedChunk(
        doc_id=doc_id,
        title="CGST Act",
        source_url="https://example.com",
        chunk_index=int(idx_str),
        text=text,
        score=1.0,
    )


def test_valid_citations_detected() -> None:
    c1 = _chunk("CGST-ACT-2017#16", "Conditions for taking input tax credit.")
    c2 = _chunk("CGST-RULES-2017#36", "Documentary requirements for claiming credit.")
    context = [c1, c2]

    answer = (
        "A registered person must hold a tax invoice [CGST-ACT-2017#16]. "
        "The invoice must fulfill requirements [CGST-RULES-2017#36]."
    )
    audit = audit_citations(answer, context)

    assert audit.valid_citations == ["CGST-ACT-2017#16", "CGST-RULES-2017#36"]
    assert audit.invalid_citations == []
    assert audit.completeness_score == 1.0
    assert audit.uncited_claims == []


def test_invalid_citations_flagged() -> None:
    c1 = _chunk("CGST-ACT-2017#16", "Conditions for taking input tax credit.")
    context = [c1]

    # Model hallucinates tag CGST-ACT-2017#999 which was not shown
    answer = "You must pay within 180 days [CGST-ACT-2017#999]."
    audit = audit_citations(answer, context)

    assert audit.valid_citations == []
    assert audit.invalid_citations == ["CGST-ACT-2017#999"]
    assert audit.supported_sentences == 0
    assert len(audit.uncited_claims) == 1


def test_uncited_claims_detected() -> None:
    c1 = _chunk("CGST-ACT-2017#16", "Conditions for taking input tax credit.")
    context = [c1]

    answer = (
        "Registered persons can claim input tax credit [CGST-ACT-2017#16]. "
        "However, penalties of 24 percent apply if taxes are delayed without reason."
    )
    audit = audit_citations(answer, context)

    assert len(audit.valid_citations) == 1
    assert audit.total_sentences == 2
    assert audit.supported_sentences == 1
    assert audit.completeness_score == 0.5
    assert len(audit.uncited_claims) == 1
    assert "penalties of 24 percent" in audit.uncited_claims[0]
