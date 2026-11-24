"""SQLAlchemy 2.0 models for Phase 1A Document Intelligence.

Covers:
- Reference registries: DutyHeadRegistry, DutyHeadRuleVersion, CustomsDutyApplicability,
  DutyHeadTenantLegalState, UnitOfMeasure, TenantGstinAnnualReturn.
- Document master & versions: PhysicalDocument, DocumentVersion.
- Document records & extractions: DocumentRecord, DocumentRecordLine, DocumentLineTaxComponent,
  DocumentRecordTaxComponent, DocumentFieldCandidate, DocumentFieldCorrection.
- Customs consignments & ex-bond ledger: CustomsBondedConsignment, CustomsBondedConsignmentVersion,
  CustomsConsignmentLine, CustomsConsignmentDutyComponent, CustomsClearanceAllocation,
  DocumentWarehousingSale.
- Observability & diagnostics: DocumentValidationIssue, DocumentAuditLog.
"""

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
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from gst_copilot.db.base import Base


class DutyHeadRegistry(Base):
    """Statutory registry of tax and duty heads."""

    __tablename__ = "duty_head_registry"
    __table_args__ = (
        UniqueConstraint("legacy_alias", name="chk_legacy_alias_unique"),
        CheckConstraint(
            "duty_class IN ('GST', 'GST_CESS', 'CUSTOMS_DUTY', 'CUSTOMS_SURCHARGE', "
            "'CUSTOMS_CESS', 'TRADE_REMEDY', 'RESIDUAL')",
            name="chk_duty_class",
        ),
        CheckConstraint(
            "legal_verification_state IN ('DESIGNED', 'SPECIFIED', 'STATICALLY_REVIEWED', "
            "'LEGAL_VERIFICATION_PENDING', 'UNRESOLVED', 'VERIFIED_APPLICABLE')",
            name="chk_registry_legal_state",
        ),
        CheckConstraint("char_length(duty_code) BETWEEN 3 AND 40", name="chk_duty_code_width"),
    )

    duty_code: Mapped[str] = mapped_column(String(40), primary_key=True)
    legacy_alias: Mapped[str | None] = mapped_column(String(30))
    duty_class: Mapped[str] = mapped_column(String(30), nullable=False)
    statutory_instrument: Mapped[str] = mapped_column(Text, nullable=False)
    is_supported_phase_1a: Mapped[bool] = mapped_column(Boolean, nullable=False)
    legal_verification_state: Mapped[str] = mapped_column(String(30), nullable=False)


