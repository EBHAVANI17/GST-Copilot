"""Firm plan and data retention period (M11).

Revision ID: 0010
Revises: 0009
Create Date: M11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "organizations",
        sa.Column("plan", sa.String(30), nullable=False, server_default="standard"),
    )
    op.add_column("organizations", sa.Column("retention_days", sa.Integer(), nullable=True))
    op.create_index("ix_activities_created_at", "activities", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_activities_created_at", "activities")
    op.drop_column("organizations", "retention_days")
    op.drop_column("organizations", "plan")
