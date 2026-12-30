"""Tasks as an iCalendar file (RFC 5545) for Google, Outlook or Apple Calendar (ADR 0065).

Each task with a due date becomes one all-day event on that date. Open tasks carry a
reminder at 09:00 the day before. Event ids are stable (task id + firm id), so importing
the file again updates the events instead of duplicating them.
"""

from collections.abc import Iterable
from datetime import UTC, date, datetime, timedelta

from gst_copilot.db.models import ComplianceTask

STATUS_LABEL = {
    "todo": "To do",
    "in_progress": "In progress",
    "review": "In review",
    "done": "Done",
}
KIND_LABEL = {
    "gstr1": "GSTR-1",
    "gstr3b": "GSTR-3B",
    "gstr9": "GSTR-9",
    "itc_recon": "ITC reconciliation",
    "invoice_review": "Invoice review",
    "notice": "Notice",
    "other": "Other",
}


def escape(text: str) -> str:
    """RFC 5545 TEXT escaping: backslash, semicolon, comma and line breaks."""
    return (
        text.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
        .replace("\r", "\\n")
    )


def fold(line: str) -> str:
    """Fold a content line at 75 octets, never inside a UTF-8 character."""
    out: list[str] = []
    cur = ""
    size = 0
    limit = 75
    for ch in line:
        n = len(ch.encode("utf-8"))
        if size + n > limit:
            out.append(cur)
            cur, size, limit = ch, n, 74  # continuation lines start with a space
        else:
            cur += ch
            size += n
    out.append(cur)
    return "\r\n ".join(out)


def _d(value: date) -> str:
    return value.strftime("%Y%m%d")


def tasks_ics(
    tasks: Iterable[tuple[ComplianceTask, str | None]],
    *,
    org_name: str,
    now: datetime | None = None,
    refresh_hours: int | None = None,
) -> str:
    stamp = (now or datetime.now(UTC)).strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//GST Copilot//Compliance tasks//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:{escape(f'{org_name}: compliance tasks')}",
    ]
    if refresh_hours:  # a subscribed link (ADR 0066): how often to fetch it again
        lines += [
            f"REFRESH-INTERVAL;VALUE=DURATION:PT{refresh_hours}H",
            f"X-PUBLISHED-TTL:PT{refresh_hours}H",
        ]
    for t, client_name in tasks:
        if t.due_date is None:
            continue
        done = t.status == "done"
        title = f"{t.title} ({client_name})" if client_name else t.title
        details = [
            f"Client: {client_name or '-'}",
            f"Type: {KIND_LABEL.get(t.kind, t.kind)}",
            f"Period: {t.period or '-'}",
            f"Status: {STATUS_LABEL.get(t.status, t.status)}",
        ]
        if t.priority == "high":
            details.append("Priority: high")
        lines += [
            "BEGIN:VEVENT",
            f"UID:task-{t.id}-org-{t.org_id}@gst-copilot",
            f"DTSTAMP:{stamp}",
            f"DTSTART;VALUE=DATE:{_d(t.due_date)}",
            f"DTEND;VALUE=DATE:{_d(t.due_date + timedelta(days=1))}",
            f"SUMMARY:{escape(('Done: ' if done else '') + title)}",
            f"DESCRIPTION:{escape(chr(10).join(details))}",
            "TRANSP:TRANSPARENT",  # a due date does not make anyone busy
        ]
        if t.priority == "high":
            lines.append("PRIORITY:1")
        if not done:
            lines += [
                "BEGIN:VALARM",
                "ACTION:DISPLAY",
                f"DESCRIPTION:{escape('Due tomorrow: ' + title)}",
                "TRIGGER:-PT15H",  # 09:00 the day before an all-day event
                "END:VALARM",
            ]
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return "\r\n".join(fold(line) for line in lines) + "\r\n"
