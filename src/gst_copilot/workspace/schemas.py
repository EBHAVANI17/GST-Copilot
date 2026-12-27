"""Response models shared by the workspace routes."""

from datetime import date, datetime

from pydantic import BaseModel

from gst_copilot.db.models import Client, ComplianceTask, Organization, User


class UserOut(BaseModel):
    id: int
    email: str
    full_name: str
    role: str
    is_active: bool
    must_change_password: bool
    email_reminders: bool = True
    totp_enabled: bool = False
    email_verified: bool = True  # ADR 0054
    last_login_at: datetime | None
    created_at: datetime | None

    @classmethod
    def of(cls, u: User) -> "UserOut":
        return cls(
            id=u.id,
            email=u.email,
            full_name=u.full_name,
            role=u.role,
            is_active=u.is_active,
            must_change_password=u.must_change_password,
            email_reminders=u.email_reminders is not False,
            totp_enabled=bool(u.totp_enabled),
            email_verified=u.email_verified_at is not None,
            last_login_at=u.last_login_at,
            created_at=u.created_at,
        )


class OrgOut(BaseModel):
    id: int
    name: str
    slug: str
    gstin: str | None
    seat_limit: int  # 0 = unlimited
    seats_used: int
    staff_client_scope: str = "all"
    require_2fa: bool = False
    plan: str = "standard"
    retention_days: int | None = None  # None: the platform default

    @classmethod
    def of(cls, o: Organization, seats_used: int) -> "OrgOut":
        return cls(
            id=o.id,
            name=o.name,
            slug=o.slug,
            gstin=o.gstin,
            seat_limit=o.seat_limit,
            seats_used=seats_used,
            staff_client_scope=o.staff_client_scope or "all",
            require_2fa=bool(o.require_2fa),
            plan=o.plan or "standard",
            retention_days=o.retention_days,
        )


class ClientOut(BaseModel):
    id: int
    name: str
    trade_name: str | None
    gstin: str  # the tax registration number: GSTIN in India, TRN in the UAE
    state_code: str
    country: str
    pan: str | None = None
    tan: str | None = None
    filing_frequency: str
    contact_name: str | None
    contact_email: str | None
    contact_phone: str | None
    notes: str | None
    assigned_to: int | None
    is_active: bool
    open_tasks: int = 0
    overdue_tasks: int = 0

    @classmethod
    def of(cls, c: Client, open_tasks: int = 0, overdue_tasks: int = 0) -> "ClientOut":
        return cls(
            id=c.id,
            name=c.name,
            trade_name=c.trade_name,
            gstin=c.gstin,
            country=c.country or "IN",
            pan=c.pan,
            tan=c.tan,
            state_code=c.state_code,
            filing_frequency=c.filing_frequency,
            contact_name=c.contact_name,
            contact_email=c.contact_email,
            contact_phone=c.contact_phone,
            notes=c.notes,
            assigned_to=c.assigned_to,
            is_active=c.is_active,
            open_tasks=open_tasks,
            overdue_tasks=overdue_tasks,
        )


class TaskOut(BaseModel):
    id: int
    client_id: int
    client_name: str | None = None
    title: str
    kind: str
    period: str | None
    due_date: date | None
    status: str
    priority: str
    assignee_id: int | None
    notes: str | None
    overdue: bool
    created_at: datetime | None
    completed_at: datetime | None

    @classmethod
    def of(cls, t: ComplianceTask, client_name: str | None = None) -> "TaskOut":
        return cls(
            id=t.id,
            client_id=t.client_id,
            client_name=client_name,
            title=t.title,
            kind=t.kind,
            period=t.period,
            due_date=t.due_date,
            status=t.status,
            priority=t.priority,
            assignee_id=t.assignee_id,
            notes=t.notes,
            overdue=bool(t.due_date and t.status != "done" and t.due_date < date.today()),
            created_at=t.created_at,
            completed_at=t.completed_at,
        )


class ActivityOut(BaseModel):
    id: int
    kind: str
    summary: str
    user_id: int | None
    user_name: str | None
    client_id: int | None
    task_id: int | None
    created_at: datetime | None
