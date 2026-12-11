"""Tamper-evident audit trail: an append-only hash chain per tenant (M7, ADR 0030).

Every audited action (a question, a reconciliation, an invoice check, a month-end close)
becomes one entry. An entry's hash covers its own fields and the hash of the entry before
it, so editing, inserting or deleting any past entry breaks the chain from that point on,
and `verify_chain` reports the first entry that no longer matches.

Entries hold counts and SHA-256 digests of the inputs, never the inputs: an auditor can
prove which file was reconciled on which day (by hashing their copy) without the trail
holding a business's books.

Writing an entry must never fail the request it records: errors are logged and the
caller gets None (the same rule as ask_logs, ADR 0012).
"""

import hashlib
import json
import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol

from sqlalchemy import select, text

from gst_copilot.config import get_settings
from gst_copilot.db.models import AuditEvent
from gst_copilot.db.session import get_sessionmaker

log = logging.getLogger("gst_copilot.audit")

GENESIS = "0" * 64  # prev_hash of a tenant's first entry


def sha256_hex(data: bytes | str) -> str:
    """Digest of an input (a file, a question) to store instead of the input."""
    raw = data.encode("utf-8") if isinstance(data, str) else data
    return hashlib.sha256(raw).hexdigest()


@dataclass(frozen=True)
class AuditEntry:
    tenant_id: str
    seq: int
    created_at: datetime
    request_id: str | None
    action: str
    detail: dict[str, Any]
    prev_hash: str
    hash: str

    def public(self) -> dict[str, Any]:
        return {
            "seq": self.seq,
            "created_at": self.created_at.isoformat(),
            "request_id": self.request_id,
            "action": self.action,
            "detail": self.detail,
            "prev_hash": self.prev_hash,
            "hash": self.hash,
        }