class DutyHeadRuleVersion(Base):
    """Tenant-scoped versioned duty calculation rules."""

    __tablename__ = "duty_head_rule_versions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "duty_code", "version_number", name="uq_rule_version"),
        UniqueConstraint("tenant_id", "id", name="uq_rule_version_id"),
        CheckConstraint(
            "rate_basis IN ('AD_VALOREM', 'SPECIFIC', 'COMPOUND', 'NOT_APPLICABLE')",
            name="chk_rate_basis",
        ),
        CheckConstraint(
            "verification_status IN ('DESIGNED', 'SPECIFIED', 'STATICALLY_REVIEWED', "
            "'LEGAL_VERIFICATION_PENDING', 'UNRESOLVED', 'VERIFIED_APPLICABLE')",
            name="chk_rule_ver_status",
        ),
        CheckConstraint("version_number >= 1", name="chk_rule_version_number"),
        CheckConstraint(
            "effective_to IS NULL OR effective_to >= effective_from",
            name="chk_rule_effective_window",
        ),
        CheckConstraint(
            "rate_basis = 'NOT_APPLICABLE' OR rate_value IS NOT NULL",
            name="chk_rule_amount_requires_rate",
        ),
        CheckConstraint(
            "verification_status <> 'STATICALLY_REVIEWED' OR "
            "(gazette_ref IS NOT NULL AND reviewed_by IS NOT NULL)",
            name="chk_rule_verified_requires_evidence",
        ),
        CheckConstraint(
            "verification_status <> 'VERIFIED_APPLICABLE' OR "
            "(legal_opinion_ref IS NOT NULL AND legal_opinion_date IS NOT NULL "
            "AND legal_verifier_id IS NOT NULL)",
            name="chk_rule_legal_opinion_required",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=func.gen_random_uuid(),
    )
    tenant_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False
    )
    duty_code: Mapped[str] = mapped_column(
        String(40), ForeignKey("duty_head_registry.duty_code", ondelete="RESTRICT"), nullable=False
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date | None] = mapped_column(Date)
    rate_basis: Mapped[str] = mapped_column(String(20), nullable=False)
    rate_value: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))
    base_components: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list, nullable=False)
    exclusion_components: Mapped[list[str]] = mapped_column(
        ARRAY(Text), default=list, nullable=False
    )
    notification_ref: Mapped[str | None] = mapped_column(String(120))
    gazette_ref: Mapped[str | None] = mapped_column(Text)
    verification_status: Mapped[str] = mapped_column(String(30), nullable=False)
    reviewed_by: Mapped[str | None] = mapped_column(String(64))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    legal_opinion_ref: Mapped[str | None] = mapped_column(Text)
    legal_opinion_date: Mapped[date | None] = mapped_column(Date)
    legal_verifier_id: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class CustomsDutyApplicability(Base):
    """HSN-to-duty rule mappings across effective date windows."""

    __tablename__ = "customs_duty_applicability"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "hsn_prefix", "duty_code", "effective_from", name="uq_hsn_duty_window"
        ),
        CheckConstraint(
            "applicability IN ('APPLICABLE', 'VERIFIED_ZERO', 'NOT_APPLICABLE', "
            "'EXEMPT_BY_NOTIFICATION')",
            name="chk_applicability",
        ),
        CheckConstraint(
            "effective_to IS NULL OR effective_to >= effective_from",
            name="chk_applicability_window",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=func.gen_random_uuid(),
    )
    tenant_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False
    )
    hsn_prefix: Mapped[str] = mapped_column(String(8), nullable=False)
    duty_code: Mapped[str] = mapped_column(
        String(40), ForeignKey("duty_head_registry.duty_code", ondelete="RESTRICT"), nullable=False
    )
    rule_version_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    applicability: Mapped[str] = mapped_column(String(30), nullable=False)
    notification_entry: Mapped[str | None] = mapped_column(String(120))
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date | None] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class DutyHeadTenantLegalState(Base):
    """Tenant-scoped aggregate legal verification status per duty head."""

    __tablename__ = "duty_head_tenant_legal_state"
    __table_args__ = (
        CheckConstraint(
            "aggregate_state IN ('DESIGNED', 'SPECIFIED', 'STATICALLY_REVIEWED', "
            "'LEGAL_VERIFICATION_PENDING', 'UNRESOLVED', 'VERIFIED_APPLICABLE')",
            name="chk_tenant_legal_state",
        ),
    )

    tenant_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("tenants.id", ondelete="RESTRICT"), primary_key=True
    )
    duty_code: Mapped[str] = mapped_column(
        String(40),
        ForeignKey("duty_head_registry.duty_code", ondelete="RESTRICT"),
        primary_key=True,
    )
    aggregate_state: Mapped[str] = mapped_column(String(30), nullable=False)
    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class UnitOfMeasure(Base):
    """Conversion factors and precision specifications for UoMs."""

    __tablename__ = "unit_of_measure"
    __table_args__ = (
        CheckConstraint("dimension IN ('MASS', 'VOLUME', 'COUNT')", name="chk_uom_dimension"),
        CheckConstraint("factor_to_canonical > 0", name="chk_uom_factor"),
        CheckConstraint("precision_scale BETWEEN 0 AND 6", name="chk_uom_precision"),
        CheckConstraint(
            "verification_state IN ('DESIGNED', 'SPECIFIED', 'STATICALLY_REVIEWED', 'UNRESOLVED')",
            name="chk_uom_verification_state",
        ),
    )

    uom_code: Mapped[str] = mapped_column(String(10), primary_key=True)
    dimension: Mapped[str] = mapped_column(String(10), nullable=False)
    factor_to_canonical: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    canonical_uom: Mapped[str] = mapped_column(String(10), nullable=False)
    precision_scale: Mapped[int] = mapped_column(Integer, default=6, nullable=False)
    source: Mapped[str] = mapped_column(Text, nullable=False)
    verification_state: Mapped[str] = mapped_column(String(30), nullable=False)


