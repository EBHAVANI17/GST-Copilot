"""Admin console helpers: quick search and firm notes (ADR 0051).

Quick search finds firms, users and support tickets by name, email, slug, subject or
number, a few of each, for the console's Ctrl+K box. Firm notes are platform admins'
private notes about a firm: the firm never sees them and they are not in its export.
"""

from datetime import UTC
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from gst_copilot.api.platform import PlatformAdmin
from gst_copilot.db.models import FirmNote, Organization, SupportTicket, User
from gst_copilot.db.session import get_session

router = APIRouter(prefix="/platform", tags=["platform"])
Session = Annotated[AsyncSession, Depends(get_session)]
PER_KIND = 6


class Hit(BaseModel):
    kind: str  # firm | user | ticket
    id: int
    title: str
    subtitle: str


class SearchOut(BaseModel):
    firms: list[Hit]
    users: list[Hit]
    tickets: list[Hit]


@router.get("/search", response_model=SearchOut)
async def quick_search(
    principal: PlatformAdmin,
    session: Session,
    q: Annotated[str, Query(min_length=1, max_length=100)],
) -> SearchOut:
    text = q.strip().lower()
    like = f"%{text.replace('%', '').replace('_', '')}%"
    firms = (
        await session.execute(
            select(Organization)
            .where(or_(func.lower(Organization.name).like(like), Organization.slug.like(like)))
            .order_by(Organization.name)
            .limit(PER_KIND)
        )
    ).scalars()
    users = (
        await session.execute(
            select(User, Organization.name)
            .join(Organization, Organization.id == User.org_id)
            .where(or_(func.lower(User.full_name).like(like), func.lower(User.email).like(like)))
            .order_by(User.full_name)
            .limit(PER_KIND)
        )
    ).all()
    number = text.lstrip("#")
    cond: list[Any] = [func.lower(SupportTicket.subject).like(like)]
    if number.isdigit():
        cond.append(SupportTicket.id == int(number))
    tickets = (
        await session.execute(
            select(SupportTicket, Organization.name)
            .join(Organization, Organization.id == SupportTicket.org_id)
            .where(or_(*cond))
            .order_by(SupportTicket.updated_at.desc())
            .limit(PER_KIND)
        )
    ).all()
    return SearchOut(
        firms=[
            Hit(
                kind="firm",
                id=o.id,
                title=o.name,
                subtitle=f"{o.plan} plan" + ("" if o.is_active else ", deactivated"),
            )
            for o in firms
        ],
        users=[
            Hit(kind="user", id=u.id, title=u.full_name, subtitle=f"{u.email} · {firm}")
            for u, firm in users
        ],
        tickets=[
            Hit(
                kind="ticket",
                id=t.id,
                title=t.subject,
                subtitle=f"#{t.id} · {firm} · {t.status.replace('_', ' ')}",
            )
            for t, firm in tickets
        ],
    )


class NoteOut(BaseModel):
    id: int
    body: str
    pinned: bool
    author_name: str
    created_at: str | None


class NoteIn(BaseModel):
    body: str = Field(min_length=1, max_length=4000)
    pinned: bool = False

    @field_validator("body")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Write something.")
        return v


class NoteChange(BaseModel):
    pinned: bool


async def _firm(session: AsyncSession, org_id: int) -> Organization:
    org = await session.get(Organization, org_id)
    if org is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such firm.")
    return org


async def _notes(session: AsyncSession, org_id: int, note_id: int | None = None) -> list[NoteOut]:
    stmt = (
        select(FirmNote, User.full_name)
        .outerjoin(User, User.id == FirmNote.author_id)
        .where(FirmNote.org_id == org_id)
        .order_by(FirmNote.pinned.desc(), FirmNote.id.desc())
    )
    if note_id is not None:
        stmt = stmt.where(FirmNote.id == note_id)
    out = []
    for n, author in (await session.execute(stmt)).all():
        at = n.created_at
        out.append(
            NoteOut(
                id=n.id,
                body=n.body,
                pinned=n.pinned,
                author_name=author or "Former admin",
                created_at=(at if at.tzinfo else at.replace(tzinfo=UTC)).isoformat()
                if at
                else None,
            )
        )
    return out


@router.get("/firms/{org_id}/notes", response_model=list[NoteOut])
async def list_notes(org_id: int, principal: PlatformAdmin, session: Session) -> list[NoteOut]:
    await _firm(session, org_id)
    return await _notes(session, org_id)


@router.post("/firms/{org_id}/notes", response_model=NoteOut, status_code=201)
async def add_note(
    org_id: int, body: NoteIn, principal: PlatformAdmin, session: Session
) -> NoteOut:
    await _firm(session, org_id)
    n = FirmNote(org_id=org_id, author_id=principal.user.id, body=body.body, pinned=body.pinned)
    session.add(n)
    await session.commit()
    return (await _notes(session, org_id, n.id))[0]


async def _note(session: AsyncSession, org_id: int, note_id: int) -> FirmNote:
    n = await session.get(FirmNote, note_id)
    if n is None or n.org_id != org_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such note.")
    return n


@router.patch("/firms/{org_id}/notes/{note_id}", response_model=NoteOut)
async def change_note(
    org_id: int, note_id: int, body: NoteChange, principal: PlatformAdmin, session: Session
) -> NoteOut:
    n = await _note(session, org_id, note_id)
    n.pinned = body.pinned
    await session.commit()
    return (await _notes(session, org_id, note_id))[0]


@router.delete("/firms/{org_id}/notes/{note_id}", status_code=204)
async def delete_note(
    org_id: int, note_id: int, principal: PlatformAdmin, session: Session
) -> None:
    n = await _note(session, org_id, note_id)
    await session.delete(n)
    await session.commit()
