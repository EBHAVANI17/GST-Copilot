"""Announcements and system status for platform admins (ADR 0050).

Announcements are banners in the workspace: for every firm or one firm, from a start time
to an optional end time. Anyone signed in reads the ones that apply to them now.

System status lists what this deployment is set up to do (email, Google and Microsoft
sign-in, scheduled jobs, sign-up, admins' two-factor) and how to fix what is missing.
It reports whether a setting is present, never its value.
"""

from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import func, or_, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from gst_copilot import __version__
from gst_copilot.api.platform import PlatformAdmin, admin_emails
from gst_copilot.config import get_settings
from gst_copilot.db.models import Announcement, Organization, User
from gst_copilot.db.session import get_session
from gst_copilot.workspace.deps import CurrentUser
from gst_copilot.workspace.mailer import email_enabled

router = APIRouter(prefix="/announcements", tags=["announcements"])
platform_router = APIRouter(prefix="/platform", tags=["platform"])
Session = Annotated[AsyncSession, Depends(get_session)]
Level = Literal["info", "warning", "maintenance"]


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(d: datetime | None) -> datetime | None:
    if d is None:
        return None
    return d if d.tzinfo else d.replace(tzinfo=UTC)


class AnnouncementOut(BaseModel):
    id: int
    title: str
    body: str
    level: str
    firm_id: int | None
    firm_name: str | None
    starts_at: str
    ends_at: str | None
    state: Literal["scheduled", "live", "ended"]
    created_by: str | None
    created_at: str | None


def _state(a: Announcement, now: datetime) -> Literal["scheduled", "live", "ended"]:
    ends = _aware(a.ends_at)
    if ends is not None and ends <= now:
        return "ended"
    starts = _aware(a.starts_at)
    return "scheduled" if starts is not None and starts > now else "live"


def _out(a: Announcement, firm: str | None, author: str | None) -> AnnouncementOut:
    now = _now()
    return AnnouncementOut(
        id=a.id,
        title=a.title,
        body=a.body,
        level=a.level,
        firm_id=a.org_id,
        firm_name=firm,
        starts_at=(_aware(a.starts_at) or now).isoformat(),
        ends_at=e.isoformat() if (e := _aware(a.ends_at)) else None,
        state=_state(a, now),
        created_by=author,
        created_at=c.isoformat() if (c := _aware(a.created_at)) else None,
    )


class CurrentOut(BaseModel):
    id: int
    title: str
    body: str
    level: str


@router.get("/current", response_model=list[CurrentOut])
async def current(principal: CurrentUser, session: Session) -> list[CurrentOut]:
    now = _now()
    rows = await session.execute(
        select(Announcement)
        .where(
            or_(Announcement.org_id.is_(None), Announcement.org_id == principal.org.id),
            Announcement.starts_at <= now,
            or_(Announcement.ends_at.is_(None), Announcement.ends_at > now),
        )
        .order_by(Announcement.starts_at.desc())
        .limit(5)
    )
    return [CurrentOut(id=a.id, title=a.title, body=a.body, level=a.level) for a in rows.scalars()]


class AnnouncementIn(BaseModel):
    title: str = Field(min_length=3, max_length=120)
    body: str = Field(default="", max_length=1000)
    level: Level = "info"
    firm_id: int | None = None  # None: every firm
    starts_at: datetime | None = None  # None: now
    ends_at: datetime | None = None

    @field_validator("title")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = v.strip()
        if len(v) < 3:
            raise ValueError("Give a title of at least 3 characters.")
        return v

    @model_validator(mode="after")
    def _times(self) -> "AnnouncementIn":
        start = _aware(self.starts_at) or _now()
        end = _aware(self.ends_at)
        if end is not None and end <= start:
            raise ValueError("The end time must be after the start time.")
        return self


async def _list(session: AsyncSession, where: list[object] | None = None) -> list[AnnouncementOut]:
    stmt = (
        select(Announcement, Organization.name, User.full_name)
        .outerjoin(Organization, Organization.id == Announcement.org_id)
        .outerjoin(User, User.id == Announcement.created_by)
        .order_by(Announcement.starts_at.desc())
        .limit(200)
    )
    if where:
        stmt = stmt.where(*where)  # type: ignore[arg-type]
    return [_out(a, firm, author) for a, firm, author in (await session.execute(stmt)).all()]


@platform_router.get("/announcements", response_model=list[AnnouncementOut])
async def list_announcements(principal: PlatformAdmin, session: Session) -> list[AnnouncementOut]:
    return await _list(session)


async def _check_firm(session: AsyncSession, firm_id: int | None) -> None:
    if firm_id is not None and await session.get(Organization, firm_id) is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "No such firm.")


