"""Country packs: each client is registered in one country (ADR 0041).

Revision ID: 0013
Revises: 0012
Create Date: ADR 0041
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "clients",
        sa.Column("country", sa.String(2), nullable=False, server_default="IN"),
    )
    op.create_check_constraint("ck_clients_country", "clients", "country IN ('IN', 'AE')")


def downgrade() -> None:
    op.drop_constraint("ck_clients_country", "clients", type_="check")
    op.drop_column("clients", "country")
