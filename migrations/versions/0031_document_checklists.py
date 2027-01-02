"""Checklists in document requests (ADR 0072).

Revision ID: 0031
Revises: 0030
Create Date: ADR 0072
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0031"
down_revision: str | None = "0030"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    for table in ("document_requests", "document_schedules"):
        op.add_column(
            table, sa.Column("items", sa.JSON(), nullable=False, server_default=sa.text("'[]'"))
        )
    op.add_column("client_documents", sa.Column("item", sa.String(120), nullable=True))


def downgrade() -> None:
    op.drop_column("client_documents", "item")
    for table in ("document_schedules", "document_requests"):
        op.drop_column(table, "items")
