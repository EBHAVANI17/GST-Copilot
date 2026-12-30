"""Plans catalog and firm trials (ADR 0052).

Revision ID: 0021
Revises: 0020
Create Date: ADR 0052
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0021"
down_revision: str | None = "0020"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("organizations", sa.Column("trial_ends_at", sa.Date(), nullable=True))
    plans = op.create_table(
        "plans",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("key", sa.String(30), nullable=False, unique=True),
        sa.Column("name", sa.String(60), nullable=False),
        sa.Column("description", sa.String(300), nullable=False, server_default=""),
        sa.Column("seat_limit", sa.Integer(), nullable=False),
        sa.Column("price_month", sa.Integer(), nullable=True),
        sa.Column("trial_days", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("sort", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    # Every existing firm is on "standard" unless a platform admin typed something else;
    # start the catalog with it so nothing changes for them or for new sign-ups.
    op.bulk_insert(
        plans,
        [
            {
                "key": "standard",
                "name": "Standard",
                "description": "",
                "seat_limit": 25,
                "price_month": None,
                "trial_days": 0,
                "is_default": True,
                "sort": 0,
            }
        ],
    )


def downgrade() -> None:
    op.drop_table("plans")
    op.drop_column("organizations", "trial_ends_at")