class TenantGstinAnnualReturn(Base):
    """Track filed GSTR-9 / GSTR-9C annual returns for Section 16(4) cutoffs."""

    __tablename__ = "tenant_gstin_annual_returns"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_tenant_return_id"),
        UniqueConstraint(
            "tenant_id",
            "recipient_gstin",
            "financial_year",
            "return_type",
            name="uq_tenant_gstin_fy_return",
        ),
        CheckConstraint("financial_year ~ '^\\d{4}-\\d{2}$'", name="chk_valid_fy_format"),
        CheckConstraint(
            "return_type IN ('GSTR9', 'GSTR9C', 'GSTR4')", name="chk_valid_return_type"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=func.gen_random_uuid(),
    )
    tenant_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False
    )
    recipient_gstin: Mapped[str] = mapped_column(String(15), nullable=False)
    financial_year: Mapped[str] = mapped_column(String(7), nullable=False)
    return_type: Mapped[str] = mapped_column(
        String(10), default="GSTR9", server_default="GSTR9", nullable=False
    )
    filing_date: Mapped[date] = mapped_column(Date, nullable=False)
    arn: Mapped[str] = mapped_column(String(15), nullable=False)
    verification_source: Mapped[str] = mapped_column(String(30), nullable=False)
    verification_status: Mapped[str] = mapped_column(
        String(30), default="VERIFIED", server_default="VERIFIED", nullable=False
    )
    verified_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    verified_by: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class PhysicalDocument(Base):
    """Uploaded physical master file record."""

    __tablename__ = "documents"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_tenant_document_id"),
        UniqueConstraint("tenant_id", "file_hash_sha256", name="uq_tenant_doc_hash"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=func.gen_random_uuid(),
    )
    tenant_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False
    )
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    file_hash_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    storage_uri: Mapped[str] = mapped_column(String(512), nullable=False)
    storage_backend: Mapped[str] = mapped_column(
        String(20), default="MINIO", server_default="MINIO", nullable=False
    )
    s3_version_id: Mapped[str | None] = mapped_column(String(128))
    mime_type: Mapped[str] = mapped_column(String(100), nullable=False)
    byte_size: Mapped[int] = mapped_column(Integer, nullable=False)
    doc_category: Mapped[str] = mapped_column(String(30), nullable=False)
    processing_status: Mapped[str] = mapped_column(
        String(30), default="UPLOADED", server_default="UPLOADED", nullable=False
    )
    record_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    created_by: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class DocumentVersion(Base):
    """Immutable version chain for document contents."""

    __tablename__ = "document_versions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_tenant_document_version_id"),
        UniqueConstraint(
            "tenant_id", "document_id", "version_number", name="uq_tenant_document_version"
        ),
        CheckConstraint("version_number >= 1", name="chk_doc_version_number"),
        CheckConstraint(
            "source IN ('UPLOAD', 'REEXTRACTION', 'AMENDMENT')", name="chk_doc_version_source"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=func.gen_random_uuid(),
    )
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    document_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    s3_version_id: Mapped[str | None] = mapped_column(String(128))
    source: Mapped[str] = mapped_column(String(20), nullable=False)
    supersedes_version_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class DocumentRecord(Base):
    """Financial invoice, credit/debit note, or Bill of Entry header record."""

    __tablename__ = "document_records"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_tenant_record_id"),
        UniqueConstraint("document_id", "record_index", name="uq_doc_record"),
        CheckConstraint("financial_year ~ '^\\d{4}-\\d{2}$'", name="chk_doc_record_financial_year"),
        CheckConstraint(
            "processing_status IN ('EXTRACTED', 'VALIDATING', 'VALIDATED', 'NEEDS_REVIEW', "
            "'SIGNED_OFF', 'APPROVED', 'DUPLICATE_REVIEW', 'REJECTED')",
            name="chk_doc_record_processing_status",
        ),
        CheckConstraint(
            "provisional_assessment_status IN ('FINAL', 'PROVISIONAL', 'FINALIZED')",
            name="chk_doc_record_provisional_status",
        ),
        CheckConstraint(
            "processing_status <> 'DUPLICATE_REVIEW' OR duplicate_review_notes IS NOT NULL",
            name="chk_duplicate_review_requires_notes",
        ),
        CheckConstraint(
            "round_off IS NULL OR (round_off >= -1.00 AND round_off <= 1.00)",
            name="chk_doc_record_commercial_round_off",
        ),
        CheckConstraint(
            "extracted_round_off IS NULL OR "
            "(extracted_round_off >= -1.00 AND extracted_round_off <= 1.00)",
            name="chk_doc_record_extracted_round_off",
        ),
        CheckConstraint(
            "boe_total_semantic_type IS NULL OR boe_total_semantic_type IN ("
            "'ICEGATE_DUTY_OUTLAY', 'ASSESSABLE_VALUE', 'FOREIGN_COMMERCIAL_DEBT', "
            "'TOTAL_LANDED_COST', 'UNKNOWN_OR_AMBIGUOUS')",
            name="chk_doc_record_boe_semantic_type",
        ),
        CheckConstraint(
            "warehousing_clearance_type IN ('DIRECT_HOME_CONSUMPTION', 'INTO_BOND', "
            "'EX_BOND_FULL', 'EX_BOND_PARTIAL')",
            name="chk_doc_record_warehousing_type",
        ),
        CheckConstraint(
            "record_category <> 'BILL_OF_ENTRY' OR ("
            "(cgst IS NULL OR cgst = 0.00) AND (sgst IS NULL OR sgst = 0.00) "
            "AND (utgst IS NULL OR utgst = 0.00))",
            name="chk_boe_excludes_domestic_taxes",
        ),
        CheckConstraint(
            "signed_off_by IS NULL OR approved_by IS NULL OR signed_off_by != approved_by",
            name="chk_four_eyes_distinct",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=func.gen_random_uuid(),
    )
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    document_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    source_document_version_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    record_index: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    source_section: Mapped[str] = mapped_column(String(30), default="DEFAULT", nullable=False)
    record_category: Mapped[str] = mapped_column(String(30), nullable=False)
    processing_status: Mapped[str] = mapped_column(String(30), default="EXTRACTED", nullable=False)
    overall_confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))

    supplier_gstin: Mapped[str | None] = mapped_column(String(15))
    recipient_gstin: Mapped[str | None] = mapped_column(String(15))
    invoice_number: Mapped[str | None] = mapped_column(String(50))
    invoice_date: Mapped[date | None] = mapped_column(Date)
    financial_year: Mapped[str] = mapped_column(String(7), nullable=False)
    place_of_supply: Mapped[str | None] = mapped_column(String(2))

    foreign_currency_code: Mapped[str | None] = mapped_column(String(3))
    foreign_currency_amount: Mapped[Decimal | None] = mapped_column(Numeric(15, 2))
    exchange_rate: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))
    exchange_rate_source: Mapped[str | None] = mapped_column(String(120))
    exchange_rate_date: Mapped[date | None] = mapped_column(Date)

    port_code: Mapped[str | None] = mapped_column(String(6))
    boe_number: Mapped[str | None] = mapped_column(String(30))
    boe_date: Mapped[date | None] = mapped_column(Date)
    assessable_value: Mapped[Decimal | None] = mapped_column(Numeric(15, 2))
    basic_customs_duty: Mapped[Decimal | None] = mapped_column(Numeric(15, 2))
    agriculture_infra_cess: Mapped[Decimal | None] = mapped_column(Numeric(15, 2))
    anti_dumping_duty: Mapped[Decimal | None] = mapped_column(Numeric(15, 2))
    safeguard_duty: Mapped[Decimal | None] = mapped_column(Numeric(15, 2))
    countervailing_duty: Mapped[Decimal | None] = mapped_column(Numeric(15, 2))
    social_welfare_surcharge: Mapped[Decimal | None] = mapped_column(Numeric(15, 2))
    national_calamity_contingent_duty: Mapped[Decimal | None] = mapped_column(Numeric(15, 2))
    other_statutory_customs_levies: Mapped[Decimal | None] = mapped_column(Numeric(15, 2))
    commercial_port_terminal_charges: Mapped[Decimal | None] = mapped_column(Numeric(15, 2))
    customs_other_charges: Mapped[Decimal | None] = mapped_column(Numeric(15, 2))
    customs_igst_taxable_base: Mapped[Decimal | None] = mapped_column(Numeric(15, 2))
    igst: Mapped[Decimal | None] = mapped_column(Numeric(15, 2))
    customs_compensation_cess: Mapped[Decimal | None] = mapped_column(Numeric(15, 2))
    total_customs_duty_payable: Mapped[Decimal | None] = mapped_column(Numeric(15, 2))
    total_landed_cost: Mapped[Decimal | None] = mapped_column(Numeric(15, 2))

    boe_total_semantic_type: Mapped[str | None] = mapped_column(String(30))
    boe_total_source_document: Mapped[str | None] = mapped_column(String(50))
    boe_total_provenance_verified: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    boe_total_candidate_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    boe_total_source_page: Mapped[int | None] = mapped_column(Integer)
    boe_total_bounding_box: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    boe_total_verified_by: Mapped[str | None] = mapped_column(String(64))
    boe_total_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    boe_total_verification_decision: Mapped[str | None] = mapped_column(String(20))

    is_warehoused_goods_sale: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    consignment_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    consignment_version_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    in_bond_transaction_value: Mapped[Decimal | None] = mapped_column(Numeric(15, 2))
    allocation_method: Mapped[str | None] = mapped_column(String(30))
    into_bond_boe_number: Mapped[str | None] = mapped_column(String(30))
    into_bond_boe_date: Mapped[date | None] = mapped_column(Date)
    into_bond_port_code: Mapped[str | None] = mapped_column(String(6))
    warehousing_clearance_type: Mapped[str] = mapped_column(
        String(20), default="DIRECT_HOME_CONSUMPTION", nullable=False
    )
    cleared_quantity: Mapped[Decimal | None] = mapped_column(Numeric(18, 6))
    quantity_uom: Mapped[str | None] = mapped_column(String(10))
    canonical_cleared_quantity: Mapped[Decimal | None] = mapped_column(Numeric(18, 6))
    last_sale_invoice_number: Mapped[str | None] = mapped_column(String(50))
    last_sale_invoice_date: Mapped[date | None] = mapped_column(Date)
    last_sale_seller_name: Mapped[str | None] = mapped_column(String(150))
    in_bond_sale_chain_depth: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    provisional_assessment_status: Mapped[str] = mapped_column(
        String(20), default="FINAL", nullable=False
    )
    provisional_pd_bond_reference: Mapped[str | None] = mapped_column(String(100))
    final_assessment_order_number: Mapped[str | None] = mapped_column(String(100))
    final_assessment_date: Mapped[date | None] = mapped_column(Date)
    differential_duty_amount: Mapped[Decimal | None] = mapped_column(Numeric(15, 2))

    gstr2b_itc_available: Mapped[str | None] = mapped_column(String(5))
    gstr2b_ineligibility_reason: Mapped[str | None] = mapped_column(Text)
    supplier_filing_date: Mapped[date | None] = mapped_column(Date)
    gstr1_filing_period: Mapped[str | None] = mapped_column(String(7))
    original_invoice_number: Mapped[str | None] = mapped_column(String(50))
    original_invoice_date: Mapped[date | None] = mapped_column(Date)
    recipient_itc_eligibility: Mapped[str | None] = mapped_column(String(35))

    recipient_gstr9_return_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    recipient_gstr9_filed_date: Mapped[date | None] = mapped_column(Date)
    recipient_gstr9_filing_status: Mapped[str | None] = mapped_column(String(30))
    recipient_gstr9_arn: Mapped[str | None] = mapped_column(String(15))
    recipient_gstr9_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    recipient_gstr9_verified_by: Mapped[str | None] = mapped_column(String(64))

    cancellation_order_date: Mapped[date | None] = mapped_column(Date)
    effective_cancellation_date: Mapped[date | None] = mapped_column(Date)
    revocation_order_date: Mapped[date | None] = mapped_column(Date)
    revocation_order_number: Mapped[str | None] = mapped_column(String(50))
    revocation_restoration_effective_date: Mapped[date | None] = mapped_column(Date)
    section_39_claim_filing_date: Mapped[date | None] = mapped_column(Date)

    statutory_retention_due_date: Mapped[date | None] = mapped_column(Date)
    is_under_dispute_or_proceeding: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    proceeding_reference: Mapped[str | None] = mapped_column(Text)
    disposal_order_date: Mapped[date | None] = mapped_column(Date)
    retention_until_date: Mapped[date | None] = mapped_column(Date)
    disposal_order_number: Mapped[str | None] = mapped_column(String(100))
    disposal_proceeding_authority: Mapped[str | None] = mapped_column(String(100))
    disposal_order_pdf_sha256: Mapped[str | None] = mapped_column(String(64))
    disposal_verified_by: Mapped[str | None] = mapped_column(String(64))
    disposal_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    taxability: Mapped[str | None] = mapped_column(String(30))
    liability_mechanism: Mapped[str | None] = mapped_column(String(30))
    supplier_status: Mapped[str | None] = mapped_column(String(30))
    supply_context: Mapped[str | None] = mapped_column(String(30))
    tax_payment_route: Mapped[str | None] = mapped_column(String(30))

    taxable_value: Mapped[Decimal | None] = mapped_column(Numeric(15, 2))
    cgst: Mapped[Decimal | None] = mapped_column(Numeric(15, 2))
    sgst: Mapped[Decimal | None] = mapped_column(Numeric(15, 2))
    utgst: Mapped[Decimal | None] = mapped_column(Numeric(15, 2))
    cess: Mapped[Decimal | None] = mapped_column(Numeric(15, 2))
    extracted_round_off: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    calculated_residual: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    round_off: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    invoice_total: Mapped[Decimal | None] = mapped_column(Numeric(15, 2))

    approved_snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSONB)

    reviewed_by: Mapped[str | None] = mapped_column(String(64))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    signed_off_by: Mapped[str | None] = mapped_column(String(64))
    signed_off_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_by: Mapped[str | None] = mapped_column(String(64))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approval_reason: Mapped[str | None] = mapped_column(Text)
    approval_idempotency_key: Mapped[str | None] = mapped_column(String(64))
    approval_request_hash: Mapped[str | None] = mapped_column(String(71))
    duplicate_review_notes: Mapped[str | None] = mapped_column(Text)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class DocumentRecordLine(Base):
    """Line item on an extracted financial document record."""

    __tablename__ = "document_record_lines"
    __table_args__ = (
        UniqueConstraint("tenant_id", "record_id", "line_number", name="uq_tenant_record_line"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=func.gen_random_uuid(),
    )
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    record_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    line_number: Mapped[int] = mapped_column(Integer, nullable=False)
    hsn_sac: Mapped[str | None] = mapped_column(String(10))
    description: Mapped[str | None] = mapped_column(Text)
    quantity: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))
    unit_price: Mapped[Decimal | None] = mapped_column(Numeric(15, 4))
    taxable_value: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False)
    tax_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    cgst: Mapped[Decimal | None] = mapped_column(Numeric(15, 2))
    sgst: Mapped[Decimal | None] = mapped_column(Numeric(15, 2))
    utgst: Mapped[Decimal | None] = mapped_column(Numeric(15, 2))
    igst: Mapped[Decimal | None] = mapped_column(Numeric(15, 2))
    cess: Mapped[Decimal | None] = mapped_column(Numeric(15, 2))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class DocumentLineTaxComponent(Base):
    """Line-level individual statutory tax component breakdown."""

    __tablename__ = "document_line_tax_components"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "record_id",
            "line_number",
            "component_type",
            "tax_rate",
            name="uq_tenant_line_tax_comp",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=func.gen_random_uuid(),
    )
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    record_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    line_number: Mapped[int] = mapped_column(Integer, nullable=False)
    component_type: Mapped[str] = mapped_column(String(40), nullable=False)
    printed_amount_raw: Mapped[str | None] = mapped_column(Text)
    normalized_amount: Mapped[Decimal | None] = mapped_column(Numeric(15, 2))
    confirmed_amount: Mapped[Decimal | None] = mapped_column(Numeric(15, 2))
    tax_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    legal_rule_version_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    evidence_reference: Mapped[str | None] = mapped_column(Text)
    is_inferred: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class DocumentRecordTaxComponent(Base):
    """Header-level summarized statutory tax component breakdown."""

    __tablename__ = "document_record_tax_components"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "record_id", "component_type", "tax_rate", name="uq_tenant_tax_comp"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=func.gen_random_uuid(),
    )
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    record_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    component_type: Mapped[str] = mapped_column(String(40), nullable=False)
    printed_amount_raw: Mapped[str | None] = mapped_column(Text)
    normalized_amount: Mapped[Decimal | None] = mapped_column(Numeric(15, 2))
    confirmed_amount: Mapped[Decimal | None] = mapped_column(Numeric(15, 2))
    tax_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    legal_rule_version_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    evidence_reference: Mapped[str | None] = mapped_column(Text)
    is_inferred: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    inference_provenance: Mapped[str | None] = mapped_column(Text)
    confirmed_by: Mapped[str | None] = mapped_column(String(64))
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class DocumentFieldCandidate(Base):
    """Candidate OCR / parsed extraction evidence with confidence and bounding boxes."""

    __tablename__ = "document_field_candidates"
    __table_args__ = (UniqueConstraint("tenant_id", "id", name="uq_tenant_field_candidate"),)

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=func.gen_random_uuid(),
    )
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    record_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    document_version_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    field_name: Mapped[str] = mapped_column(String(50), nullable=False)
    raw_value: Mapped[str | None] = mapped_column(Text)
    normalized_value: Mapped[str | None] = mapped_column(Text)
    confidence: Mapped[Decimal] = mapped_column(Numeric(5, 4), nullable=False)
    page_number: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    bounding_box: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    source_coordinate: Mapped[str | None] = mapped_column(String(50))
    ocr_source: Mapped[str] = mapped_column(String(30), nullable=False)
    is_inferred: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    inference_rule: Mapped[str | None] = mapped_column(String(100))
    verification_decision: Mapped[str] = mapped_column(
        String(20), default="PENDING", nullable=False
    )
    verification_decided_by: Mapped[str | None] = mapped_column(String(64))
    verification_decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class DocumentFieldCorrection(Base):
    """Audit trail of human reviewer overrides on extracted field values."""

    __tablename__ = "document_field_corrections"
    __table_args__ = (UniqueConstraint("tenant_id", "id", name="uq_tenant_correction_id"),)

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=func.gen_random_uuid(),
    )
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    record_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    field_name: Mapped[str] = mapped_column(String(50), nullable=False)
    original_extracted_value: Mapped[str | None] = mapped_column(Text)
    corrected_value: Mapped[str] = mapped_column(Text, nullable=False)
    correction_reason: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_reference: Mapped[str | None] = mapped_column(Text)
    corrected_by: Mapped[str] = mapped_column(String(64), nullable=False)
    corrected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class CustomsBondedConsignment(Base):
    """Customs Act 1962 s.59 Into-Bond consignment master."""

    __tablename__ = "customs_bonded_consignments"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_tenant_consignment_id"),
        UniqueConstraint(
            "tenant_id",
            "into_bond_port_code",
            "into_bond_boe_number",
            "into_bond_boe_date",
            name="uq_tenant_into_bond_boe",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=func.gen_random_uuid(),
    )
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    into_bond_record_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    into_bond_boe_number: Mapped[str] = mapped_column(String(30), nullable=False)
    into_bond_boe_date: Mapped[date] = mapped_column(Date, nullable=False)
    into_bond_port_code: Mapped[str] = mapped_column(String(6), nullable=False)
    consignment_status: Mapped[str] = mapped_column(String(20), default="ACTIVE", nullable=False)
    current_version_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    created_by: Mapped[str] = mapped_column(String(64), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class CustomsBondedConsignmentVersion(Base):
    """Immutable assessment version for a customs bonded consignment."""

    __tablename__ = "customs_bonded_consignment_versions"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "consignment_id", "version_number", name="uq_tenant_cons_version"
        ),
        UniqueConstraint("tenant_id", "id", name="uq_tenant_cons_version_id"),
        UniqueConstraint("tenant_id", "consignment_id", "id", name="uq_tenant_cons_version_scope"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=func.gen_random_uuid(),
    )
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    consignment_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    assessment_status: Mapped[str] = mapped_column(
        String(20), default="PROVISIONAL", nullable=False
    )
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    canonical_uom: Mapped[str] = mapped_column(String(10), nullable=False)
    original_quantity: Mapped[Decimal | None] = mapped_column(Numeric(18, 6))
    original_uom: Mapped[str | None] = mapped_column(String(10))
    cif_assessable_value: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False)
    source_boe_version_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    supersedes_version_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    effective_from: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    evidence_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    created_by: Mapped[str] = mapped_column(String(64), nullable=False)


