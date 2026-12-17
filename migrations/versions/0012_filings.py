"""Return filing: GSTR-1 prepared, approved, uploaded and filed per client and period.

Revision ID: 0012
Revises: 0011
Create Date: ADR 0039
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSONType = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def _user_fk(name: str) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(name, sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"))


def upgrade() -> None:
    op.create_table(
        "filings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "org_id",
            sa.Integer(),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "client_id",
            sa.Integer(),
            sa.ForeignKey("clients.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("form", sa.String(10), nullable=False, server_default="GSTR1"),
        sa.Column("period", sa.String(7), nullable=False),
        sa.Column("status", sa.String(10), nullable=False, server_default="prepared"),
        sa.Column("payload", JSONType, nullable=False, server_default="{}"),
        sa.Column("summary", JSONType, nullable=False, server_default="{}"),
        sa.Column("warnings", JSONType, nullable=False, server_default="[]"),
        _user_fk("prepared_by"),
        _user_fk("approved_by"),
        sa.Column("approved_at", sa.DateTime(timezone=True)),
        sa.Column("method", sa.String(20)),
        sa.Column("gsp_reference", sa.String(60)),
        sa.Column("gsp_errors", JSONType, nullable=False, server_default="[]"),
        sa.Column("arn", sa.String(40)),
        sa.Column("filed_on", sa.Date()),
        _user_fk("filed_by"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("client_id", "form", "period", name="uq_filings_client_form_period"),
        sa.CheckConstraint(
            "status IN ('prepared', 'approved', 'uploaded', 'filed')", name="ck_filings_status"
        ),
    )
    op.create_index("ix_filings_client_id", "filings", ["client_id"])
    op.create_index("ix_filings_org_status", "filings", ["org_id", "status"])


def downgrade() -> None:
    op.drop_table("filings")
