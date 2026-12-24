"""Pooled connections are checked only after sitting idle, and a dead one is replaced."""

import asyncio
import os

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from gst_copilot.db.session import ping_when_idle

pytestmark = pytest.mark.integration


async def test_idle_connection_is_checked_and_replaced() -> None:
    url = os.environ.get("DATABASE_URL", "")
    if not url.startswith("postgresql"):
        pytest.skip("needs Postgres (DATABASE_URL)")
    engine = create_async_engine(url, pool_size=1, max_overflow=0)
    ping_when_idle(engine, 0.2)
    pings = 0
    dialect = engine.sync_engine.dialect
    real_ping = dialect.do_ping

    def counting_ping(conn: object) -> bool:
        nonlocal pings
        pings += 1
        return bool(real_ping(conn))

    dialect.do_ping = counting_ping  # type: ignore[method-assign]

    killer = create_async_engine(url, poolclass=None)
    try:
        async with engine.connect() as c:
            pid = (await c.execute(text("SELECT pg_backend_pid()"))).scalar_one()
        pings = 0
        async with engine.connect() as c:  # just used: no check before it
            await c.execute(text("SELECT 1"))
        assert pings == 0
        # The server drops the connection while it sits idle in the pool.
        async with killer.connect() as k:
            await k.execute(text("SELECT pg_terminate_backend(:p)"), {"p": pid})
        await asyncio.sleep(0.3)
        async with engine.connect() as c:  # idle: checked, found dead, replaced
            new_pid = (await c.execute(text("SELECT pg_backend_pid()"))).scalar_one()
        assert new_pid != pid and pings == 1
    finally:
        await engine.dispose()
        await killer.dispose()
