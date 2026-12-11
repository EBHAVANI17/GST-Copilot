"""Shared test setup.

Unit tests run without a database: the audit trail is switched off by default here,
and tests that check it pass an in-memory chain (governance.audit.InMemoryAuditLog).
"""

from collections.abc import Iterator

import pytest

from gst_copilot.config import get_settings


@pytest.fixture(autouse=True)
def _no_database_audit(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("AUDIT_LOG_ENABLED", "false")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
