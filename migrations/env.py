"""Alembic migration environment (synchronous psycopg execution for multi-statement DDL)."""

import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine

from gst_copilot.config import get_settings
from gst_copilot.db.models import Base

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """Print the SQL instead of running it: alembic upgrade head --sql"""
    raw_url = os.getenv("MIGRATION_DATABASE_URL") or get_settings().database_url
    url = raw_url.replace("postgresql+asyncpg://", "postgresql+psycopg://")
    context.configure(url=url, target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    raw_url = os.getenv("MIGRATION_DATABASE_URL") or get_settings().database_url
    sync_url = raw_url.replace("postgresql+asyncpg://", "postgresql+psycopg://")
    engine = create_engine(sync_url)
    with engine.connect() as conn:
        context.configure(connection=conn, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
