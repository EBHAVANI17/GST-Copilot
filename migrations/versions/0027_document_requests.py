"""Document requests: secure upload links for clients (ADR 0067).

Revision ID: 0027
Revises: 0026
Create Date: ADR 0067
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0027"
down_revision: str | None = "0026"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _fk(table: str, ondelete: str) -> sa.ForeignKey:
    return sa.ForeignKey(f"{table}.id", ondelete=ondelete)


def upgrade() -> None:
    op.create_table(
        "document_requests",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("org_id", sa.Integer(), _fk("organizations", "CASCADE"), nullable=False),
        sa.Column("client_id", sa.Integer(), _fk("clients", "CASCADE"), nullable=False),
        sa.Column("created_by", sa.Integer(), _fk("users", "SET NULL")),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("note", sa.String(1000), nullable=False, server_default=""),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True)),
        sa.Column("last_upload_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_document_requests_org_id", "document_requests", ["org_id"])
    op.create_index("ix_document_requests_client_id", "document_requests", ["client_id"])
    op.create_table(
        "client_documents",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("org_id", sa.Integer(), _fk("organizations", "CASCADE"), nullable=False),
        sa.Column("client_id", sa.Integer(), _fk("clients", "CASCADE"), nullable=False),
        sa.Column("request_id", sa.Integer(), _fk("document_requests", "SET NULL")),
        sa.Column("filename", sa.String(120), nullable=False),
        sa.Column("content_type", sa.String(100), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("data", sa.LargeBinary(), nullable=False),
        sa.Column("sender_name", sa.String(100), nullable=False, server_default=""),
        sa.Column("sender_note", sa.String(500), nullable=False, server_default=""),
        sa.Column("uploaded_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_client_documents_org_id", "client_documents", ["org_id"])
    op.create_index("ix_client_documents_client_id", "client_documents", ["client_id"])
    op.create_index("ix_client_documents_request_id", "client_documents", ["request_id"])


def downgrade() -> None:
    op.drop_table("client_documents")
    op.drop_table("document_requests")
