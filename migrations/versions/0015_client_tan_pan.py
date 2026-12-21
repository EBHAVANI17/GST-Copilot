"""TDS: a client's TAN and PAN (ADR 0043).

Revision ID: 0015
Revises: 0014
Create Date: ADR 0043
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("clients", sa.Column("pan", sa.String(10)))
    op.add_column("clients", sa.Column("tan", sa.String(10)))
    # An Indian GSTIN carries the holder's PAN in characters 3 to 12.
    op.execute("UPDATE clients SET pan = substr(gstin, 3, 10) WHERE country = 'IN'")


def downgrade() -> None:
    op.drop_column("clients", "tan")
    op.drop_column("clients", "pan")