@platform_router.post("/announcements", response_model=AnnouncementOut, status_code=201)
async def create_announcement(
    body: AnnouncementIn, principal: PlatformAdmin, session: Session
) -> AnnouncementOut:
    await _check_firm(session, body.firm_id)
    a = Announcement(
        title=body.title,
        body=body.body.strip(),
        level=body.level,
        org_id=body.firm_id,
        starts_at=_aware(body.starts_at) or _now(),
        ends_at=_aware(body.ends_at),
        created_by=principal.user.id,
    )
    session.add(a)
    await session.commit()
    return (await _list(session, [Announcement.id == a.id]))[0]


@platform_router.put("/announcements/{ann_id}", response_model=AnnouncementOut)
async def update_announcement(
    ann_id: int, body: AnnouncementIn, principal: PlatformAdmin, session: Session
) -> AnnouncementOut:
    a = await session.get(Announcement, ann_id)
    if a is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such announcement.")
    await _check_firm(session, body.firm_id)
    a.title, a.body, a.level, a.org_id = body.title, body.body.strip(), body.level, body.firm_id
    a.starts_at = _aware(body.starts_at) or _aware(a.starts_at) or _now()
    a.ends_at = _aware(body.ends_at)
    await session.commit()
    return (await _list(session, [Announcement.id == a.id]))[0]


@platform_router.post("/announcements/{ann_id}/end", response_model=AnnouncementOut)
async def end_announcement(
    ann_id: int, principal: PlatformAdmin, session: Session
) -> AnnouncementOut:
    a = await session.get(Announcement, ann_id)
    if a is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such announcement.")
    now = _now()
    if _state(a, now) != "ended":
        a.ends_at = now
        if (_aware(a.starts_at) or now) > now:
            a.starts_at = now
        await session.commit()
    return (await _list(session, [Announcement.id == a.id]))[0]


@platform_router.delete("/announcements/{ann_id}", status_code=204)
async def delete_announcement(ann_id: int, principal: PlatformAdmin, session: Session) -> None:
    a = await session.get(Announcement, ann_id)
    if a is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such announcement.")
    await session.delete(a)
    await session.commit()


# ---------------------------------------------------------------- system status


class Check(BaseModel):
    key: str
    group: str
    label: str
    status: Literal["ok", "warn", "bad", "info"]
    detail: str
    fix: str = ""


class AdminStatus(BaseModel):
    email: str
    name: str | None
    has_account: bool
    two_factor: bool


class SystemOut(BaseModel):
    version: str
    environment: str
    database_revision: str | None
    app_base_url: str
    checks: list[Check]
    admins: list[AdminStatus]
    ops: Any = None  # ADR 0053: OpsSummary (jobs, recent errors, email failures)


