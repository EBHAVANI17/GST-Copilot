"""The firm's taxpayer clients (M7, ADR 0030)."""

import csv
import io
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from pydantic import BaseModel, Field, ValidationError, model_validator
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from gst_copilot.countries import normalise_tax_id, region_of
from gst_copilot.db.models import Activity, Client, ClientMember, ComplianceTask, User
from gst_copilot.db.session import get_session
from gst_copilot.tds.ids import clean, is_tan, pan_from_gstin
from gst_copilot.workspace.access import can_see, visible_clients
from gst_copilot.workspace.activity import add_activity
from gst_copilot.workspace.deps import Admin, CurrentUser, Manager, Principal
from gst_copilot.workspace.schemas import ActivityOut, ClientOut, TaskOut

router = APIRouter(prefix="/clients", tags=["clients"])
Session = Annotated[AsyncSession, Depends(get_session)]
Frequency = Literal["monthly", "quarterly"]
Country = Literal["IN", "AE"]
CSV_COLUMNS = [
    "name",
    "gstin",
    "country",
    "tan",
    "trade_name",
    "filing_frequency",
    "contact_name",
    "contact_email",
    "contact_phone",
    "assigned_email",
    "notes",
]


def _tan(v: str | None, country: str = "IN") -> str | None:
    v = clean(v)
    if not v:
        return None
    if country != "IN":
        raise ValueError("TAN applies to Indian clients only")
    if not is_tan(v):
        raise ValueError("not a valid TAN (4 letters, 5 digits, 1 letter, e.g. BLRA12345B)")
    return v


class ClientIn(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    gstin: str = Field(max_length=20, description="GSTIN in India, TRN in the UAE")
    country: Country = "IN"
    tan: str | None = Field(default=None, max_length=12, description="TAN, if it deducts TDS")
    trade_name: str | None = Field(default=None, max_length=200)
    filing_frequency: Frequency = "monthly"
    contact_name: str | None = Field(default=None, max_length=200)
    contact_email: str | None = Field(default=None, max_length=254)
    contact_phone: str | None = Field(default=None, max_length=30)
    notes: str | None = Field(default=None, max_length=5000)
    assigned_to: int | None = None

    @model_validator(mode="after")
    def _tax_id(self) -> "ClientIn":
        self.gstin = normalise_tax_id(self.country, self.gstin)
        self.tan = _tan(self.tan, self.country)
        return self


class ClientUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    tan: str | None = Field(default=None, max_length=12, description="Empty string removes it")
    trade_name: str | None = Field(default=None, max_length=200)
    filing_frequency: Frequency | None = None
    contact_name: str | None = Field(default=None, max_length=200)
    contact_email: str | None = Field(default=None, max_length=254)
    contact_phone: str | None = Field(default=None, max_length=30)
    notes: str | None = Field(default=None, max_length=5000)
    assigned_to: int | None = None
    is_active: bool | None = None


class ClientDetail(BaseModel):
    client: ClientOut
    members: list[int]  # user ids working on the client besides its lead (M8)
    tasks: list[TaskOut]
    activity: list[ActivityOut]


class MemberIn(BaseModel):
    user_id: int


class ImportResult(BaseModel):
    created: int
    errors: list[dict[str, str]]


async def get_client(session: AsyncSession, principal: Principal, client_id: int) -> Client:
    """The client, if it belongs to the caller's firm; otherwise 404 (never 403: no probing)."""
    c = await session.get(Client, client_id)
    if c is None or c.org_id != principal.org.id or not await can_see(session, principal, c):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such client in your firm.")
    return c


async def _check_assignee(session: AsyncSession, principal: Principal, user_id: int | None) -> None:
    if user_id is None:
        return
    u = await session.get(User, user_id)
    if u is None or u.org_id != principal.org.id or not u.is_active:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "Assignee is not an active member."
        )


async def _duplicate(session: AsyncSession, org_id: int, gstin: str) -> bool:
    q = select(Client.id).where(Client.org_id == org_id, Client.gstin == gstin)
    return (await session.execute(q)).first() is not None


