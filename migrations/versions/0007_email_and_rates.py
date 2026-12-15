"""Email reminder preference and the firm's HSN/SAC rate list (M7.1).

Revision ID: 0007
Revises: 0006
Create Date: M7.1
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("email_reminders", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.create_table(
        "rate_entries",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "org_id",
            sa.Integer(),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("code", sa.String(8), nullable=False),
        sa.Column("description", sa.String(300)),
        sa.Column("rate", sa.Numeric(5, 2), nullable=False),
        sa.Column("effective_from", sa.Date()),
        sa.Column("effective_to", sa.Date()),
        sa.Column("source", sa.String(300)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("rate >= 0 AND rate <= 100", name="ck_rate_entries_rate"),
    )
    op.create_index("ix_rate_entries_org_code", "rate_entries", ["org_id", "code"])


def downgrade() -> None:
    op.drop_table("rate_entries")
    op.drop_column("users", "email_reminders")
