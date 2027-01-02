"""Database tables, as SQLAlchemy models.

M0 only defines `documents`: one row per official source document
(an Act, a rule, a notification, a circular). Chunks and vectors come in M1.
The migration in migrations/versions/ creates the same table; when you
change a model, write a new migration (alembic revision --autogenerate).
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Computed,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# Must match settings.embedding_dim and the VECTOR(n) column in migration 0002.
EMBEDDING_DIM = 384


class Base(DeclarativeBase):
    pass


class Document(Base):
    __tablename__ = "documents"
    __table_args__ = (UniqueConstraint("doc_id", name="uq_documents_doc_id"),)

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
        ForeignKey("documents.id", ondelete="CASCADE"), index=True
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
    # Who asked (M7). Null for anonymous calls and rows from before migration 0006.
    org_id: Mapped[int | None] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    client_id: Mapped[int | None] = mapped_column(ForeignKey("clients.id", ondelete="SET NULL"))


# ---------------------------------------------------------------------------
# M7: multi-user firm workspace (ADR 0030)
#
# A tax firm (organization) has any number of employees (users, up to its seat
# limit), a portfolio of taxpayer clients, compliance tasks per client, and an
# activity trail. Every row below carries org_id and every query filters on it:
# one firm can never read another firm's data.
# ---------------------------------------------------------------------------

# JSON everywhere, JSONB on Postgres (tests run the workspace on SQLite).
JSONType = JSON().with_variant(JSONB(), "postgresql")

ROLES = ("owner", "admin", "manager", "staff")
TASK_KINDS = ("gstr1", "gstr3b", "gstr9", "itc_recon", "invoice_review", "notice", "other")
TASK_STATUSES = ("todo", "in_progress", "review", "done")
TASK_PRIORITIES = ("low", "normal", "high")


class Organization(Base):
    __tablename__ = "organizations"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    slug: Mapped[str] = mapped_column(String(80), unique=True)
    gstin: Mapped[str | None] = mapped_column(String(15))  # the firm's own, optional
    seat_limit: Mapped[int] = mapped_column(Integer, default=25)  # 0 = unlimited
    # Which clients staff see (M8, ADR 0032): "all" of the firm's, or only "assigned"
    # ones (lead or member). Managers and above always see all.
    staff_client_scope: Mapped[str] = mapped_column(String(10), default="all")
    # Every member must turn on two-factor sign-in before using the workspace (M10).
    require_2fa: Mapped[bool] = mapped_column(Boolean, default=False)
    # M11: the plan the platform admin assigned, and the firm's own (shorter) retention
    # period in days for activity and Ask Law logs; None = the platform default.
    plan: Mapped[str] = mapped_column(String(30), default="standard")
    retention_days: Mapped[int | None] = mapped_column(Integer)
    # The firm's own TDS/TCS rates and thresholds over the built-in table (ADR 0044):
    # {"TDS140": {"CONTRACT": {"rate": "1", "single": "30000", ...}}, ...}
    tds_rates: Mapped[dict[str, dict[str, dict[str, str | None]]] | None] = mapped_column(JSONType)
    # ADR 0052: when a free trial ends, set by the platform; None = not on trial.
    trial_ends_at: Mapped[date | None] = mapped_column(Date)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    email: Mapped[str] = mapped_column(String(254), unique=True)  # stored lower-case
    full_name: Mapped[str] = mapped_column(String(200))
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(20), default="staff")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    # Bumped on password change / deactivation: every older token stops working.
    token_version: Mapped[int] = mapped_column(Integer, default=0)
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False)
    failed_logins: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    email_reminders: Mapped[bool] = mapped_column(Boolean, default=True)  # daily due-date email
    # Two-factor sign-in (M10, ADR 0034): the TOTP secret, sealed with a key derived from
    # SECRET_KEY; the last time step used (no replay); hashes of unused recovery codes.
    totp_secret: Mapped[str | None] = mapped_column(String(255))
    totp_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    totp_last_step: Mapped[int | None] = mapped_column(BigInteger)
    recovery_codes: Mapped[list[str] | None] = mapped_column(JSONType)
    # ADR 0054: when the person proved they own the address (a link, or Google/Microsoft).
    email_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class UserSession(Base):
    """One signed-in browser or device (ADR 0054): listed for the person, revocable."""

    __tablename__ = "user_sessions"

    id: Mapped[int] = mapped_column(primary_key=True)
    sid: Mapped[str] = mapped_column(String(40), unique=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    device: Mapped[str] = mapped_column(String(120), default="")
    ip_hint: Mapped[str] = mapped_column(String(60), default="")  # last part removed
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CalendarFeed(Base):
    """A person's private calendar link (ADR 0066). Google, Outlook or Apple Calendar
    fetch it without signing in, so the link itself is the secret: only its SHA-256 is
    stored. One per person; making a new one replaces the old."""

    __tablename__ = "calendar_feeds"

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    scope: Mapped[str] = mapped_column(String(10), default="mine")  # mine | all
    # The person's token_version when made: "sign out everywhere" or a new password
    # bumps it, which ends the link too.
    token_version: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DocumentRequest(Base):
    """A secure upload link sent to a client for papers the firm needs (ADR 0067), such
    as "Purchase invoices, Dec 2026". The client needs no account; the link is the key,
    so only its SHA-256 is stored. It ends when it expires or someone closes it."""

    __tablename__ = "document_requests"

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id", ondelete="CASCADE"), index=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    title: Mapped[str] = mapped_column(String(200))
    note: Mapped[str] = mapped_column(String(1000), default="")
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_upload_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # ADR 0068: reminders to the client. The link is kept sealed with SECRET_KEY (as the
    # 2FA secrets are) so a reminder can carry it; the hash above stays the lookup key.
    link_sealed: Mapped[str | None] = mapped_column(String(200))
    auto_remind: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    reminders_sent: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    last_reminder_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # ADR 0072: a checklist of what is needed, such as ["Sales invoices", "Bank
    # statement"]. Empty means a single request with no checklist.
    items: Mapped[list[str]] = mapped_column(JSON, default=list, server_default="[]")


class DocumentSchedule(Base):
    """A monthly document request for a client (ADR 0069): on day_of_month, a request
    for last month's papers is made and, where possible, emailed to the client."""

    __tablename__ = "document_schedules"

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    client_id: Mapped[int] = mapped_column(
        ForeignKey("clients.id", ondelete="CASCADE"), unique=True
    )
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    title: Mapped[str] = mapped_column(String(200))  # "{month}" becomes "Nov 2026"
    note: Mapped[str] = mapped_column(String(1000), default="")
    day_of_month: Mapped[int] = mapped_column(Integer, default=1)  # 1 to 28
    days_open: Mapped[int] = mapped_column(Integer, default=14)
    auto_remind: Mapped[bool] = mapped_column(Boolean, default=True)
    items: Mapped[list[str]] = mapped_column(JSON, default=list, server_default="[]")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_run_month: Mapped[str | None] = mapped_column(String(7))  # "2026-12"
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ClientDocument(Base):
    """A file a client sent through a document request (ADR 0067). Kept in the database,
    like ticket attachments; only signed-in staff who can see the client can open it."""

    __tablename__ = "client_documents"
    __table_args__ = (Index("ix_client_documents_unreviewed", "org_id", "reviewed_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id", ondelete="CASCADE"), index=True)
    request_id: Mapped[int | None] = mapped_column(
        ForeignKey("document_requests.id", ondelete="SET NULL"), index=True
    )
    filename: Mapped[str] = mapped_column(String(120))
    content_type: Mapped[str] = mapped_column(String(100))
    size: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    data: Mapped[bytes] = mapped_column(LargeBinary)
    sender_name: Mapped[str] = mapped_column(String(100), default="")
    sender_note: Mapped[str] = mapped_column(String(500), default="")
    # ADR 0072: which checklist item the client sent this for (None: not on the list).
    item: Mapped[str | None] = mapped_column(String(120), default=None)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # ADR 0071: a staff member looked at it. Unchecked files show in "New from clients".
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    reviewed_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), default=None
    )


