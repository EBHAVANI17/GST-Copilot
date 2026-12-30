"""Database engine and sessions (SQLAlchemy 2, async, asyncpg driver)."""

import time
from collections.abc import AsyncGenerator, AsyncIterator, Callable
from contextlib import asynccontextmanager
from contextvars import ContextVar, Token
from functools import lru_cache
from typing import Any

from sqlalchemy import event, text
from sqlalchemy.exc import DisconnectionError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from gst_copilot.config import get_settings


def ping_when_idle(engine: AsyncEngine, idle_seconds: float) -> None:
    """Check a pooled connection is alive before use, but only if it sat unused for
    `idle_seconds` or more.

    SQLAlchemy's pool_pre_ping checks before every request, which costs one round trip to
    the database each time: about a quarter of a second to a distant one. A connection
    used a few seconds ago is alive; one idle for longer may have been closed by the
    server (Neon closes them when its compute sleeps). A failed check makes the pool open
    a new connection (DisconnectionError), as pre-ping does.
    """
    sync = engine.sync_engine

    @event.listens_for(sync.pool, "connect")
    def _connected(dbapi_conn: Any, record: Any) -> None:
        record.info["last_used"] = time.monotonic()

    @event.listens_for(sync.pool, "checkin")
    def _returned(dbapi_conn: Any, record: Any) -> None:
        record.info["last_used"] = time.monotonic()

    @event.listens_for(sync.pool, "checkout")
    def _check(dbapi_conn: Any, record: Any, proxy: Any) -> None:
        if time.monotonic() - record.info.get("last_used", 0.0) < idle_seconds:
            return
        try:
            sync.dialect.do_ping(dbapi_conn)
        except Exception as exc:  # any failure: discard it and connect again
            raise DisconnectionError(f"stale connection: {exc}") from exc
        record.info["last_used"] = time.monotonic()


@lru_cache
def get_engine() -> AsyncEngine:
    s = get_settings()
    # DB_PING_IDLE_SECONDS=0 checks before every use (pool_pre_ping), as before.
    kw: dict[str, object] = {"pool_pre_ping": s.db_ping_idle_seconds <= 0}
    if "sqlite" not in s.database_url:
        kw.update(
            pool_size=s.db_pool_size,
            max_overflow=s.db_max_overflow,
            pool_timeout=s.db_pool_timeout,
        )
    engine = create_async_engine(s.database_url, **kw)
    if s.db_ping_idle_seconds > 0:
        ping_when_idle(engine, s.db_ping_idle_seconds)
    return engine


@lru_cache
def get_sessionmaker() -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(get_engine(), expire_on_commit=False)


async def get_session() -> AsyncIterator[AsyncSession]:
    """FastAPI dependency: one session per request, always closed afterwards."""
    async with get_sessionmaker()() as session:
        yield session


async def ping_database() -> None:
    """Raise if the database can't answer a trivial query."""
    async with get_engine().connect() as conn:
        await conn.execute(text("SELECT 1"))


# ADR 0053: records that must not depend on a request's own session (the email outbox,
# error events, job runs) use a short session of their own, from the same database the
# request uses. The request middleware sets the source (tests override get_session);
# outside a request (the worker, the CLI) it is the configured database.
SessionSource = Callable[[], AsyncGenerator[AsyncSession, None]]
_side_source: ContextVar[SessionSource | None] = ContextVar("side_session_source", default=None)


def set_side_source(source: SessionSource | None) -> Token[SessionSource | None]:
    return _side_source.set(source)


def reset_side_source(token: Token[SessionSource | None]) -> None:
    _side_source.reset(token)


@asynccontextmanager
async def side_session(source: SessionSource | None = None) -> AsyncIterator[AsyncSession]:
    gen: Any = (source or _side_source.get() or get_session)()
    session = await gen.__anext__()
    try:
        yield session
    finally:
        await gen.aclose()
