"""Which clients an employee may see (M8, ADR 0032).

A firm chooses `staff_client_scope`:
- "all" (default): everyone in the firm sees every client, as in M7.
- "assigned": staff see only clients they lead (Client.assigned_to) or are members of
  (client_members). Managers, admins and owners always see every client.

A client someone may not see answers 404, like another firm's, so ids cannot be probed.
"""

from sqlalchemy import ColumnElement, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from gst_copilot.db.models import Client, ClientMember, ComplianceTask
from gst_copilot.workspace.deps import Principal


def restricted(principal: Principal) -> bool:
    return principal.org.staff_client_scope == "assigned" and not principal.at_least("manager")


def visible_clients(principal: Principal) -> ColumnElement[bool] | None:
    """A WHERE condition on Client for the caller, or None when they see all clients."""
    if not restricted(principal):
        return None
    uid = principal.user.id
    return or_(
        Client.assigned_to == uid,
        Client.id.in_(select(ClientMember.client_id).where(ClientMember.user_id == uid)),
    )


def visible_tasks(principal: Principal) -> ColumnElement[bool] | None:
    """A WHERE condition on ComplianceTask: tasks of visible clients, plus any task
    assigned to the caller. None when they see everything."""
    clients = visible_clients(principal)
    if clients is None:
        return None
    own_clients = select(Client.id).where(Client.org_id == principal.org.id, clients)
    return or_(
        ComplianceTask.assignee_id == principal.user.id,
        ComplianceTask.client_id.in_(own_clients),
    )


async def can_see(session: AsyncSession, principal: Principal, client: Client) -> bool:
    if not restricted(principal) or client.assigned_to == principal.user.id:
        return True
    q = select(ClientMember.id).where(
        ClientMember.client_id == client.id, ClientMember.user_id == principal.user.id
    )
    return (await session.execute(q)).first() is not None