@router.get("", response_model=list[ClientOut])
async def list_clients(
    principal: CurrentUser,
    session: Session,
    q: Annotated[str | None, Query(max_length=100, description="Name or GSTIN")] = None,
    assigned: Annotated[str | None, Query(description='"me", "none" or a user id')] = None,
    include_archived: bool = False,
) -> list[ClientOut]:
    stmt = select(Client).where(Client.org_id == principal.org.id)
    vis = visible_clients(principal)
    if vis is not None:
        stmt = stmt.where(vis)
    if not include_archived:
        stmt = stmt.where(Client.is_active)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(Client.name.ilike(like), Client.gstin.ilike(like), Client.trade_name.ilike(like))
        )
    if assigned == "me":
        stmt = stmt.where(Client.assigned_to == principal.user.id)
    elif assigned == "none":
        stmt = stmt.where(Client.assigned_to.is_(None))
    elif assigned and assigned.isdigit():
        stmt = stmt.where(Client.assigned_to == int(assigned))
    clients = list((await session.execute(stmt.order_by(Client.name).limit(2000))).scalars())
    open_q = (
        select(ComplianceTask.client_id, func.count())
        .where(ComplianceTask.org_id == principal.org.id, ComplianceTask.status != "done")
        .group_by(ComplianceTask.client_id)
    )
    open_counts = dict((await session.execute(open_q)).all())
    overdue = dict(
        (await session.execute(open_q.where(ComplianceTask.due_date < date.today()))).all()
    )
    return [ClientOut.of(c, open_counts.get(c.id, 0), overdue.get(c.id, 0)) for c in clients]


@router.post("", response_model=ClientOut, status_code=201)
async def create_client(body: ClientIn, principal: Manager, session: Session) -> ClientOut:
    if await _duplicate(session, principal.org.id, body.gstin):
        raise HTTPException(status.HTTP_409_CONFLICT, f"Client {body.gstin} already exists.")
    await _check_assignee(session, principal, body.assigned_to)
    c = Client(
        org_id=principal.org.id,
        state_code=region_of(body.country, body.gstin),
        pan=pan_from_gstin(body.gstin) if body.country == "IN" else None,
        is_active=True,
        **body.model_dump(),
    )
    session.add(c)
    await session.flush()
    add_activity(
        session,
        org_id=principal.org.id,
        user_id=principal.user.id,
        client_id=c.id,
        kind="client.created",
        summary=f"{principal.user.full_name} added client {c.name}",
    )
    await session.commit()
    return ClientOut.of(c)


@router.post("/import", response_model=ImportResult)
async def import_clients(
    principal: Manager,
    session: Session,
    file: Annotated[UploadFile, File(description=f"CSV with columns: {', '.join(CSV_COLUMNS)}")],
) -> ImportResult:
    """Bulk-add clients from a CSV. Rows with errors are skipped and reported by line."""
    data = await file.read(2 * 1024 * 1024 + 1)
    if len(data) > 2 * 1024 * 1024:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "Larger than 2 MB.")
    try:
        reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig")))
    except UnicodeDecodeError:
        raise HTTPException(422, "Not a UTF-8 CSV file.") from None
    if not reader.fieldnames or not {"name", "gstin"} <= set(reader.fieldnames):
        raise HTTPException(422, "The CSV needs at least the columns name and gstin.")
    members = {
        u.email: u.id
        for u in (
            await session.execute(
                select(User).where(User.org_id == principal.org.id, User.is_active)
            )
        ).scalars()
    }
    created, errors, seen = 0, [], set()
    for line, row in enumerate(reader, start=2):
        if line > 5001:
            errors.append({"line": str(line), "error": "Stopped: at most 5,000 rows."})
            break
        row = {k: (v or "").strip() for k, v in row.items() if k}
        email = row.pop("assigned_email", "").lower()
        if email and email not in members:
            errors.append({"line": str(line), "error": f"No active member {email}."})
            continue
        try:
            body = ClientIn(
                **{k: v for k, v in row.items() if v and k in ClientIn.model_fields},
                assigned_to=members.get(email),
            )
        except ValidationError as exc:
            msg = "; ".join(
                f"{e['loc'][0] if e['loc'] else 'gstin'}: {e['msg']}" for e in exc.errors()
            )
            errors.append({"line": str(line), "error": msg})
            continue
        if body.gstin in seen or await _duplicate(session, principal.org.id, body.gstin):
            errors.append({"line": str(line), "error": f"{body.gstin} already exists."})
            continue
        seen.add(body.gstin)
        session.add(
            Client(
                org_id=principal.org.id,
                state_code=region_of(body.country, body.gstin),
                pan=pan_from_gstin(body.gstin) if body.country == "IN" else None,
                is_active=True,
                **body.model_dump(),
            )
        )
        created += 1
    if created:
        add_activity(
            session,
            org_id=principal.org.id,
            user_id=principal.user.id,
            kind="client.imported",
            summary=f"{principal.user.full_name} imported {created} clients",
        )
    await session.commit()
    return ImportResult(created=created, errors=errors)


