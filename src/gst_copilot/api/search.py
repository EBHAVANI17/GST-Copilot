"""Quick search for the workspace (Ctrl+K, ADR 0057): clients, tasks and notices the
caller may see, by name, GSTIN, title or notice reference. Never more than the lists
would show them: the same access rules (ADR 0032) apply."""

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from gst_copilot.db.models import Client, ComplianceTask, Notice
from gst_copilot.db.session import get_session
from gst_copilot.workspace.access import visible_clients, visible_tasks
from gst_copilot.workspace.deps import CurrentUser

router = APIRouter(prefix="/search", tags=["search"])
Session = Annotated[AsyncSession, Depends(get_session)]
EACH = 6


class Hit(BaseModel):
    kind: Literal["client", "task", "notice"]
    id: int
    title: str
    sub: str


def _like(q: str) -> str:
    escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped.lower()}%"


@router.get("", response_model=list[Hit])
async def search(
    principal: CurrentUser,
    session: Session,
    q: Annotated[str, Query(min_length=2, max_length=80)],
) -> list[Hit]:
    org = principal.org.id
    pat = _like(q.strip())

    def has(col: Any) -> Any:
        return func.lower(col).like(pat, escape="\\")

    hits: list[Hit] = []
    stmt = select(Client).where(
        Client.org_id == org,
        or_(has(Client.name), has(Client.gstin), has(func.coalesce(Client.trade_name, ""))),
    )
    vis = visible_clients(principal)
    if vis is not None:
        stmt = stmt.where(vis)
    for c in (await session.execute(stmt.order_by(Client.name).limit(EACH))).scalars():
        hits.append(
            Hit(
                kind="client",
                id=c.id,
                title=c.name,
                sub=c.gstin + ("" if c.is_active else " - inactive"),
            )
        )

    tstmt = (
        select(ComplianceTask, Client.name)
        .join(Client, Client.id == ComplianceTask.client_id)
        .where(ComplianceTask.org_id == org, has(ComplianceTask.title))
    )
    tvis = visible_tasks(principal)
    if tvis is not None:
        tstmt = tstmt.where(tvis)
    tstmt = tstmt.order_by(ComplianceTask.status == "done", ComplianceTask.due_date).limit(EACH)
    for t, client_name in (await session.execute(tstmt)).all():
        due = f", due {t.due_date:%d %b}" if t.due_date else ""
        hits.append(
            Hit(kind="task", id=t.id, title=t.title, sub=f"{client_name}{due} - {t.status}")
        )

    nstmt = (
        select(Notice, Client.name)
        .join(Client, Client.id == Notice.client_id)
        .where(
            Notice.org_id == org,
            or_(
                has(func.coalesce(Notice.reference_no, "")),
                has(func.coalesce(Notice.form, "")),
                has(func.coalesce(Notice.din, "")),
                has(Client.name),
            ),
        )
    )
    if vis is not None:
        nstmt = nstmt.where(vis)
    for n, client_name in (
        await session.execute(nstmt.order_by(Notice.id.desc()).limit(EACH))
    ).all():
        title = " ".join(x for x in (n.form, n.reference_no) if x) or f"Notice #{n.id}"
        hits.append(Hit(kind="notice", id=n.id, title=title, sub=f"{client_name} - {n.status}"))
    return hits
