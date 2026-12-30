"""Operator commands for the firm workspace (when public sign-up is off).

python -m gst_copilot.workspace create-firm "Sharma & Co" owner@sharma.in "Priya Sharma"
python -m gst_copilot.workspace set-seats sharma-co 100      # 0 = unlimited
python -m gst_copilot.workspace deactivate-firm sharma-co
python -m gst_copilot.workspace list-firms
python -m gst_copilot.workspace purge                        # retention (M11)
"""

import argparse
import asyncio
import sys

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from gst_copilot.config import get_settings
from gst_copilot.db.models import Organization, User
from gst_copilot.db.session import get_sessionmaker
from gst_copilot.workspace.security import hash_password, temporary_password


async def create_firm(name: str, email: str, full_name: str, seats: int | None) -> None:
    from gst_copilot.api.auth import normalize_email, unique_slug

    email = normalize_email(email)
    async with get_sessionmaker()() as session:
        if (await session.execute(select(User.id).where(User.email == email))).first():
            sys.exit(f"{email} already has an account.")
        org = Organization(
            name=name,
            slug=await unique_slug(session, name),
            seat_limit=seats if seats is not None else get_settings().default_seat_limit,
            is_active=True,
        )
        session.add(org)
        await session.flush()
        temp = temporary_password()
        session.add(
            User(
                org_id=org.id,
                email=email,
                full_name=full_name,
                role="owner",
                password_hash=hash_password(temp),
                is_active=True,
                token_version=0,
                must_change_password=True,
                failed_logins=0,
            )
        )
        await session.commit()
        print(f"Created firm {org.name} (slug {org.slug}, {org.seat_limit or 'unlimited'} seats)")
        print(f"Owner {email}, one-time password: {temp}")


async def _org(session: AsyncSession, slug: str) -> Organization:
    org = (
        await session.execute(select(Organization).where(Organization.slug == slug))
    ).scalar_one_or_none()
    if org is None:
        sys.exit(f"No firm with slug {slug}.")
    return org


async def set_seats(slug: str, seats: int) -> None:
    async with get_sessionmaker()() as session:
        org = await _org(session, slug)
        org.seat_limit = seats
        await session.commit()
        print(f"{org.name}: {seats or 'unlimited'} seats")


async def set_active(slug: str, active: bool) -> None:
    async with get_sessionmaker()() as session:
        org = await _org(session, slug)
        org.is_active = active
        await session.commit()
        print(f"{org.name}: {'active' if active else 'deactivated'}")


async def list_firms() -> None:
    async with get_sessionmaker()() as session:
        rows = await session.execute(
            select(Organization, func.count(User.id))
            .outerjoin(User, (User.org_id == Organization.id) & User.is_active)
            .group_by(Organization.id)
            .order_by(Organization.name)
        )
        for org, used in rows.tuples():
            limit = org.seat_limit or "unlimited"
            state = "" if org.is_active else "  (deactivated)"
            print(f"{org.slug:30} {org.name:40} seats {used}/{limit}{state}")


async def send_reminders() -> None:
    from gst_copilot.workspace.reminders import send_due_reminders

    async with get_sessionmaker()() as session:
        print(f"{await send_due_reminders(session)} reminder emails sent")


async def send_document_reminders() -> None:
    from gst_copilot.workspace.docreminders import send_document_reminders as run
    from gst_copilot.workspace.docschedule import run_schedules

    async with get_sessionmaker()() as session:
        print(f"monthly requests: {await run_schedules(session)}")
        print(f"{await run(session)} document reminders sent")


async def purge() -> None:
    from gst_copilot.workspace.retention import purge_expired

    async with get_sessionmaker()() as session:
        counts = await purge_expired(session)
    print(f"Deleted {counts['activities']} activity rows and {counts['ask_logs']} Ask Law logs")


def main() -> None:
    p = argparse.ArgumentParser(prog="python -m gst_copilot.workspace")
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create-firm")
    c.add_argument("name")
    c.add_argument("owner_email")
    c.add_argument("owner_name")
    c.add_argument("--seats", type=int, default=None)
    s = sub.add_parser("set-seats")
    s.add_argument("slug")
    s.add_argument("seats", type=int)
    for name in ("deactivate-firm", "activate-firm"):
        sub.add_parser(name).add_argument("slug")
    sub.add_parser("list-firms")
    sub.add_parser("send-reminders")
    sub.add_parser("send-document-reminders")
    sub.add_parser("purge")
    a = p.parse_args()
    if a.cmd == "create-firm":
        asyncio.run(create_firm(a.name, a.owner_email, a.owner_name, a.seats))
    elif a.cmd == "set-seats":
        asyncio.run(set_seats(a.slug, a.seats))
    elif a.cmd in ("deactivate-firm", "activate-firm"):
        asyncio.run(set_active(a.slug, a.cmd == "activate-firm"))
    elif a.cmd == "purge":
        asyncio.run(purge())
    elif a.cmd == "send-reminders":
        asyncio.run(send_reminders())
    elif a.cmd == "send-document-reminders":
        asyncio.run(send_document_reminders())
    else:
        asyncio.run(list_firms())


if __name__ == "__main__":
    main()