@router.get("/{client_id}", response_model=ClientDetail)
async def client_detail(client_id: int, principal: CurrentUser, session: Session) -> ClientDetail:
    c = await get_client(session, principal, client_id)
    members = await _members(session, c.id)
    tasks = list(
        (
            await session.execute(
                select(ComplianceTask)
                .where(ComplianceTask.client_id == c.id)
                .order_by(ComplianceTask.status == "done", ComplianceTask.due_date)
            )
        ).scalars()
    )
    rows = (
        await session.execute(
            select(Activity, User.full_name)
            .outerjoin(User, User.id == Activity.user_id)
            .where(Activity.org_id == principal.org.id, Activity.client_id == c.id)
            .order_by(Activity.created_at.desc(), Activity.id.desc())
            .limit(50)
        )
    ).all()
    open_tasks = [t for t in tasks if t.status != "done"]
    return ClientDetail(
        client=ClientOut.of(
            c, len(open_tasks), sum(1 for t in open_tasks if TaskOut.of(t).overdue)
        ),
        members=members,
        tasks=[TaskOut.of(t, c.name) for t in tasks],
        activity=[
            ActivityOut(
                id=a.id,
                kind=a.kind,
                summary=a.summary,
                user_id=a.user_id,
                user_name=name,
                client_id=a.client_id,
                task_id=a.task_id,
                created_at=a.created_at,
            )
            for a, name in rows
        ],
    )


async def _members(session: AsyncSession, client_id: int) -> list[int]:
    q = select(ClientMember.user_id).where(ClientMember.client_id == client_id)
    return sorted(uid for (uid,) in (await session.execute(q)).all())


@router.post("/{client_id}/members", response_model=list[int], status_code=201)
async def add_member(
    client_id: int, body: MemberIn, principal: Manager, session: Session
) -> list[int]:
    """Let another employee work on this client (and see it when access is restricted)."""
    c = await get_client(session, principal, client_id)
    await _check_assignee(session, principal, body.user_id)
    if body.user_id not in await _members(session, c.id):
        session.add(ClientMember(client_id=c.id, user_id=body.user_id))
        user = await session.get(User, body.user_id)
        add_activity(
            session,
            org_id=principal.org.id,
            user_id=principal.user.id,
            client_id=c.id,
            kind="client.member_added",
            summary=f"{principal.user.full_name} added "
            f"{user.full_name if user else 'a member'} to {c.name}",
        )
        await session.commit()
    return await _members(session, c.id)


@router.delete("/{client_id}/members/{user_id}", response_model=list[int])
async def remove_member(
    client_id: int, user_id: int, principal: Manager, session: Session
) -> list[int]:
    c = await get_client(session, principal, client_id)
    row = (
        await session.execute(
            select(ClientMember).where(
                ClientMember.client_id == c.id, ClientMember.user_id == user_id
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not a member of this client.")
    await session.delete(row)
    user = await session.get(User, user_id)
    add_activity(
        session,
        org_id=principal.org.id,
        user_id=principal.user.id,
        client_id=c.id,
        kind="client.member_removed",
        summary=f"{principal.user.full_name} removed "
        f"{user.full_name if user else 'a member'} from {c.name}",
    )
    await session.commit()
    return await _members(session, c.id)


@router.patch("/{client_id}", response_model=ClientOut)
async def update_client(
    client_id: int, body: ClientUpdate, principal: CurrentUser, session: Session
) -> ClientOut:
    """Managers change anything; the assigned employee may update contacts and notes."""
    c = await get_client(session, principal, client_id)
    fields = body.model_fields_set
    staff_fields = {"contact_name", "contact_email", "contact_phone", "notes"}
    if not principal.at_least("manager") and (
        c.assigned_to != principal.user.id or not fields <= staff_fields
    ):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Only managers can change this. Assigned staff may update contacts and notes.",
        )
    if "assigned_to" in fields:
        await _check_assignee(session, principal, body.assigned_to)
    if "tan" in fields:
        try:
            body.tan = _tan(body.tan, c.country or "IN")
        except ValueError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from None
    for f in fields:
        value = getattr(body, f)
        if f in {"name", "filing_frequency", "is_active"} and value is None:
            continue
        setattr(c, f, value)
    add_activity(
        session,
        org_id=principal.org.id,
        user_id=principal.user.id,
        client_id=c.id,
        kind="client.updated",
        summary=f"{principal.user.full_name} updated {c.name}: {', '.join(sorted(fields))}",
    )
    await session.commit()
    return ClientOut.of(c)


@router.delete("/{client_id}", status_code=204)
async def delete_client(client_id: int, principal: Admin, session: Session) -> None:
    """Delete a client and its tasks for good. To keep history, archive instead."""
    c = await get_client(session, principal, client_id)
    add_activity(
        session,
        org_id=principal.org.id,
        user_id=principal.user.id,
        kind="client.deleted",
        summary=f"{principal.user.full_name} deleted client {c.name} ({c.gstin})",
    )
    await session.delete(c)
    await session.commit()