class CustomsConsignmentLine(Base):
    """Line items declared on into-bond consignment assessment."""

    __tablename__ = "customs_consignment_lines"

    tenant_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    consignment_version_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    line_number: Mapped[int] = mapped_column(Integer, primary_key=True)
    hsn_code: Mapped[str] = mapped_column(String(8), nullable=False)
    goods_description: Mapped[str] = mapped_column(Text, nullable=False)
    line_quantity: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    quantity_uom: Mapped[str] = mapped_column(String(10), nullable=False)
    assessable_value: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False)


class CustomsConsignmentDutyComponent(Base):
    """Duty components assessed on into-bond consignment version."""

    __tablename__ = "customs_consignment_duty_components"

    tenant_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    consignment_version_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    duty_code: Mapped[str] = mapped_column(String(40), primary_key=True)
    line_number: Mapped[int | None] = mapped_column(Integer)
    confirmed_amount: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False)
    rate_basis: Mapped[str | None] = mapped_column(String(20))
    rate_value: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))
    rule_version_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    amount_origin: Mapped[str] = mapped_column(String(30), nullable=False)
    verification_status: Mapped[str] = mapped_column(String(30), nullable=False)


class CustomsClearanceAllocation(Base):
    """Append-only ex-bond clearance allocation ledger entry."""

    __tablename__ = "customs_clearance_allocations"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_tenant_clearance_allocation"),
        UniqueConstraint(
            "tenant_id", "allocation_idempotency_key", name="uq_tenant_allocation_idempotency"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=func.gen_random_uuid(),
    )
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    consignment_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    consignment_version_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    ex_bond_record_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    sale_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    allocation_kind: Mapped[str] = mapped_column(String(10), nullable=False)
    reverses_allocation_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    cleared_quantity: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    quantity_uom: Mapped[str] = mapped_column(String(10), nullable=False)
    canonical_cleared_quantity: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    apportionment_ratio: Mapped[Decimal] = mapped_column(Numeric(18, 12), nullable=False)
    allocated_section_3_8_baseline: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False)
    allocated_in_bond_transaction_value: Mapped[Decimal] = mapped_column(
        Numeric(15, 2), nullable=False
    )
    customs_igst_taxable_base: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False)
    allocation_method: Mapped[str] = mapped_column(String(30), nullable=False)
    allocation_idempotency_key: Mapped[str] = mapped_column(String(160), nullable=False)
    allocated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    allocated_by: Mapped[str] = mapped_column(String(64), nullable=False)


