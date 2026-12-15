"""Find the rate a firm's own HSN/SAC list gives for an invoice (M7.1)."""

import re
from datetime import date

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from gst_copilot.db.models import RateEntry
from gst_copilot.invoice.check import ExpectedRate

CODE = re.compile(r"^[0-9]{2,8}$")


def normalize_code(code: str) -> str:
    """HSN/SAC as digits only: "9983 11" -> "998311"."""
    return re.sub(r"[\s.]", "", code)


async def lookup_rate(
    session: AsyncSession, org_id: int, code: str, on: date
) -> ExpectedRate | None:
    """The longest matching code in force on `on`: an entry for "8471" covers "84713010"."""
    code = normalize_code(code)
    if not CODE.match(code):
        return None
    prefixes = [code[:n] for n in range(2, len(code) + 1)]
    rows = (
        await session.execute(
            select(RateEntry).where(RateEntry.org_id == org_id, RateEntry.code.in_(prefixes))
        )
    ).scalars()
    in_force = [
        r
        for r in rows
        if (r.effective_from is None or r.effective_from <= on)
        and (r.effective_to is None or on <= r.effective_to)
    ]
    if not in_force:
        return None
    best = max(in_force, key=lambda r: (len(r.code), r.effective_from or date.min))
    return ExpectedRate(code=best.code, rate=best.rate, source=best.source)
