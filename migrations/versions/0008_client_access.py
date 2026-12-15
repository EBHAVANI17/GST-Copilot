"""Client-level access for staff: firm setting and client members (M8).

Revision ID: 0008
Revises: 0007
Create Date: M8
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "organizations",
        sa.Column("staff_client_scope", sa.String(10), nullable=False, server_default="all"),
    )
    op.create_check_constraint(
        "ck_organizations_staff_client_scope",
        "organizations",
        "staff_client_scope IN ('all', 'assigned')",
    )
    op.create_table(
        "client_members",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "client_id",
            sa.Integer(),
            sa.ForeignKey("clients.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("client_id", "user_id", name="uq_client_members"),
    )
    op.create_index("ix_client_members_client_id", "client_members", ["client_id"])
    op.create_index("ix_client_members_user_id", "client_members", ["user_id"])


def downgrade() -> None:
    op.drop_table("client_members")
    op.drop_constraint("ck_organizations_staff_client_scope", "organizations")
    op.drop_column("organizations", "staff_client_scope")
