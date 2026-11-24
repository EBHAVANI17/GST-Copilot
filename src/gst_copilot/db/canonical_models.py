"""SQLAlchemy 2.0 models for Phase 1B: Canonical Financial Ledger & CDN Linking.

Defines:
- CanonicalInvoice: Authoritative, immutable promoted business invoice.
- CanonicalInvoiceLine: Line-level items of canonical invoices.
- CanonicalTaxSummary: Aggregated tax breakdown per tax rate.
- CanonicalInvoiceEvent: Append-only ledger event history.
- CanonicalInvoiceVersion: Snapshot versions for supersession.
- CreditDebitNoteLink: Relationships linking credit/debit notes to original invoices.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from gst_copilot.db.base import Base


class CanonicalInvoice(Base):
    """Authoritative canonical financial invoice promoted from approved document records."""

    __tablename__ = "canonical_invoices"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_tenant_canonical_id"),
        UniqueConstraint("tenant_id", "source_record_id", name="uq_canonical_source_record"),
        UniqueConstraint(
            "tenant_id",
            "doc_type",
            "supplier_gstin",
            "invoice_number",
            "financial_year",
            "port_code",
            "boe_number",
            "version_number",
            name="uq_canonical_record_version",
        ),
        CheckConstraint(
            "(doc_type = 'BILL_OF_ENTRY' AND port_code IS NOT NULL AND boe_number IS NOT NULL "
            "AND boe_date IS NOT NULL) OR "
            "(doc_type = 'RCM_SELF_INVOICE' AND recipient_gstin IS NOT NULL "
            "AND invoice_number IS NOT NULL AND invoice_date IS NOT NULL) OR "
            "(doc_type IN ('TAX_INVOICE', 'CREDIT_NOTE', 'DEBIT_NOTE', 'ISD_DISTRIBUTION') "
            "AND supplier_gstin IS NOT NULL AND invoice_number IS NOT NULL "
            "AND invoice_date IS NOT NULL)",
            name="chk_canonical_doc_identity",
        ),
        CheckConstraint(
            "status != 'ACTIVE' OR ("
            "(doc_type = 'BILL_OF_ENTRY' AND port_code IS NOT NULL AND boe_number IS NOT NULL "
            "AND boe_date IS NOT NULL) OR "
            "(doc_type = 'RCM_SELF_INVOICE' AND recipient_gstin IS NOT NULL "
            "AND invoice_number IS NOT NULL AND financial_year IS NOT NULL) OR "
            "(doc_type IN ('TAX_INVOICE', 'CREDIT_NOTE', 'DEBIT_NOTE', 'ISD_DISTRIBUTION') "
            "AND supplier_gstin IS NOT NULL AND invoice_number IS NOT NULL "
            "AND financial_year IS NOT NULL)"
            ")",
            name="chk_canonical_active_identity",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=func.gen_random_uuid(),
    )
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    source_record_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    doc_type: Mapped[str] = mapped_column(String(30), nullable=False)

    supplier_gstin: Mapped[str | None] = mapped_column(String(15))
    recipient_gstin: Mapped[str | None] = mapped_column(String(15))
    invoice_number: Mapped[str | None] = mapped_column(String(50))
    invoice_date: Mapped[date | None] = mapped_column(Date)
    financial_year: Mapped[str] = mapped_column(String(7), nullable=False)

    # Foreign Currency & Commercial Payable (FEMA / EDPMS)
    foreign_currency_code: Mapped[str | None] = mapped_column(String(3))
    foreign_currency_amount: Mapped[Decimal | None] = mapped_column(Numeric(15, 2))
    exchange_rate: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))

    # Customs Bill of Entry Attributes & Multi-Duty Architecture
    port_code: Mapped[str | None] = mapped_column(String(6))
    boe_number: Mapped[str | None] = mapped_column(String(30))
    boe_date: Mapped[date | None] = mapped_column(Date)
    assessable_value: Mapped[Decimal | None] = mapped_column(Numeric(15, 2))
    basic_customs_duty: Mapped[Decimal] = mapped_column(
        Numeric(15, 2), default=Decimal("0.00"), nullable=False
    )
    agriculture_infra_cess: Mapped[Decimal] = mapped_column(
        Numeric(15, 2), default=Decimal("0.00"), nullable=False
    )
    anti_dumping_duty: Mapped[Decimal] = mapped_column(
        Numeric(15, 2), default=Decimal("0.00"), nullable=False
    )
    safeguard_duty: Mapped[Decimal] = mapped_column(
        Numeric(15, 2), default=Decimal("0.00"), nullable=False
    )
    countervailing_duty: Mapped[Decimal] = mapped_column(
        Numeric(15, 2), default=Decimal("0.00"), nullable=False
    )
    social_welfare_surcharge: Mapped[Decimal] = mapped_column(
        Numeric(15, 2), default=Decimal("0.00"), nullable=False
    )
    customs_other_charges: Mapped[Decimal] = mapped_column(
        Numeric(15, 2), default=Decimal("0.00"), nullable=False
    )
    customs_igst_taxable_base: Mapped[Decimal | None] = mapped_column(Numeric(15, 2))
    customs_igst: Mapped[Decimal] = mapped_column(
        Numeric(15, 2), default=Decimal("0.00"), nullable=False
    )
    customs_compensation_cess: Mapped[Decimal] = mapped_column(
        Numeric(15, 2), default=Decimal("0.00"), nullable=False
    )
    total_customs_duty_payable: Mapped[Decimal | None] = mapped_column(Numeric(15, 2))
    total_landed_cost: Mapped[Decimal | None] = mapped_column(Numeric(15, 2))
    is_warehoused_goods_sale: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    in_bond_transaction_value: Mapped[Decimal | None] = mapped_column(Numeric(15, 2))
    provisional_assessment_status: Mapped[str] = mapped_column(
        String(20), default="FINAL", nullable=False
    )

    # Statutory Tax Dimensions & Financial Valuation
    place_of_supply: Mapped[str] = mapped_column(String(2), nullable=False)
    taxability: Mapped[str] = mapped_column(String(30), nullable=False)
    liability_mechanism: Mapped[str] = mapped_column(String(30), nullable=False)
    taxable_value: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False)
    cgst: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False)
    sgst: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False)
    utgst: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False)
    igst: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False)
    cess: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False)
    round_off: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), default=Decimal("0.00"), nullable=False
    )
    invoice_total: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False)

    # Immutability, Versioning & Audit Provenance
    version_number: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    status: Mapped[str] = mapped_column(String(30), default="ACTIVE", nullable=False)
    superseded_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    promoted_by: Mapped[str] = mapped_column(String(64), nullable=False)
    promoted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class CanonicalInvoiceLine(Base):
    """Line-level goods and services breakdown on canonical invoices."""

    __tablename__ = "canonical_invoice_lines"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "canonical_id", "line_number", name="uq_tenant_canonical_line"
        ),
        CheckConstraint(
            "(igst = 0.00) OR (cgst = 0.00 AND sgst = 0.00 AND utgst = 0.00)",
            name="chk_can_line_tax_mutual_exclusion",
        ),
        CheckConstraint(
            "(sgst = 0.00) OR (utgst = 0.00)",
            name="chk_can_line_sgst_utgst_mutual_exclusion",
        ),
        CheckConstraint(
            "(cgst = sgst AND utgst = 0.00) OR "
            "(cgst = utgst AND sgst = 0.00) OR "
            "(cgst = 0.00 AND sgst = 0.00 AND utgst = 0.00)",
            name="chk_can_line_cgst_parity",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=func.gen_random_uuid(),
    )
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    canonical_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("canonical_invoices.id", ondelete="RESTRICT"), nullable=False
    )
    line_number: Mapped[int] = mapped_column(Integer, nullable=False)
    hsn_sac: Mapped[str | None] = mapped_column(String(10))
    description: Mapped[str | None] = mapped_column(Text)
    quantity: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))
    unit_price: Mapped[Decimal | None] = mapped_column(Numeric(15, 4))
    taxable_value: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False)
    tax_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    cgst: Mapped[Decimal] = mapped_column(Numeric(15, 2), default=Decimal("0.00"), nullable=False)
    sgst: Mapped[Decimal] = mapped_column(Numeric(15, 2), default=Decimal("0.00"), nullable=False)
    utgst: Mapped[Decimal] = mapped_column(Numeric(15, 2), default=Decimal("0.00"), nullable=False)
    igst: Mapped[Decimal] = mapped_column(Numeric(15, 2), default=Decimal("0.00"), nullable=False)
    cess: Mapped[Decimal] = mapped_column(Numeric(15, 2), default=Decimal("0.00"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class CanonicalTaxSummary(Base):
    """Aggregated tax values partitioned by tax rate for statutory return generation."""

    __tablename__ = "canonical_tax_summaries"
    __table_args__ = (
        UniqueConstraint("tenant_id", "canonical_id", "tax_rate", name="uq_tenant_rate_summary"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=func.gen_random_uuid(),
    )
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    canonical_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("canonical_invoices.id", ondelete="RESTRICT"), nullable=False
    )
    tax_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    taxable_value: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False)
    cgst: Mapped[Decimal] = mapped_column(Numeric(15, 2), default=Decimal("0.00"), nullable=False)
    sgst: Mapped[Decimal] = mapped_column(Numeric(15, 2), default=Decimal("0.00"), nullable=False)
    utgst: Mapped[Decimal] = mapped_column(Numeric(15, 2), default=Decimal("0.00"), nullable=False)
    igst: Mapped[Decimal] = mapped_column(Numeric(15, 2), default=Decimal("0.00"), nullable=False)
    cess: Mapped[Decimal] = mapped_column(Numeric(15, 2), default=Decimal("0.00"), nullable=False)


class CanonicalInvoiceEvent(Base):
    """Immutable audit trail for canonical lifecycle events (PROMOTED, SUPERSEDED, CANCELLED)."""

    __tablename__ = "canonical_invoice_events"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=func.gen_random_uuid(),
    )
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    canonical_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("canonical_invoices.id", ondelete="RESTRICT"), nullable=False
    )
    event_type: Mapped[str] = mapped_column(String(50), nullable=False)
    performed_by: Mapped[str] = mapped_column(String(64), nullable=False)
    event_payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class CanonicalInvoiceVersion(Base):
    """Immutable full snapshot version of a canonical invoice during supersession."""

    __tablename__ = "canonical_invoice_versions"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "canonical_id", "version_number", name="uq_tenant_version_record"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=func.gen_random_uuid(),
    )
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    canonical_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("canonical_invoices.id", ondelete="RESTRICT"), nullable=False
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    ledger_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    change_reason: Mapped[str] = mapped_column(Text, nullable=False)
    created_by: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class CreditDebitNoteLink(Base):
    """Bidirectional relation linking Credit/Debit Notes to parent original invoices."""

    __tablename__ = "credit_debit_note_links"
    __table_args__ = (
        UniqueConstraint(
            "note_canonical_id",
            "original_invoice_number",
            "original_supplier_gstin",
            name="uq_note_original_link",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=func.gen_random_uuid(),
    )
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    note_canonical_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("canonical_invoices.id", ondelete="RESTRICT"), nullable=False
    )
    original_canonical_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("canonical_invoices.id", ondelete="RESTRICT")
    )
    original_invoice_number: Mapped[str] = mapped_column(String(50), nullable=False)
    original_invoice_date: Mapped[date | None] = mapped_column(Date)
    original_supplier_gstin: Mapped[str] = mapped_column(String(15), nullable=False)
    reason_code: Mapped[str] = mapped_column(String(30), nullable=False)
    match_status: Mapped[str] = mapped_column(String(30), default="UNLINKED", nullable=False)
    matched_by: Mapped[str | None] = mapped_column(String(64))
    matched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
