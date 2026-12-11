"""Integration: the audit chain and tenant-scoped feedback on real PostgreSQL (ADR 0030).

Run with: pytest -m integration (needs the database migrated: alembic upgrade head).
"""

import asyncio
from collections.abc import AsyncIterator

import pytest
from sqlalchemy import text, update
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from gst_copilot.config import get_settings
from gst_copilot.db.models import AuditEvent
from gst_copilot.db.session import get_engine, get_sessionmaker
from gst_copilot.governance.audit import DbAuditLog, verify_chain
from gst_copilot.observe.store import DbAskRecorder, set_feedback
from gst_copilot.rag.service import AskResult

pytestmark = pytest.mark.integration


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    get_engine.cache_clear()
    get_sessionmaker.cache_clear()
    engine = create_async_engine(get_settings().database_url)
    async with engine.begin() as conn:
        await conn.execute(text("TRUNCATE audit_events, ask_logs RESTART IDENTITY"))
    async with AsyncSession(engine, expire_on_commit=False) as s:
        yield s
    await engine.dispose()
    await get_engine().dispose()
    get_engine.cache_clear()
    get_sessionmaker.cache_clear()


async def test_concurrent_writes_keep_one_chain(session: AsyncSession) -> None:
    log = DbAuditLog()
    results = await asyncio.gather(
        *(log.record("acme", "ask", {"n": i}, None) for i in range(12)),
        *(log.record("globex", "ask", {"n": i}, None) for i in range(3)),
    )
    assert all(r is not None for r in results)
    acme = await log.all("acme")
    assert [e.seq for e in acme] == list(range(1, 13))
    assert verify_chain(acme).ok and verify_chain(await log.all("globex")).entries == 3


async def test_tampering_in_the_database_is_detected(session: AsyncSession) -> None:
    log = DbAuditLog()
    for i in range(3):
        await log.record("acme", "reconcile", {"rows": i}, None)
    await session.execute(
        update(AuditEvent).where(AuditEvent.seq == 2).values(detail={"rows": 999})
    )
    await session.commit()
    check = verify_chain(await log.all("acme"))
    assert not check.ok and check.first_bad_seq == 2


async def test_feedback_stays_within_the_tenant(session: AsyncSession) -> None:
    result = AskResult(mode="no_results", answer=None, retrieved=[])
    ask_id = await DbAskRecorder().record(session, "q?", result, "r1", "acme")
    assert ask_id is not None
    assert not await set_feedback(session, ask_id, 1, None, "globex")
    assert await set_feedback(session, ask_id, 1, None, "acme")
