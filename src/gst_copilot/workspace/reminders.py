"""Daily due-date email: each employee's overdue tasks and those due soon (M7.1).

Run by the worker every morning (worker.py) or by hand:
    python -m gst_copilot.workspace send-reminders
"""

import logging
from collections import defaultdict
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from gst_copilot.config import get_settings
from gst_copilot.db.models import Client, ComplianceTask, Organization, User
from gst_copilot.workspace.duedates import DISCLAIMER
from gst_copilot.workspace.mailer import email_enabled, link, send_email

log = logging.getLogger("gst_copilot.reminders")


def _line(task: ComplianceTask, client: str, today: date) -> str:
    assert task.due_date is not None
    days = (task.due_date - today).days
    when = (
        f"OVERDUE by {-days} day{'s' if days != -1 else ''}"
        if days < 0
        else "due TODAY"
        if days == 0
        else f"due in {days} day{'s' if days != 1 else ''}"
    )
    return f"- {task.title} | {client} | {task.due_date:%d-%m-%Y} ({when})"


async def send_due_reminders(session: AsyncSession, today: date | None = None) -> int:
    """Email every active employee who wants reminders and has work due. Returns emails sent."""
    if not email_enabled():
        return 0
    today = today or date.today()
    horizon = today + timedelta(days=get_settings().reminder_days_ahead)
    rows = await session.execute(
        select(ComplianceTask, Client.name, User, Organization.name)
        .join(Client, Client.id == ComplianceTask.client_id)
        .join(User, User.id == ComplianceTask.assignee_id)
        .join(Organization, Organization.id == ComplianceTask.org_id)
        .where(
            ComplianceTask.status != "done",
            ComplianceTask.due_date.is_not(None),
            ComplianceTask.due_date <= horizon,
            User.is_active,
            User.email_reminders,
            Organization.is_active,
            Client.is_active,
        )
        .order_by(ComplianceTask.due_date)
    )
    per_user: dict[int, tuple[User, str]] = {}
    lines: dict[int, list[str]] = defaultdict(list)
    overdue: dict[int, int] = defaultdict(int)
    for task, client, user, firm in rows:
        per_user[user.id] = (user, firm)
        lines[user.id].append(_line(task, client, today))
        if task.due_date is not None and task.due_date < today:
            overdue[user.id] += 1
    sent = 0
    for uid, (user, firm) in per_user.items():
        n, late = len(lines[uid]), overdue[uid]
        subject = f"{n} GST task{'s' if n != 1 else ''} need attention" + (
            f" ({late} overdue)" if late else ""
        )
        body = (
            f"Hello {user.full_name},\n\nYour open tasks at {firm} that are overdue or due "
            f"in the next {get_settings().reminder_days_ahead} days:\n\n"
            + "\n".join(lines[uid])
            + f"\n\nOpen your task list: {link('/ui/')}\n\n{DISCLAIMER}\n"
            "You can turn these emails off from your account menu.\n"
        )
        if await send_email(user.email, subject, body, kind="reminder", org_id=user.org_id):
            sent += 1
    log.info("due reminders sent", extra={"fields": {"emails": sent}})
    return sent