@platform_router.get("/system", response_model=SystemOut)
async def system_status(principal: PlatformAdmin, session: Session) -> SystemOut:
    s = get_settings()
    live = s.app_env in ("staging", "production")
    checks: list[Check] = []

    def add(key: str, group: str, label: str, st: str, detail: str, fix: str = "") -> None:
        checks.append(Check(key=key, group=group, label=label, status=st, detail=detail, fix=fix))

    revision = None
    try:
        async with session.begin_nested():
            revision = (
                await session.execute(text("SELECT version_num FROM alembic_version"))
            ).scalar()
        add("database", "Core", "Database", "ok", f"Connected. Schema version {revision}.")
    except DBAPIError:
        add("database", "Core", "Database", "ok", "Connected.")

    local_url = "localhost" in s.app_base_url or "127.0.0.1" in s.app_base_url
    add(
        "base_url",
        "Core",
        "Site address",
        "warn" if (local_url and live) else "ok",
        f"Links in emails point to {s.app_base_url}.",
        "Set APP_BASE_URL to the address you open GST Copilot at, for example "
        "https://gst-copilot-xxxx.onrender.com."
        if (local_url and live)
        else "",
    )
    if s.email_backend == "smtp" and s.smtp_host:
        add(
            "email",
            "Email",
            "Outgoing email",
            "ok",
            f"Sending through {s.smtp_host}:{s.smtp_port} as {s.email_from}.",
            'Use "Send me a test email" below to confirm it arrives.',
        )
    elif s.email_backend == "smtp":
        add(
            "email",
            "Email",
            "Outgoing email",
            "bad",
            "EMAIL_BACKEND is smtp but SMTP_HOST is empty.",
            "Set SMTP_HOST, SMTP_PORT, SMTP_USERNAME, SMTP_PASSWORD and EMAIL_FROM. "
            "See docs/deploy/email.md.",
        )
    else:
        add(
            "email",
            "Email",
            "Outgoing email",
            "warn",
            "Email is off. Invites show a one-time password instead, and nobody gets "
            "password resets, due-date reminders or support replies by email.",
            "Set EMAIL_BACKEND=smtp and the SMTP settings (a free Brevo or Gmail account "
            "works). See docs/deploy/email.md.",
        )

    for name, cid, secret in (
        ("Google", s.google_client_id, s.google_client_secret),
        ("Microsoft", s.microsoft_client_id, s.microsoft_client_secret),
    ):
        key = name.lower()
        if cid and secret:
            add(f"sso_{key}", "Sign-in", f"Sign in with {name}", "ok", "Shown on the sign-in page.")
        elif cid or secret:
            add(
                f"sso_{key}",
                "Sign-in",
                f"Sign in with {name}",
                "bad",
                "Only one of the client ID and secret is set, so the button is hidden.",
                f"Set both {key.upper()}_CLIENT_ID and {key.upper()}_CLIENT_SECRET.",
            )
        else:
            add(
                f"sso_{key}",
                "Sign-in",
                f"Sign in with {name}",
                "info",
                "Not set up (optional).",
                f"Set {key.upper()}_CLIENT_ID and {key.upper()}_CLIENT_SECRET. "
                "See docs/deploy/sign-in-with-google-microsoft.md.",
            )
    add(
        "signup",
        "Sign-in",
        "Open sign-up",
        "info" if s.allow_signup else "ok",
        "Anyone can create a new firm from the sign-in page."
        if s.allow_signup
        else "Only you can add firms; people join a firm by invitation.",
        "Set ALLOW_SIGNUP=false when you no longer want new firms to sign up on their own."
        if s.allow_signup
        else "",
    )
    # ADR 0053: from the recorded runs, emails and errors, not only the settings.
    from gst_copilot.api.ops import job_check, ops_summary

    ops = await ops_summary(session)
    add("jobs", "Automation", "Daily jobs", *job_check(bool(s.jobs_token), ops))
    if email_enabled():
        bad = ops.emails_gave_up_7d
        add(
            "email_delivery",
            "Email",
            "Email delivery",
            "bad" if bad else ("warn" if ops.emails_failed_7d else "ok"),
            f"Last 7 days: {ops.emails_failed_7d} waiting to retry, {bad} given up."
            if bad or ops.emails_failed_7d
            else "No failed email in the last 7 days.",
            "Open the Email log to see why, and retry." if bad or ops.emails_failed_7d else "",
        )
    add(
        "errors",
        "Reliability",
        "Server errors",
        "warn" if ops.errors_24h else "ok",
        f"{ops.errors_24h} unhandled error(s) in the last 24 hours. See Recent errors below."
        if ops.errors_24h
        else "No unhandled errors in the last 24 hours.",
        "Give the request ID to whoever maintains the code; it finds the full log line."
        if ops.errors_24h
        else "",
    )
    add(
        "rate_limit",
        "Security",
        "Rate limits",
        "ok" if s.rate_limit_enabled else "warn",
        "Sign-in and API calls are rate limited."
        if s.rate_limit_enabled
        else "Rate limiting is off.",
        "" if s.rate_limit_enabled else "Set RATE_LIMIT_ENABLED=true.",
    )
    if s.metrics_enabled:
        add(
            "metrics",
            "Security",
            "Metrics endpoint",
            "ok" if s.metrics_token or live else "info",
            "/metrics needs a token."
            if s.metrics_token
            else "/metrics is closed: no METRICS_TOKEN is set."
            if live
            else "/metrics is open (local or CI only).",
            "" if s.metrics_token else "To read metrics, set METRICS_TOKEN.",
        )

    emails = admin_emails()
    users = (
        {
            u.email.lower(): u
            for u in (
                await session.execute(select(User).where(func.lower(User.email).in_(emails)))
            ).scalars()
        }
        if emails
        else {}
    )
    admins = [
        AdminStatus(
            email=e,
            name=users[e].full_name if e in users else None,
            has_account=e in users,
            two_factor=bool(users[e].totp_enabled) if e in users else False,
        )
        for e in emails
    ]
    missing_2fa = [a.email for a in admins if a.has_account and not a.two_factor]
    add(
        "admins_2fa",
        "Security",
        "Platform admins' two-factor sign-in",
        "ok" if not missing_2fa else ("bad" if live else "warn"),
        f"{len(admins)} platform admin(s) named in PLATFORM_ADMIN_EMAILS."
        + (f" Without two-factor: {', '.join(missing_2fa)}." if missing_2fa else ""),
        "Each admin turns it on from the account menu, Two-factor sign-in. On a live server "
        "the console stays closed to an admin without it."
        if missing_2fa
        else "",
    )
    order = {"bad": 0, "warn": 1, "info": 2, "ok": 3}
    checks.sort(key=lambda c: order[c.status])
    return SystemOut(
        version=__version__,
        environment=s.app_env,
        database_revision=revision,
        app_base_url=s.app_base_url,
        checks=checks,
        admins=admins,
        ops=ops.model_dump(),
    )
