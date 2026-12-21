"""TDS: a firm's own rates and thresholds (ADR 0044).

Revision ID: 0016
Revises: 0015
Create Date: ADR 0044
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0016"
down_revision: str | None = "0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSONType = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.add_column("organizations", sa.Column("tds_rates", JSONType))


def downgrade() -> None:
    op.drop_column("organizations", "tds_rates")
