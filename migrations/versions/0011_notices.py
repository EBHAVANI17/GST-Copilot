"""Notice Desk: GST department notices per client (M13).

Revision ID: 0011
Revises: 0010
Create Date: M13
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSONType = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "notices",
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
        sa.Column(
            "task_id", sa.Integer(), sa.ForeignKey("compliance_tasks.id", ondelete="SET NULL")
        ),
        sa.Column("form", sa.String(20)),
        sa.Column("reference_no", sa.String(60)),
        sa.Column("din", sa.String(30)),
        sa.Column("issued_on", sa.Date()),
        sa.Column("reply_due", sa.Date()),
        sa.Column("period", sa.String(60)),
        sa.Column("amount", sa.Numeric(16, 2)),
        sa.Column("sections", JSONType, nullable=False, server_default="[]"),
        sa.Column("rules", JSONType, nullable=False, server_default="[]"),
        sa.Column("summary", sa.Text()),
        sa.Column("status", sa.String(10), nullable=False, server_default="open"),
        sa.Column("hearing_on", sa.Date()),
        sa.Column("reply_draft", sa.Text()),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "status IN ('open', 'replied', 'hearing', 'closed')", name="ck_notices_status"
        ),
    )
    op.create_index("ix_notices_client_id", "notices", ["client_id"])
    op.create_index("ix_notices_org_due", "notices", ["org_id", "reply_due"])


def downgrade() -> None:
    op.drop_table("notices")
