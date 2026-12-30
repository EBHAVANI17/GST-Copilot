"""Plans catalog and trials (ADR 0052).

Platform admins define the plans they sell: a seat limit, a monthly price that is only
shown (no payments are taken here), how many trial days a new sign-up gets, and which
plan new sign-ups start on. A firm's plan is the plan's key in Organization.plan, so
firms on a plan that is not in the catalog (typed before the catalog existed) keep
working and show as "custom". Firm owners and admins see their plan and trial in the
workspace.
"""

import re
from datetime import date, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from gst_copilot.api.platform import PlatformAdmin
from gst_copilot.db.models import Organization, Plan, User
from gst_copilot.db.session import get_session
from gst_copilot.workspace.deps import CurrentUser

router = APIRouter(prefix="/org", tags=["org"])
platform_router = APIRouter(prefix="/platform/plans", tags=["platform"])
Session = Annotated[AsyncSession, Depends(get_session)]
KEY = re.compile(r"^[a-z0-9][a-z0-9-]{0,29}$")


class PlanOut(BaseModel):
    id: int
    key: str
    name: str
    description: str
    seat_limit: int
    price_month: int | None
    trial_days: int
    is_default: bool
    sort: int
    firms: int = 0


def _out(p: Plan, firms: int = 0) -> PlanOut:
    return PlanOut(
        id=p.id,
        key=p.key,
        name=p.name,
        description=p.description or "",
        seat_limit=p.seat_limit,
        price_month=p.price_month,
        trial_days=p.trial_days or 0,
        is_default=bool(p.is_default),
        sort=p.sort or 0,
        firms=firms,
    )


class PlanFields(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    description: str = Field(default="", max_length=300)
    seat_limit: int = Field(ge=0, le=100_000)  # 0 = unlimited
    price_month: int | None = Field(default=None, ge=0, le=10_000_000)
    trial_days: int = Field(default=0, ge=0, le=365)
    is_default: bool = False
    sort: int = Field(default=0, ge=0, le=1000)

    @field_validator("name", "description")
    @classmethod
    def _strip(cls, v: str) -> str:
        return v.strip()


class PlanIn(PlanFields):
    key: str

    @field_validator("key")
    @classmethod
    def _key(cls, v: str) -> str:
        v = v.strip().lower()
        if not KEY.match(v):
            raise ValueError("Use lower-case letters, digits and dashes, up to 30.")
        return v


async def _counts(session: AsyncSession) -> dict[str, int]:
    rows = await session.execute(
        select(Organization.plan, func.count()).group_by(Organization.plan)
    )
    return {k or "standard": n for k, n in rows.all()}


async def _only_default(session: AsyncSession, plan: Plan) -> None:
    if plan.is_default:
        await session.execute(update(Plan).where(Plan.id != plan.id).values(is_default=False))


@platform_router.get("", response_model=list[PlanOut])
async def list_plans(principal: PlatformAdmin, session: Session) -> list[PlanOut]:
    counts = await _counts(session)
    plans = (await session.execute(select(Plan).order_by(Plan.sort, Plan.name))).scalars()
    return [_out(p, counts.get(p.key, 0)) for p in plans]


@platform_router.post("", response_model=PlanOut, status_code=201)
async def create_plan(body: PlanIn, principal: PlatformAdmin, session: Session) -> PlanOut:
    if (await session.execute(select(Plan.id).where(Plan.key == body.key))).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "A plan with this key exists.")
    p = Plan(**body.model_dump())
    session.add(p)
    await session.flush()
    await _only_default(session, p)
    await session.commit()
    return _out(p, (await _counts(session)).get(p.key, 0))


async def _plan(session: AsyncSession, plan_id: int) -> Plan:
    p = await session.get(Plan, plan_id)
    if p is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such plan.")
    return p


@platform_router.put("/{plan_id}", response_model=PlanOut)
async def update_plan(
    plan_id: int, body: PlanFields, principal: PlatformAdmin, session: Session
) -> PlanOut:
    p = await _plan(session, plan_id)
    if p.is_default and not body.is_default:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Make another plan the default for new sign-ups first."
        )
    for k, v in body.model_dump().items():
        setattr(p, k, v)
    await _only_default(session, p)
    await session.commit()
    return _out(p, (await _counts(session)).get(p.key, 0))


@platform_router.delete("/{plan_id}", status_code=204)
async def delete_plan(plan_id: int, principal: PlatformAdmin, session: Session) -> None:
    p = await _plan(session, plan_id)
    if p.is_default:
        raise HTTPException(status.HTTP_409_CONFLICT, "The default plan cannot be deleted.")
    if (await _counts(session)).get(p.key, 0):
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Firms are on this plan. Move them to another plan first."
        )
    await session.delete(p)
    await session.commit()


async def default_plan(session: AsyncSession) -> Plan | None:
    return (await session.execute(select(Plan).where(Plan.is_default).limit(1))).scalars().first()


async def start_on_default_plan(session: AsyncSession, org: Organization) -> None:
    """New sign-ups: the default plan's key, seats and trial, if a catalog exists."""
    p = await default_plan(session)
    if p is None:
        return
    org.plan = p.key
    org.seat_limit = p.seat_limit
    if p.trial_days:
        org.trial_ends_at = date.today() + timedelta(days=p.trial_days)


async def plan_for(session: AsyncSession, key: str | None) -> Plan | None:
    return (
        (await session.execute(select(Plan).where(Plan.key == (key or "standard"))))
        .scalars()
        .first()
    )


def trial_state(ends: date | None, today: date | None = None) -> str | None:
    """None (no trial), "active", "ending" (7 days or less) or "ended"."""
    if ends is None:
        return None
    left = (ends - (today or date.today())).days
    return "ended" if left < 0 else "ending" if left <= 7 else "active"


class MyPlanOut(BaseModel):
    key: str
    name: str
    description: str
    in_catalog: bool
    price_month: int | None
    seat_limit: int
    seats_used: int
    trial_ends_at: str | None
    trial_days_left: int | None
    trial_state: str | None


@router.get("/plan", response_model=MyPlanOut)
async def my_plan(principal: CurrentUser, session: Session) -> MyPlanOut:
    """The firm's own plan, seats and trial, for everyone in the firm."""
    org = principal.org
    p = await plan_for(session, org.plan)
    used = (
        await session.execute(
            select(func.count()).select_from(User).where(User.org_id == org.id, User.is_active)
        )
    ).scalar_one()
    ends = org.trial_ends_at
    return MyPlanOut(
        key=org.plan or "standard",
        name=p.name if p else (org.plan or "standard").replace("-", " ").title(),
        description=p.description if p else "",
        in_catalog=p is not None,
        price_month=p.price_month if p else None,
        seat_limit=org.seat_limit,
        seats_used=used,
        trial_ends_at=ends.isoformat() if ends else None,
        trial_days_left=(ends - date.today()).days if ends else None,
        trial_state=trial_state(ends),
    )
