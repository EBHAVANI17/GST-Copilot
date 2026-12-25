"""The dashboard's combined counts (ADR 0045) agree with a plain recount of the lists."""

from datetime import date, timedelta

from httpx import AsyncClient
from test_workspace import GSTIN_B, add_member, app, auth, client, signup  # noqa: F401


async def test_dashboard_counts_match_the_lists(client: AsyncClient) -> None:  # noqa: F811
    owner = await signup(client)
    ravi_id, ravi = await add_member(client, owner, "ravi@sharma.in", "staff")
    c = (await client.post("/clients", headers=auth(owner), json={
        "name": "Acme", "gstin": GSTIN_B, "assigned_to": ravi_id})).json()  # fmt: skip
    today = date.today()
    plan = [  # (days from today, assignee, finish it)
        (-10, ravi_id, False), (-1, ravi_id, False), (0, None, False), (3, ravi_id, False),
        (7, None, False), (8, ravi_id, False), (-5, ravi_id, True), (2, None, True),
    ]  # fmt: skip
    for i, (days, who, done) in enumerate(plan):
        t = (await client.post("/tasks", headers=auth(owner), json={
            "client_id": c["id"], "title": f"Task {i}", "assignee_id": who,
            "due_date": str(today + timedelta(days=days))})).json()  # fmt: skip
        if done:
            r = await client.patch(
                f"/tasks/{t['id']}", headers=auth(owner), json={"status": "done"}
            )
            assert r.status_code == 200, r.text
    for days in (-3, 5):
        r = await client.post("/notices", headers=auth(owner), json={
            "client_id": c["id"], "reply_due": str(today + timedelta(days=days))})  # fmt: skip
        assert r.status_code == 201, r.text

    tasks = (await client.get("/tasks", headers=auth(owner), params={"limit": 500})).json()
    notices = (await client.get("/notices", headers=auth(owner))).json()
    open_t = [t for t in tasks if t["status"] != "done"]
    due = lambda t: date.fromisoformat(t["due_date"]) if t["due_date"] else None  # noqa: E731

    d = (await client.get("/dashboard", headers=auth(owner))).json()
    assert d["clients"] == 1 and d["seats_used"] == 2
    assert sum(d["tasks_by_status"].values()) == len(tasks)
    assert d["tasks_by_status"]["done"] == sum(t["status"] == "done" for t in tasks) == 2
    assert d["overdue"] == sum(1 for t in open_t if due(t) and due(t) < today)
    assert d["due_next_7_days"] == sum(
        1 for t in open_t if due(t) and today <= due(t) <= today + timedelta(days=7)
    )
    assert d["overdue"] >= 3 and d["due_next_7_days"] >= 3  # the plan's own tasks
    assert d["open_notices"] == len(notices) == 2 and d["notices_overdue"] == 1
    w = {x["user_id"]: x for x in d["team"]}[ravi_id]
    mine = [t for t in tasks if t["assignee_id"] == ravi_id]
    assert w["open_tasks"] == sum(t["status"] != "done" for t in mine)
    assert w["overdue_tasks"] == sum(
        1 for t in mine if t["status"] != "done" and due(t) and due(t) < today
    )
    assert w["done_last_30_days"] == 1 and w["clients"] == 1

    s = (await client.get("/dashboard", headers=auth(ravi))).json()
    assert s["team"] == [] and {t["id"] for t in s["my_open_tasks"]} == {
        t["id"] for t in mine if t["status"] != "done"
    }
