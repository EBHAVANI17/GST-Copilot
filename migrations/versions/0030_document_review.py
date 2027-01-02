"""Checked state for files sent by clients (ADR 0071).

Revision ID: 0030
Revises: 0029
Create Date: ADR 0071
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0030"
down_revision: str | None = "0029"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "client_documents", sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "client_documents",
        sa.Column(
            "reviewed_by",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL", name="fk_client_documents_reviewed_by"),
            nullable=True,
        ),
    )
    # Files that arrived before this change count as already looked at, so the new
    # inbox does not open with every old file in it.
    op.execute("UPDATE client_documents SET reviewed_at = uploaded_at")
    op.create_index("ix_client_documents_unreviewed", "client_documents", ["org_id", "reviewed_at"])


def downgrade() -> None:
    op.drop_index("ix_client_documents_unreviewed", table_name="client_documents")
    op.drop_constraint("fk_client_documents_reviewed_by", "client_documents", type_="foreignkey")
    op.drop_column("client_documents", "reviewed_by")
    op.drop_column("client_documents", "reviewed_at")
