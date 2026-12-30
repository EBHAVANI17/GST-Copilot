"""The firm and its employees: seats, roles, invitations, deactivation (M7, ADR 0030)."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from gst_copilot.api.auth import check_password, normalize_email, seats_used
from gst_copilot.config import get_settings
from gst_copilot.db.models import ComplianceTask, User
from gst_copilot.db.session import get_session
from gst_copilot.recon.gstin import is_valid as gstin_is_valid
from gst_copilot.workspace.activity import add_activity
from gst_copilot.workspace.deps import ROLE_RANK, Admin, CurrentUser, Owner, Principal
from gst_copilot.workspace.mailer import (
    email_enabled,
    invite_body,
    link,
    send_email,
    send_email_checked,
)
from gst_copilot.workspace.schemas import OrgOut, UserOut
from gst_copilot.workspace.security import create_token, hash_password_async, temporary_password

router = APIRouter(prefix="/org", tags=["team"])
Session = Annotated[AsyncSession, Depends(get_session)]
Role = Literal["owner", "admin", "manager", "staff"]


class OrgUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    gstin: str | None = Field(default=None, max_length=15)
    # "all": staff see every client; "assigned": only clients they lead or are on (M8).
    staff_client_scope: Literal["all", "assigned"] | None = None
    # Every member must turn on two-factor sign-in (M10).
    require_2fa: bool | None = None

    @field_validator("gstin")
    @classmethod
    def _gstin(cls, v: str | None) -> str | None:
        if v is None or not v.strip():
            return None
        v = v.strip().upper()
        if not gstin_is_valid(v):
            raise ValueError("not a valid GSTIN (format or check character)")
        return v


class MemberOut(UserOut):
    open_tasks: int = 0
    overdue_tasks: int = 0


class NewUser(BaseModel):
    email: str
    full_name: str = Field(min_length=2, max_length=200)
    role: Role = "staff"
    # Leave empty: with email set up, an invite link is emailed; otherwise a one-time
    # password is generated and returned once.
    password: str | None = None
    send_invite: bool = True

    _email = field_validator("email")(normalize_email)

    @field_validator("password")
    @classmethod
    def _pw(cls, v: str | None) -> str | None:
        return None if v is None or v == "" else check_password(v)


class CreatedUser(BaseModel):
    user: UserOut
    temporary_password: str | None  # shown once; the user must change it at first sign-in
    invite_sent: bool = False  # an email with a set-password link went out instead


class BulkResult(BaseModel):
    created: list[CreatedUser]
    errors: list[dict[str, str]]


class UserUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=200)
    role: Role | None = None
    is_active: bool | None = None


@router.get("", response_model=OrgOut)
async def get_org(principal: CurrentUser, session: Session) -> OrgOut:
    return OrgOut.of(principal.org, await seats_used(session, principal.org.id))


@router.patch("", response_model=OrgOut)
async def update_org(body: OrgUpdate, principal: Owner, session: Session) -> OrgOut:
    org = principal.org
    if body.name is not None:
        org.name = body.name.strip()
    if "gstin" in body.model_fields_set:
        org.gstin = body.gstin
    if body.staff_client_scope is not None:
        org.staff_client_scope = body.staff_client_scope
    if body.require_2fa is not None:
        if body.require_2fa and not principal.user.totp_enabled:
            raise HTTPException(
                status.HTTP_409_CONFLICT, "Turn on two-factor sign-in for yourself first."
            )
        org.require_2fa = body.require_2fa
    add_activity(
        session,
        org_id=org.id,
        user_id=principal.user.id,
        kind="org.updated",
        summary=f"{principal.user.full_name} updated firm details",
    )
    await session.commit()
    return OrgOut.of(org, await seats_used(session, org.id))


@router.get("/users", response_model=list[MemberOut])
async def list_users(principal: CurrentUser, session: Session) -> list[MemberOut]:
    """Everyone in the firm, with their open and overdue task counts (for assignment)."""
    from datetime import date

    users = (
        await session.execute(
            select(User).where(User.org_id == principal.org.id).order_by(User.full_name)
        )
    ).scalars()
    open_q = (
        select(ComplianceTask.assignee_id, func.count())
        .where(ComplianceTask.org_id == principal.org.id, ComplianceTask.status != "done")
        .group_by(ComplianceTask.assignee_id)
    )
    open_counts = dict((await session.execute(open_q)).all())
    overdue_counts = dict(
        (await session.execute(open_q.where(ComplianceTask.due_date < date.today()))).all()
    )
    return [
        MemberOut(
            **UserOut.of(u).model_dump(),
            open_tasks=open_counts.get(u.id, 0),
            overdue_tasks=overdue_counts.get(u.id, 0),
        )
        for u in users
    ]


async def _seat_check(session: AsyncSession, principal: Principal, adding: int) -> None:
    limit = principal.org.seat_limit
    if limit and await seats_used(session, principal.org.id) + adding > limit:
        raise HTTPException(
            status.HTTP_402_PAYMENT_REQUIRED,
            f"Your plan has {limit} seats and they are all in use. Deactivate someone "
            "or ask for more seats.",
        )


def _may_grant(principal: Principal, role: str) -> None:
    # Admins manage managers and staff; only owners create admins and owners.
    if ROLE_RANK[role] >= ROLE_RANK["admin"] and not principal.at_least("owner"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"Only an owner can grant the {role} role.")


async def _create(session: AsyncSession, principal: Principal, body: NewUser) -> CreatedUser:
    _may_grant(principal, body.role)
    if (await session.execute(select(User.id).where(User.email == body.email))).first():
        raise HTTPException(status.HTTP_409_CONFLICT, f"{body.email} already has an account.")
    temp = None if body.password else temporary_password()
    invite = temp is not None and body.send_invite and email_enabled()
    user = User(
        org_id=principal.org.id,
        email=body.email,
        full_name=body.full_name.strip(),
        password_hash=await hash_password_async(body.password or temp or ""),
        role=body.role,
        is_active=True,
        token_version=0,
        must_change_password=temp is not None,
        failed_logins=0,
    )
    session.add(user)
    await session.flush()
    add_activity(
        session,
        org_id=principal.org.id,
        user_id=principal.user.id,
        kind="user.created",
        summary=f"{principal.user.full_name} added {user.full_name} as {user.role}",
        details={"new_user_id": user.id},
    )
    # With an invite, nobody ever sees the random password: the link sets a new one.
    return CreatedUser(
        user=UserOut.of(user), temporary_password=None if invite else temp, invite_sent=invite
    )


async def _send_invite(principal: Principal, user: User) -> bool:
    hours = get_settings().invite_link_hours
    token = create_token(user.id, user.org_id, user.token_version, hours * 3600, "setpw")
    return await send_email(
        user.email,
        f"You are invited to {principal.org.name} on GST Copilot",
        invite_body(
            user.full_name,
            principal.org.name,
            principal.user.full_name,
            link(f"/ui/#setpw={token}"),
            hours,
        ),
        kind="invite",
        org_id=user.org_id,
    )


async def _deliver(session: AsyncSession, principal: Principal, created: list[CreatedUser]) -> None:
    """After commit: email the invites. A failed email falls back to a one-time password."""
    for c in created:
        if not c.invite_sent:
            continue
        user = await session.get(User, c.user.id)
        if user is None:
            continue
        if not await _send_invite(principal, user):
            temp = temporary_password()
            user.password_hash = await hash_password_async(temp)
            c.temporary_password, c.invite_sent = temp, False
    await session.commit()


@router.post("/users", response_model=CreatedUser, status_code=201)
async def add_user(body: NewUser, principal: Admin, session: Session) -> CreatedUser:
    """Add an employee. Uses one seat."""
    await _seat_check(session, principal, 1)
    created = await _create(session, principal, body)
    await session.commit()
    await _deliver(session, principal, [created])
    return created


@router.post("/users/bulk", response_model=BulkResult)
async def add_users_bulk(body: list[NewUser], principal: Admin, session: Session) -> BulkResult:
    """Add many employees at once (e.g. from a spreadsheet). Each row succeeds or fails alone."""
    if len(body) > 500:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "At most 500 users at once.")
    await _seat_check(session, principal, len(body))
    created: list[CreatedUser] = []
    errors: list[dict[str, str]] = []
    for row in body:
        try:
            async with session.begin_nested():
                created.append(await _create(session, principal, row))
        except HTTPException as exc:
            errors.append({"email": row.email, "error": str(exc.detail)})
    await session.commit()
    await _deliver(session, principal, created)
    return BulkResult(created=created, errors=errors)


async def _member(session: AsyncSession, principal: Principal, user_id: int) -> User:
    user = await session.get(User, user_id)
    if user is None or user.org_id != principal.org.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such user in your firm.")
    if (
        user.id != principal.user.id
        and not principal.at_least("owner")
        and ROLE_RANK[user.role] >= principal.rank
    ):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You cannot change a user of equal rank.")
    return user


async def _owners(session: AsyncSession, org_id: int) -> int:
    q = (
        select(func.count())
        .select_from(User)
        .where(User.org_id == org_id, User.role == "owner", User.is_active)
    )
    return int((await session.execute(q)).scalar_one())


@router.patch("/users/{user_id}", response_model=UserOut)
async def update_user(
    user_id: int, body: UserUpdate, principal: Admin, session: Session
) -> UserOut:
    user = await _member(session, principal, user_id)
    if (
        body.is_active is False
        and user.role == "owner"
        and await _owners(session, user.org_id) <= 1
    ):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "A firm needs at least one owner.")
    is_self = user.id == principal.user.id
    if is_self and (body.role is not None or body.is_active is False):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "You cannot change your own role or access."
        )
    changes: list[str] = []
    if body.full_name is not None:
        user.full_name = body.full_name.strip()
        changes.append("name")
    if body.role is not None and body.role != user.role:
        _may_grant(principal, body.role)
        if user.role == "owner" and await _owners(session, user.org_id) <= 1:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "A firm needs at least one owner.")
        user.role = body.role
        user.token_version += 1  # new rights take effect at once
        changes.append(f"role={body.role}")
    if body.is_active is not None and body.is_active != user.is_active:
        if body.is_active:  # reactivation uses a seat again
            await _seat_check(session, principal, 1)
        user.is_active = body.is_active
        user.token_version += 1
        changes.append("activated" if body.is_active else "deactivated")
    if changes:
        add_activity(
            session,
            org_id=principal.org.id,
            user_id=principal.user.id,
            kind="user.updated",
            summary=f"{principal.user.full_name} updated {user.full_name}: {', '.join(changes)}",
            details={"target_user_id": user.id},
        )
    await session.commit()
    return UserOut.of(user)


@router.post("/users/{user_id}/send-invite", response_model=CreatedUser)
async def send_invite(user_id: int, principal: Admin, session: Session) -> CreatedUser:
    """Email the user a fresh link to set their password (invite again, or reset)."""
    if not email_enabled():
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Email is not set up.")
    user = await _member(session, principal, user_id)
    if not user.is_active:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Reactivate the user first.")
    if not await _send_invite(principal, user):
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "The email could not be sent.")
    add_activity(
        session,
        org_id=principal.org.id,
        user_id=principal.user.id,
        kind="user.invited",
        summary=f"{principal.user.full_name} emailed a sign-in link to {user.full_name}",
    )
    await session.commit()
    return CreatedUser(user=UserOut.of(user), temporary_password=None, invite_sent=True)


@router.post("/users/{user_id}/reset-password", response_model=CreatedUser)
async def reset_password(user_id: int, principal: Admin, session: Session) -> CreatedUser:
    """Give the user a one-time password and sign them out everywhere."""
    user = await _member(session, principal, user_id)
    temp = temporary_password()
    user.password_hash = await hash_password_async(temp)
    user.must_change_password = True
    user.token_version += 1
    user.failed_logins = 0
    user.locked_until = None
    add_activity(
        session,
        org_id=principal.org.id,
        user_id=principal.user.id,
        kind="user.password_reset",
        summary=f"{principal.user.full_name} reset the password of {user.full_name}",
    )
    await session.commit()
    return CreatedUser(user=UserOut.of(user), temporary_password=temp)


@router.post("/users/{user_id}/reset-2fa", response_model=UserOut)
async def reset_two_factor(user_id: int, principal: Admin, session: Session) -> UserOut:
    """Turn off two-factor sign-in for someone who lost their phone and recovery codes.
    Signs them out everywhere; if the firm requires 2FA they enrol again at next sign-in."""
    user = await _member(session, principal, user_id)
    if user.id == principal.user.id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Use your own account menu for this.")
    user.totp_enabled = False
    user.totp_secret = None
    user.totp_last_step = None
    user.recovery_codes = None
    user.token_version += 1
    add_activity(
        session,
        org_id=principal.org.id,
        user_id=principal.user.id,
        kind="user.2fa_reset",
        summary=f"{principal.user.full_name} reset two-factor sign-in for {user.full_name}",
    )
    await session.commit()
    return UserOut.of(user)


class TestEmailOut(BaseModel):
    sent: bool
    to: str
    detail: str


@router.post("/test-email", response_model=TestEmailOut)
async def test_email(principal: Admin) -> TestEmailOut:
    """Send a test email to yourself, to check the server's email settings."""
    to = principal.user.email
    s = get_settings()
    problem = await send_email_checked(
        to,
        "GST Copilot test email",
        f"Hello {principal.user.full_name},\n\n"
        f"Email from GST Copilot works for {principal.org.name}. Invites, password resets "
        f"and due-date reminders will be sent from {s.email_from}.\n\n"
        f"Links in emails point to {s.app_base_url}. If that is not the address you open "
        "GST Copilot at, set APP_BASE_URL on the server.\n",
    )
    if problem:
        return TestEmailOut(sent=False, to=to, detail=problem)
    note = ""
    if "localhost" in s.app_base_url:
        note = " APP_BASE_URL still points to localhost: set it to your site's address."
    return TestEmailOut(
        sent=True, to=to, detail=f"Sent to {to}. Check the inbox and spam folder.{note}"
    )