class Notification(Base):
    """Something for one person to look at (ADR 0057): a task assigned to them, a comment,
    a return to review, a support reply. Shown under the bell; kept 90 days."""

    __tablename__ = "notifications"
    __table_args__ = (Index("ix_notifications_user_unread", "user_id", "read_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    kind: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(String(300), default="")
    link: Mapped[str] = mapped_column(String(60), default="")  # "task:12", "filing:3", ...
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class UserIdentity(Base):
    """A Google or Microsoft account linked to a user, for single sign-on (ADR 0047).
    Matched by the provider's stable subject, so a reused email cannot take it over."""

    __tablename__ = "user_identities"
    __table_args__ = (
        UniqueConstraint("provider", "subject", name="uq_user_identities_provider_subject"),
        UniqueConstraint("user_id", "provider", name="uq_user_identities_user_provider"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    provider: Mapped[str] = mapped_column(String(20))  # google | microsoft
    subject: Mapped[str] = mapped_column(String(255))
    email: Mapped[str] = mapped_column(String(254))  # as the provider gave it when linked
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Client(Base):
    """A taxpayer the firm files for."""

    __tablename__ = "clients"
    __table_args__ = (UniqueConstraint("org_id", "gstin", name="uq_clients_org_gstin"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(200))  # legal name
    trade_name: Mapped[str | None] = mapped_column(String(200))
    gstin: Mapped[str] = mapped_column(String(15))
    state_code: Mapped[str] = mapped_column(String(2))
    country: Mapped[str] = mapped_column(String(2), default="IN", server_default="IN")
    pan: Mapped[str | None] = mapped_column(String(10))  # from the GSTIN for India
    tan: Mapped[str | None] = mapped_column(String(10))  # set when the client deducts TDS
    filing_frequency: Mapped[str] = mapped_column(String(10), default="monthly")  # | quarterly
    contact_name: Mapped[str | None] = mapped_column(String(200))
    contact_email: Mapped[str | None] = mapped_column(String(254))
    contact_phone: Mapped[str | None] = mapped_column(String(30))
    notes: Mapped[str | None] = mapped_column(Text)
    assigned_to: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class ClientMember(Base):
    """An employee who works on a client besides its lead (Client.assigned_to). M8."""

    __tablename__ = "client_members"
    __table_args__ = (UniqueConstraint("client_id", "user_id", name="uq_client_members"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ComplianceTask(Base):
    """One piece of work for a client: a return to file, a reconciliation, a notice."""

    __tablename__ = "compliance_tasks"
    __table_args__ = (
        Index("ix_tasks_org_status_due", "org_id", "status", "due_date"),
        UniqueConstraint("client_id", "kind", "period", name="uq_tasks_client_kind_period"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(300))
    kind: Mapped[str] = mapped_column(String(20), default="other")
    # "2026-11" (month), "2026-Q3" or "FY2025-26"; free text for kind "other".
    period: Mapped[str | None] = mapped_column(String(20))
    due_date: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20), default="todo")
    priority: Mapped[str] = mapped_column(String(10), default="normal")
    assignee_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    notes: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TaskComment(Base):
    __tablename__ = "task_comments"

    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int] = mapped_column(
        ForeignKey("compliance_tasks.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Activity(Base):
    """Audit trail: who did what, for which client. Never holds invoice contents."""

    __tablename__ = "activities"
    __table_args__ = (Index("ix_activities_org_created", "org_id", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    client_id: Mapped[int | None] = mapped_column(
        ForeignKey("clients.id", ondelete="SET NULL"), index=True
    )
    task_id: Mapped[int | None] = mapped_column(
        ForeignKey("compliance_tasks.id", ondelete="SET NULL")
    )
    kind: Mapped[str] = mapped_column(String(40))  # "ask", "reconcile", "task.updated", ...
    summary: Mapped[str] = mapped_column(String(500))
    details: Mapped[dict[str, object]] = mapped_column(JSONType, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class RateEntry(Base):
    """A firm's own HSN/SAC -> GST rate list, used by the invoice rate check (M7.1).

    Kept by each firm rather than shipped with the app: rates change by notification
    and a wrong built-in rate would be worse than none.
    """

    __tablename__ = "rate_entries"
    __table_args__ = (Index("ix_rate_entries_org_code", "org_id", "code"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    code: Mapped[str] = mapped_column(String(8))  # HSN or SAC, 2-8 digits; prefixes match
    description: Mapped[str | None] = mapped_column(String(300))
    rate: Mapped[Decimal] = mapped_column(Numeric(5, 2))  # total GST %, e.g. 18.00
    effective_from: Mapped[date | None] = mapped_column(Date)
    effective_to: Mapped[date | None] = mapped_column(Date)
    source: Mapped[str | None] = mapped_column(String(300))  # e.g. notification number
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# Tables of the workspace, in creation order (used by tests that run on SQLite).
NOTICE_STATUSES = ("open", "replied", "hearing", "closed")


class Notice(Base):
    """A notice from the GST department to one of the firm's clients (M13, ADR 0037).

    Only the facts read from the notice, the firm's own summary and its reply draft are
    kept, never the uploaded file."""

    __tablename__ = "notices"
    __table_args__ = (Index("ix_notices_org_due", "org_id", "reply_due"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id", ondelete="CASCADE"), index=True)
    task_id: Mapped[int | None] = mapped_column(
        ForeignKey("compliance_tasks.id", ondelete="SET NULL")
    )
    form: Mapped[str | None] = mapped_column(String(20))  # "ASMT-10", "DRC-01", ...
    reference_no: Mapped[str | None] = mapped_column(String(60))
    din: Mapped[str | None] = mapped_column(String(30))
    issued_on: Mapped[date | None] = mapped_column(Date)
    reply_due: Mapped[date | None] = mapped_column(Date)
    period: Mapped[str | None] = mapped_column(String(60))
    amount: Mapped[Decimal | None] = mapped_column(Numeric(16, 2))  # largest amount in it
    sections: Mapped[list[str]] = mapped_column(JSONType, default=list)
    rules: Mapped[list[str]] = mapped_column(JSONType, default=list)
    summary: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(10), default="open")
    hearing_on: Mapped[date | None] = mapped_column(Date)
    reply_draft: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class Filing(Base):
    """A return prepared for one client and period, and how far it got (ADR 0039).

    Statuses run prepared -> approved -> uploaded -> filed. The return JSON is kept so it
    can be downloaded again or uploaded through a GSP; the sales register is not."""

    __tablename__ = "filings"
    __table_args__ = (
        UniqueConstraint("client_id", "form", "period", name="uq_filings_client_form_period"),
        Index("ix_filings_org_status", "org_id", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id", ondelete="CASCADE"), index=True)
    form: Mapped[str] = mapped_column(String(10), default="GSTR1")
    period: Mapped[str] = mapped_column(String(7))  # "2026-11"
    status: Mapped[str] = mapped_column(String(10), default="prepared")
    payload: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict)
    summary: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict)
    warnings: Mapped[list[str]] = mapped_column(JSONType, default=list)
    prepared_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    method: Mapped[str | None] = mapped_column(String(20))  # "portal" | "sandbox" | GSP name
    gsp_reference: Mapped[str | None] = mapped_column(String(60))
    gsp_errors: Mapped[list[str]] = mapped_column(JSONType, default=list)
    arn: Mapped[str | None] = mapped_column(String(40))
    filed_on: Mapped[date | None] = mapped_column(Date)
    filed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class FilingNote(Base):
    """A review point on a return: raised by the reviewer, answered and cleared before the
    return can be approved (ADR 0042)."""

    __tablename__ = "filing_notes"

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    filing_id: Mapped[int] = mapped_column(ForeignKey("filings.id", ondelete="CASCADE"), index=True)
    author_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    text: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(10), default="open")  # open | cleared
    response: Mapped[str | None] = mapped_column(Text)
    cleared_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    cleared_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class SupportTicket(Base):
    """A firm's request for help, answered by the people who run the platform (ADR 0049)."""

    __tablename__ = "support_tickets"

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    subject: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(20), default="question")
    priority: Mapped[str] = mapped_column(String(10), default="normal")
    # open | in_progress | waiting (on the customer) | resolved | closed
    status: Mapped[str] = mapped_column(String(20), default="open", index=True)
    assignee_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    first_response_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_customer_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_staff_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class TicketMessage(Base):
    """One message on a ticket. Internal notes are seen by platform admins only."""

    __tablename__ = "ticket_messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    ticket_id: Mapped[int] = mapped_column(
        ForeignKey("support_tickets.id", ondelete="CASCADE"), index=True
    )
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    author_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    from_platform: Mapped[bool] = mapped_column(Boolean, default=False)
    internal: Mapped[bool] = mapped_column(Boolean, default=False)
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TicketAttachment(Base):
    """A file on a support ticket (ADR 0055): a screenshot, a PDF or a spreadsheet.
    Kept in the database, at most 5 MB each and 10 per ticket."""

    __tablename__ = "ticket_attachments"

    id: Mapped[int] = mapped_column(primary_key=True)
    ticket_id: Mapped[int] = mapped_column(
        ForeignKey("support_tickets.id", ondelete="CASCADE"), index=True
    )
    message_id: Mapped[int] = mapped_column(
        ForeignKey("ticket_messages.id", ondelete="CASCADE"), index=True
    )
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    filename: Mapped[str] = mapped_column(String(120))
    content_type: Mapped[str] = mapped_column(String(100))
    size: Mapped[int] = mapped_column(Integer)
    data: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Announcement(Base):
    """A message from the people who run the platform, shown as a banner in the workspace
    of every firm, or of one firm (ADR 0050)."""

    __tablename__ = "announcements"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(120))
    body: Mapped[str] = mapped_column(Text, default="")
    level: Mapped[str] = mapped_column(String(12), default="info")  # info | warning | maintenance
    org_id: Mapped[int | None] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class FirmNote(Base):
    """A platform admin's private note about a firm (ADR 0051). Never shown to the firm."""

    __tablename__ = "firm_notes"

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    author_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    body: Mapped[str] = mapped_column(Text)
    pinned: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Plan(Base):
    """A plan the platform sells (ADR 0052). Firms point at it by key in Organization.plan."""

    __tablename__ = "plans"

    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(30), unique=True)
    name: Mapped[str] = mapped_column(String(60))
    description: Mapped[str] = mapped_column(String(300), default="")
    seat_limit: Mapped[int] = mapped_column(Integer, default=25)  # 0 = unlimited
    price_month: Mapped[int | None] = mapped_column(
        Integer
    )  # rupees, shown only; None = on request
    trial_days: Mapped[int] = mapped_column(Integer, default=0)  # for new sign-ups on this plan
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)  # new sign-ups get it
    sort: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class EmailOutbox(Base):
    """Every email the app sends, for retries and the console's Email log (ADR 0053).

    The body holds sign-in links, so it is kept only until the email is sent, and blanked
    after a day if it never is."""

    __tablename__ = "email_outbox"
    __table_args__ = (Index("ix_email_outbox_status_next", "status", "next_attempt_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int | None] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    to_addr: Mapped[str] = mapped_column(String(320))
    subject: Mapped[str] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text, default="")
    kind: Mapped[str] = mapped_column(String(30), default="other")
    status: Mapped[str] = mapped_column(String(12), default="queued")  # queued|sent|failed|gave_up
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(String(300))
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class JobRun(Base):
    """One run of a daily job (ADR 0053): history, and once-a-day reminders."""

    __tablename__ = "job_runs"
    __table_args__ = (Index("ix_job_runs_job_started", "job", "started_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    job: Mapped[str] = mapped_column(String(40))
    run_key: Mapped[str] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(10), default="running")  # running|ok|failed
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONType)
    error: Mapped[str | None] = mapped_column(String(300))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ErrorEvent(Base):
    """An unhandled server error (ADR 0053). No request body or query string is kept."""

    __tablename__ = "error_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    request_id: Mapped[str | None] = mapped_column(String(64))
    method: Mapped[str] = mapped_column(String(10))
    route: Mapped[str] = mapped_column(String(200))
    error_type: Mapped[str] = mapped_column(String(120))
    message: Mapped[str] = mapped_column(String(300), default="")
    user_id: Mapped[int | None] = mapped_column(Integer)
    org_id: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


WORKSPACE_TABLES = [
    Organization.__table__,
    User.__table__,
    UserIdentity.__table__,
    Client.__table__,
    ClientMember.__table__,
    ComplianceTask.__table__,
    TaskComment.__table__,
    Activity.__table__,
    RateEntry.__table__,
    Notice.__table__,
    Filing.__table__,
    FilingNote.__table__,
    SupportTicket.__table__,
    TicketMessage.__table__,
    Announcement.__table__,
    FirmNote.__table__,
    Plan.__table__,
    EmailOutbox.__table__,
    JobRun.__table__,
    ErrorEvent.__table__,
    UserSession.__table__,
    TicketAttachment.__table__,
    Notification.__table__,
    CalendarFeed.__table__,
    DocumentRequest.__table__,
    ClientDocument.__table__,
    DocumentSchedule.__table__,
]