def entry_hash(
    tenant_id: str,
    seq: int,
    created_at: datetime,
    request_id: str | None,
    action: str,
    detail: dict[str, Any],
    prev_hash: str,
) -> str:
    """SHA-256 over a canonical JSON of the entry (sorted keys, no spaces)."""
    payload = {
        "tenant_id": tenant_id,
        "seq": seq,
        "created_at": created_at.astimezone(UTC).isoformat(timespec="microseconds"),
        "request_id": request_id,
        "action": action,
        "detail": detail,
        "prev_hash": prev_hash,
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return sha256_hex(canonical)


def make_entry(
    tenant_id: str,
    seq: int,
    prev_hash: str,
    action: str,
    detail: dict[str, Any],
    request_id: str | None,
    now: datetime | None = None,
) -> AuditEntry:
    # Round-trip detail through JSON so what is hashed is exactly what JSONB will return.
    clean = json.loads(json.dumps(detail, default=str))
    created = (now or datetime.now(UTC)).astimezone(UTC)
    h = entry_hash(tenant_id, seq, created, request_id, action, clean, prev_hash)
    return AuditEntry(tenant_id, seq, created, request_id, action, clean, prev_hash, h)


@dataclass(frozen=True)
class ChainCheck:
    ok: bool
    entries: int
    first_bad_seq: int | None = None
    reason: str | None = None
    head_hash: str | None = None  # hash of the last entry: publish it to pin the trail


def verify_chain(entries: list[AuditEntry]) -> ChainCheck:
    """Check seq numbers run 1..n, each prev_hash links, and each hash recomputes."""
    prev = GENESIS
    for expected_seq, e in enumerate(entries, start=1):
        if e.seq != expected_seq:
            return ChainCheck(False, len(entries), e.seq, f"expected seq {expected_seq}")
        if e.prev_hash != prev:
            return ChainCheck(False, len(entries), e.seq, "prev_hash does not link")
        recomputed = entry_hash(
            e.tenant_id, e.seq, e.created_at, e.request_id, e.action, e.detail, e.prev_hash
        )
        if recomputed != e.hash:
            return ChainCheck(False, len(entries), e.seq, "hash does not match contents")
        prev = e.hash
    return ChainCheck(True, len(entries), head_hash=prev if entries else None)


class AuditLog(Protocol):
    async def record(
        self, tenant_id: str, action: str, detail: dict[str, Any], request_id: str | None
    ) -> AuditEntry | None: ...

    async def recent(self, tenant_id: str, limit: int) -> list[AuditEntry]: ...

    async def all(self, tenant_id: str) -> list[AuditEntry]: ...


@dataclass
class InMemoryAuditLog:
    """The same chain in a list: for tests and for running without a database."""

    entries: dict[str, list[AuditEntry]] = field(default_factory=dict)

    async def record(
        self, tenant_id: str, action: str, detail: dict[str, Any], request_id: str | None
    ) -> AuditEntry | None:
        chain = self.entries.setdefault(tenant_id, [])
        prev = chain[-1].hash if chain else GENESIS
        entry = make_entry(tenant_id, len(chain) + 1, prev, action, detail, request_id)
        chain.append(entry)
        return entry

    async def recent(self, tenant_id: str, limit: int) -> list[AuditEntry]:
        return list(reversed(self.entries.get(tenant_id, [])))[:limit]

    async def all(self, tenant_id: str) -> list[AuditEntry]:
        return list(self.entries.get(tenant_id, []))


def _from_row(r: AuditEvent) -> AuditEntry:
    return AuditEntry(
        r.tenant_id, r.seq, r.created_at, r.request_id, r.action, r.detail, r.prev_hash, r.hash
    )


class DbAuditLog:
    """Postgres-backed chain. A per-tenant advisory lock serialises writers, so two
    requests at once can't both take the same seq or link to the same parent."""

    async def record(
        self, tenant_id: str, action: str, detail: dict[str, Any], request_id: str | None
    ) -> AuditEntry | None:
        try:
            async with get_sessionmaker()() as session, session.begin():
                await session.execute(
                    text("SELECT pg_advisory_xact_lock(hashtext(:k))"),
                    {"k": f"audit:{tenant_id}"},
                )
                last = (
                    await session.execute(
                        select(AuditEvent.seq, AuditEvent.hash)
                        .where(AuditEvent.tenant_id == tenant_id)
                        .order_by(AuditEvent.seq.desc())
                        .limit(1)
                    )
                ).first()
                seq, prev = (last[0] + 1, last[1]) if last else (1, GENESIS)
                entry = make_entry(tenant_id, seq, prev, action, detail, request_id)
                session.add(
                    AuditEvent(
                        tenant_id=entry.tenant_id,
                        seq=entry.seq,
                        created_at=entry.created_at,
                        request_id=entry.request_id,
                        action=entry.action,
                        detail=entry.detail,
                        prev_hash=entry.prev_hash,
                        hash=entry.hash,
                    )
                )
            return entry
        except Exception:  # never fail the request because auditing failed
            log.exception("could not write audit entry", extra={"fields": {"action": action}})
            return None

    async def recent(self, tenant_id: str, limit: int) -> list[AuditEntry]:
        async with get_sessionmaker()() as session:
            rows = await session.scalars(
                select(AuditEvent)
                .where(AuditEvent.tenant_id == tenant_id)
                .order_by(AuditEvent.seq.desc())
                .limit(limit)
            )
            return [_from_row(r) for r in rows]

    async def all(self, tenant_id: str) -> list[AuditEntry]:
        async with get_sessionmaker()() as session:
            rows = await session.scalars(
                select(AuditEvent).where(AuditEvent.tenant_id == tenant_id).order_by(AuditEvent.seq)
            )
            return [_from_row(r) for r in rows]


def get_audit_log() -> AuditLog | None:
    """FastAPI dependency: None when auditing is switched off (AUDIT_LOG_ENABLED=false)."""
    return DbAuditLog() if get_settings().audit_log_enabled else None
