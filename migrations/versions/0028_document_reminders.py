"""Reminders for document requests (ADR 0068).

Revision ID: 0028
Revises: 0027
Create Date: ADR 0068
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0028"
down_revision: str | None = "0027"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("document_requests", sa.Column("link_sealed", sa.String(200)))
    op.add_column(
        "document_requests",
        sa.Column("auto_remind", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.add_column(
        "document_requests",
        sa.Column("reminders_sent", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column("document_requests", sa.Column("last_reminder_at", sa.DateTime(timezone=True)))


def downgrade() -> None:
    for col in ("last_reminder_at", "reminders_sent", "auto_remind", "link_sealed"):
        op.drop_column("document_requests", col)
