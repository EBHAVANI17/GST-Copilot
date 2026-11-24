"""Database tables, as SQLAlchemy models.

M0 only defines `documents`: one row per official source document
(an Act, a rule, a notification, a circular). Chunks and vectors come in M1.
The migration in migrations/versions/ creates the same table; when you
change a model, write a new migration (alembic revision --autogenerate).
"""

from datetime import date, datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    Computed,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from gst_copilot.db.auth_models import (
    IdentityAssertionNonce,
    IdentitySigningKey,
    Tenant,
    TenantMembership,
    TenantMembershipAuditLog,
    User,
)
from gst_copilot.db.base import Base
from gst_copilot.db.document_models import (
    CustomsBondedConsignment,
    CustomsBondedConsignmentVersion,
    CustomsClearanceAllocation,
    CustomsConsignmentDutyComponent,
    CustomsConsignmentLine,
    CustomsDutyApplicability,
    DocumentAuditLog,
    DocumentFieldCandidate,
    DocumentFieldCorrection,
    DocumentLineTaxComponent,
    DocumentRecord,
    DocumentRecordLine,
    DocumentRecordTaxComponent,
    DocumentValidationIssue,
    DocumentVersion,
    DocumentWarehousingSale,
    DutyHeadRegistry,
    DutyHeadRuleVersion,
    DutyHeadTenantLegalState,
    PhysicalDocument,
    TenantGstinAnnualReturn,
    UnitOfMeasure,
)

# Must match settings.embedding_dim and the VECTOR(n) column in migration 0002.
EMBEDDING_DIM = 384


class Document(Base):
    __tablename__ = "statutory_documents"
    __table_args__ = (UniqueConstraint("doc_id", name="uq_statutory_documents_doc_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    # Our own stable ID, used in citations, e.g. "CGST-ACT-2017" or "NOTIF-9-2025-CTR"
    doc_id: Mapped[str] = mapped_column(String(100))
    doc_type: Mapped[str] = mapped_column(String(20))  # act | rule | notification | circular
    title: Mapped[str] = mapped_column(Text)
    source_url: Mapped[str] = mapped_column(Text)
    issued_on: Mapped[date | None] = mapped_column(Date)
    effective_from: Mapped[date | None] = mapped_column(Date)
    effective_to: Mapped[date | None] = mapped_column(Date)
    sha256: Mapped[str] = mapped_column(String(64))  # detects when a source file changes
    # How the document was chunked, e.g. "section-v1-1200-200". A different value
    # means the chunking code or settings changed, so ingest re-chunks it.
    chunker: Mapped[str | None] = mapped_column(String(50))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Chunk(Base):
    """A piece of a document's text plus its embedding vector.

    M2: one section or rule per chunk (long ones split at sub-sections), with the
    section number stored so evaluation can check the right section was found.
    """

    __tablename__ = "chunks"
    __table_args__ = (UniqueConstraint("document_id", "chunk_index", name="uq_chunks_doc_index"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(
        ForeignKey("statutory_documents.id", ondelete="CASCADE"), index=True
    )
    chunk_index: Mapped[int] = mapped_column(Integer)  # position within the document
    text: Mapped[str] = mapped_column(Text)
    section: Mapped[str | None] = mapped_column(String(20))  # "16", "43A"; None if unknown
    # Words of `text` for keyword search, computed by Postgres (migration 0004).
    tsv: Mapped[str] = mapped_column(
        TSVECTOR, Computed("to_tsvector('english', text)", persisted=True)
    )
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIM))


class AskLog(Base):
    """One row per /ask call: what was asked, what was found, what was answered.

    Used to study real failures (M3): every 👎, refusal or invented citation can be
    traced to its passages, scores, prompt version and timings, and turned into a
    new golden question.
    """

    __tablename__ = "ask_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    request_id: Mapped[str | None] = mapped_column(String(64))
    question: Mapped[str] = mapped_column(Text)
    search_query: Mapped[str | None] = mapped_column(Text)  # after glossary expansion
    mode: Mapped[str] = mapped_column(String(20))
    answer: Mapped[str | None] = mapped_column(Text)
    refused: Mapped[bool] = mapped_column(Boolean, default=False)
    partial: Mapped[bool] = mapped_column(Boolean, default=False)
    truncated: Mapped[bool] = mapped_column(Boolean, default=False)
    cited: Mapped[list[str]] = mapped_column(JSONB, default=list)
    invalid_citations: Mapped[list[str]] = mapped_column(JSONB, default=list)
    # [{"ref", "section", "score", "vector_rank", "keyword_rank", "rerank_score"}, ...]
    retrieved: Mapped[list[dict[str, object]]] = mapped_column(JSONB, default=list)
    context_refs: Mapped[list[str]] = mapped_column(JSONB, default=list)
    timings_ms: Mapped[dict[str, float]] = mapped_column(JSONB, default=dict)
    model: Mapped[str | None] = mapped_column(String(100))
    prompt_version: Mapped[str | None] = mapped_column(String(20))
    prompt_tokens: Mapped[int | None] = mapped_column(Integer)
    completion_tokens: Mapped[int | None] = mapped_column(Integer)
    config: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict)
    feedback: Mapped[int | None] = mapped_column(Integer)  # +1 helpful, -1 not helpful
    feedback_note: Mapped[str | None] = mapped_column(Text)


__all__ = [
    "AskLog",
    "Base",
    "Chunk",
    "CustomsBondedConsignment",
    "CustomsBondedConsignmentVersion",
    "CustomsClearanceAllocation",
    "CustomsConsignmentDutyComponent",
    "CustomsConsignmentLine",
    "CustomsDutyApplicability",
    "Document",
    "DocumentAuditLog",
    "DocumentFieldCandidate",
    "DocumentFieldCorrection",
    "DocumentLineTaxComponent",
    "DocumentRecord",
    "DocumentRecordLine",
    "DocumentRecordTaxComponent",
    "DocumentValidationIssue",
    "DocumentVersion",
    "DocumentWarehousingSale",
    "DutyHeadRegistry",
    "DutyHeadRuleVersion",
    "DutyHeadTenantLegalState",
    "IdentityAssertionNonce",
    "IdentitySigningKey",
    "PhysicalDocument",
    "Tenant",
    "TenantGstinAnnualReturn",
    "TenantMembership",
    "TenantMembershipAuditLog",
    "UnitOfMeasure",
    "User",
]
