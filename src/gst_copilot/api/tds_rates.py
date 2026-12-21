"""The TDS and TCS rate tables, and a firm's own overrides of them (ADR 0044).

Everyone in the firm can read the tables a statement will use. An admin can change a
rate or a threshold for one nature of payment, or put it back to the built-in value;
each change is recorded in the activity log.
"""

from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from gst_copilot.db.session import get_session
from gst_copilot.tds.statement import SCHEDULES, Nature, pct
from gst_copilot.workspace.activity import add_activity
from gst_copilot.workspace.deps import Admin, CurrentUser

router = APIRouter(prefix="/tds-rates", tags=["tds"])
Session = Annotated[AsyncSession, Depends(get_session)]
FIELDS = ("rate", "rate_company", "single", "aggregate")


class NatureOut(BaseModel):
    code: str
    label: str
    old_section: str
    rate: str
    rate_company: str | None
    single: str | None
    aggregate: str | None
    above_only: bool
    overridden: list[str] = Field(description="Fields where the firm's value is used")
    built_in: dict[str, str | None]


class ScheduleOut(BaseModel):
    form: str
    title: str
    tax: str
    replaces: str
    natures: list[NatureOut]


class RateIn(BaseModel):
    rate: Decimal = Field(ge=0, le=100, max_digits=6, decimal_places=3)
    rate_company: Decimal | None = Field(default=None, ge=0, le=100, max_digits=6, decimal_places=3)
    single: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    aggregate: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)


def _s(v: Decimal | None, rate: bool = False) -> str | None:
    if v is None:
        return None
    return pct(v) if rate else f"{v:.2f}"


def _values(n: Nature) -> dict[str, str | None]:
    return {
        "rate": _s(n.rate, True),
        "rate_company": _s(n.rate_company, True),
        "single": _s(n.single),
        "aggregate": _s(n.aggregate),
    }


def tables(overrides: dict[str, Any] | None) -> list[ScheduleOut]:
    out = []
    for s in SCHEDULES.values():
        eff = s.with_overrides((overrides or {}).get(s.form))
        rows = []
        for code, n in s.natures.items():
            base, now = _values(n), _values(eff[code])
            rows.append(
                NatureOut(
                    code=code,
                    label=n.label,
                    old_section=n.old_section,
                    rate=now["rate"] or "0",
                    rate_company=now["rate_company"],
                    single=now["single"],
                    aggregate=now["aggregate"],
                    above_only=n.above_only,
                    overridden=[k for k in FIELDS if base[k] != now[k]],
                    built_in=base,
                )
            )
        out.append(ScheduleOut(form=s.form, title=s.title, tax=s.tax, replaces=s.replaces,
                               natures=rows))  # fmt: skip
    return out


def _check(form: str, code: str) -> None:
    if form not in SCHEDULES:
        raise HTTPException(404, f"No rate table for {form}: use one of {', '.join(SCHEDULES)}.")
    if code not in SCHEDULES[form].natures:
        raise HTTPException(404, f"{form} has no nature of payment {code}.")


@router.get("", response_model=list[ScheduleOut])
async def get_tables(principal: CurrentUser) -> list[ScheduleOut]:
    return tables(principal.org.tds_rates)


@router.put("/{form}/{code}", response_model=list[ScheduleOut])
async def set_rate(
    form: str, code: str, body: RateIn, principal: Admin, session: Session
) -> list[ScheduleOut]:
    """Use the firm's own rate and thresholds for one nature of payment."""
    _check(form, code)
    n = SCHEDULES[form].natures[code]
    if body.rate_company is not None and n.rate_company is None:
        raise HTTPException(422, f"{code} has one rate for every payee: leave rate_company empty.")
    org = principal.org
    data = {f: {c: dict(v) for c, v in t.items()} for f, t in (org.tds_rates or {}).items()}
    new = {k: (None if getattr(body, k) is None else str(getattr(body, k))) for k in FIELDS}
    data.setdefault(form, {})[code] = new
    org.tds_rates = data  # a new object, so the JSON change is saved
    add_activity(
        session,
        org_id=org.id,
        user_id=principal.user.id,
        kind="tds.rate_changed",
        summary=f"{form} {code}: rate {new['rate']}%"
        + (f", single {new['single']}" if new["single"] else "")
        + (f", yearly {new['aggregate']}" if new["aggregate"] else ""),
        details={"form": form, "code": code, "value": new, "built_in": _values(n)},
    )
    await session.commit()
    return tables(org.tds_rates)


@router.delete("/{form}/{code}", response_model=list[ScheduleOut])
async def reset_rate(form: str, code: str, principal: Admin, session: Session) -> list[ScheduleOut]:
    """Go back to the built-in rate and thresholds."""
    _check(form, code)
    org = principal.org
    data = {f: {c: dict(v) for c, v in t.items()} for f, t in (org.tds_rates or {}).items()}
    if data.get(form, {}).pop(code, None) is not None:
        org.tds_rates = data
        add_activity(session, org_id=org.id, user_id=principal.user.id, kind="tds.rate_reset",
                     summary=f"{form} {code}: back to the built-in rate",
                     details={"form": form, "code": code})  # fmt: skip
        await session.commit()
    return tables(org.tds_rates)