class DocumentWarehousingSale(Base):
    """In-bond commercial sale transaction in warehouse chain."""

    __tablename__ = "document_warehousing_sales"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_tenant_warehousing_sale"),
        UniqueConstraint(
            "tenant_id",
            "consignment_id",
            "sale_sequence_number",
            name="uq_tenant_consignment_sale_seq",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=func.gen_random_uuid(),
    )
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    consignment_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    consignment_version_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    record_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    sale_sequence_number: Mapped[int] = mapped_column(Integer, nullable=False)
    sale_invoice_number: Mapped[str] = mapped_column(String(100), nullable=False)
    sale_invoice_date: Mapped[date] = mapped_column(Date, nullable=False)
    seller_name: Mapped[str] = mapped_column(String(255), nullable=False)
    seller_gstin: Mapped[str | None] = mapped_column(String(15))
    buyer_name: Mapped[str] = mapped_column(String(255), nullable=False)
    buyer_gstin: Mapped[str | None] = mapped_column(String(15))
    sold_quantity: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    quantity_uom: Mapped[str] = mapped_column(String(10), nullable=False)
    sale_currency_code: Mapped[str] = mapped_column(String(3), default="INR", nullable=False)
    sale_amount: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False)
    exchange_rate: Mapped[Decimal] = mapped_column(
        Numeric(12, 4), default=Decimal("1.0000"), nullable=False
    )
    inr_equivalent_amount: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False)
    discount_or_rebate_amount: Mapped[Decimal] = mapped_column(
        Numeric(15, 2), default=Decimal("0.00"), nullable=False
    )
    additional_consideration_amount: Mapped[Decimal] = mapped_column(
        Numeric(15, 2), default=Decimal("0.00"), nullable=False
    )
    exchange_rate_source: Mapped[str | None] = mapped_column(String(80))
    exchange_rate_date: Mapped[date | None] = mapped_column(Date)
    source_document_version_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    sale_status: Mapped[str] = mapped_column(
        String(25), default="PENDING_VERIFICATION", nullable=False
    )
    superseded_by_sale_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    is_last_transaction: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    created_by: Mapped[str] = mapped_column(String(64), nullable=False)


class DocumentValidationIssue(Base):
    """Validation issue or statutory discrepancy on a document record."""

    __tablename__ = "document_validation_issues"
    __table_args__ = (UniqueConstraint("tenant_id", "id", name="uq_tenant_val_issue"),)

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=func.gen_random_uuid(),
    )
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    record_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    issue_code: Mapped[str] = mapped_column(String(60), nullable=False)
    severity: Mapped[str] = mapped_column(String(20), nullable=False)
    field_name: Mapped[str | None] = mapped_column(String(50))
    message: Mapped[str] = mapped_column(Text, nullable=False)
    is_resolved: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    resolved_by: Mapped[str | None] = mapped_column(String(64))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolution_notes: Mapped[str | None] = mapped_column(Text)


class DocumentAuditLog(Base):
    """Immutable audit trail for physical document operations."""

    __tablename__ = "document_audit_log"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=func.gen_random_uuid(),
    )
    tenant_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False
    )
    document_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    user_id: Mapped[str] = mapped_column(String(64), nullable=False)
    action: Mapped[str] = mapped_column(String(50), nullable=False)
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    client_ip: Mapped[str | None] = mapped_column(String(45))
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
