"""Task calendar: date-range filter and the .ics download (ADR 0065)."""

from datetime import UTC, date, datetime

from httpx import AsyncClient
from test_workspace import GSTIN_A, add_member, app, auth, client, signup  # noqa: F401

from gst_copilot.db.models import ComplianceTask
from gst_copilot.workspace.ics import escape, fold, tasks_ics


def unfold(text: str) -> list[str]:
    return text.replace("\r\n ", "").split("\r\n")


def test_escape_and_fold() -> None:
    assert escape("a, b; c\\d\nnext") == "a\\, b\\; c\\\\d\\nnext"
    long = "SUMMARY:" + "₹ GST " * 40  # multi-byte characters
    folded = fold(long)
    assert all(len(part.encode()) <= 75 for part in folded.split("\r\n"))
    assert folded.replace("\r\n ", "") == long


def test_ics_events() -> None:
    def task(i: int, **kw: object) -> ComplianceTask:
        base: dict[str, object] = dict(
            id=i,
            org_id=7,
            client_id=1,
            title="GSTR-3B Dec 2026",
            kind="gstr3b",
            period="2026-12",
            due_date=date(2027, 1, 20),
            status="todo",
            priority="normal",
        )
        base.update(kw)
        return ComplianceTask(**base)

    body = tasks_ics(
        [
            (task(1, priority="high"), "Acme, Pvt; Ltd"),
            (task(2, status="done", due_date=date(2027, 1, 31)), "Q Ltd"),
            (task(3, due_date=None), "No date"),
        ],
        org_name="Sharma & Co",
        now=datetime(2026, 12, 30, 10, 0, tzinfo=UTC),
    )
    assert body.startswith("BEGIN:VCALENDAR\r\n") and body.endswith("END:VCALENDAR\r\n")
    lines = unfold(body)
    assert lines.count("BEGIN:VEVENT") == 2  # the undated task is left out
    assert "UID:task-1-org-7@gst-copilot" in lines
    assert "DTSTART;VALUE=DATE:20270120" in lines and "DTEND;VALUE=DATE:20270121" in lines
    assert "SUMMARY:GSTR-3B Dec 2026 (Acme\\, Pvt\\; Ltd)" in lines
    assert "SUMMARY:Done: GSTR-3B Dec 2026 (Q Ltd)" in lines
    assert "PRIORITY:1" in lines
    # Only the open task gets a reminder.
    assert lines.count("BEGIN:VALARM") == 1 and "TRIGGER:-PT15H" in lines
    assert "DTSTAMP:20261230T100000Z" in lines


async def test_calendar_range_and_download(client: AsyncClient) -> None:  # noqa: F811
    owner = await signup(client)
    _, staff = await add_member(client, owner, "ravi@sharma.in")
    acme = (
        await client.post("/clients", headers=auth(owner), json={"name": "Acme", "gstin": GSTIN_A})
    ).json()
    for title, due in [("Jan task", "2027-01-20"), ("Feb task", "2027-02-11"), ("No date", None)]:
        r = await client.post(
            "/tasks",
            headers=auth(owner),
            json={"client_id": acme["id"], "title": title, "kind": "other", "due_date": due},
        )
        assert r.status_code in (200, 201), r.text

    jan = (
        await client.get("/tasks?due_from=2027-01-01&due_to=2027-01-31", headers=auth(owner))
    ).json()
    assert [t["title"] for t in jan] == ["Jan task"]

    r = await client.get("/tasks/calendar.ics", headers=auth(owner))
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/calendar")
    assert "attachment" in r.headers["content-disposition"]
    lines = unfold(r.text)
    assert lines.count("BEGIN:VEVENT") == 2
    assert any(line.startswith("SUMMARY:Jan task (Acme)") for line in lines)

    # The list filters apply to the file too.
    r = await client.get("/tasks/calendar.ics?due_from=2027-02-01", headers=auth(owner))
    assert unfold(r.text).count("BEGIN:VEVENT") == 1
    # Staff get exactly the dated tasks their list shows them.
    staff_list = (await client.get("/tasks", headers=auth(staff))).json()
    r = await client.get("/tasks/calendar.ics", headers=auth(staff))
    dated = [t for t in staff_list if t["due_date"]]
    assert r.status_code == 200 and unfold(r.text).count("BEGIN:VEVENT") == len(dated)
    # Signed out: refused.
    client.cookies.clear()
    assert (await client.get("/tasks/calendar.ics")).status_code == 401
