"""Database URLs as hosting dashboards print them are accepted (deployment)."""

import pytest

from gst_copilot.config import Settings, _asyncpg_url
from gst_copilot.workspace.ratelimit import Counter


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        ("postgres://u:p@h:5432/db", "postgresql+asyncpg://u:p@h:5432/db"),
        ("postgresql://u:p@h/db", "postgresql+asyncpg://u:p@h/db"),
        (
            "postgresql://u:p@ep-x.neon.tech/db?sslmode=require&channel_binding=require",
            "postgresql+asyncpg://u:p@ep-x.neon.tech/db?ssl=require",
        ),
        ("postgresql+asyncpg://gst@localhost:5432/x", "postgresql+asyncpg://gst@localhost:5432/x"),
        ("sqlite+aiosqlite:///x.db", "sqlite+aiosqlite:///x.db"),
    ],
)
def test_database_url_forms(given: str, expected: str) -> None:
    assert _asyncpg_url(given) == expected


def test_settings_normalise_database_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", " postgres://u:p@h/db?sslmode=require ")
    assert Settings().database_url == "postgresql+asyncpg://u:p@h/db?ssl=require"


async def test_rate_limit_counts_in_memory_without_redis(monkeypatch: pytest.MonkeyPatch) -> None:
    from gst_copilot.config import get_settings

    monkeypatch.setattr(get_settings(), "redis_url", "")
    c = Counter()
    assert [await c.hit("k", 1), await c.hit("k", 1), await c.hit("k", 2)] == [1, 2, 1]
    assert c._redis is None
