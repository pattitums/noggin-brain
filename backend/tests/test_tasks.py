"""Noggin's own task list (tasks plugin): store, filters, repeats, deadlines, reminders, routes,
tools and undo. Todoist as the store is covered with a stand-in for the Todoist client."""

import asyncio
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.core import db
from app.core.config import local_today
from app.main import app
from app.core import plain_dates as dates
from app.plugins.tasks import service, store, tools

TODAY = local_today()
BASE = dict(store="local", project="", lists="Follow up, To buy", in_brief=True, inbox_in_today=True, reminders=True, remind_before=0)


@pytest.fixture
def local(monkeypatch):
    s = SimpleNamespace(**BASE)
    for mod in (store, service):
        monkeypatch.setattr(mod, "settings", lambda: s)
    store._db().execute("DELETE FROM tasks_items")
    store._db().execute("DELETE FROM tasks_done")
    store._db().execute("DELETE FROM tasks_filters")
    db.delete_documents("tasks")
    return store.LocalStore()


def run(x):
    return asyncio.run(x)


def tool(name):
    return next(t for t in tools.TOOLS if t.name == name)


# ---------------------------------------------------------------- dates in plain words

FRI = date(2026, 12, 11)  # a Friday


@pytest.mark.parametrize("text, day, time, every", [
    ("tomorrow 9am", "2026-12-12", "09:00", None),
    ("fri", "2026-12-11", None, None),
    ("next fri", "2026-12-18", None, None),
    ("dec 20", "2026-12-20", None, None),
    ("20 jan", "2027-01-20", None, None),
    ("in 3 days", "2026-12-14", None, None),
    ("at 17:30", "2026-12-11", "17:30", None),
    ("every monday", "2026-12-14", None, "every 1 weeks on mon"),
    ("every other friday", "2026-12-11", None, "every 2 weeks on fri"),
    ("every month on 15", "2026-12-15", None, "every 1 months on 15"),
    ("every weekday 8am", "2026-12-11", "08:00", "every weekday"),
    ("every mon, wed and fri", "2026-12-11", None, "every 1 weeks on mon,wed,fri"),
])
def test_due_dates_in_words(text, day, time, every):
    d = dates.parse(text, FRI)
    assert (d.date.isoformat(), d.time, d.every) == (day, time, every)


def test_unreadable_date_gives_a_hint():
    with pytest.raises(ValueError, match="Try 'tomorrow 9am'"):
        dates.parse("whenever I feel like it", FRI)


def test_next_dates_of_repeats():
    assert dates.next_date("every 1 weeks on mon,fri", FRI) == date(2026, 12, 14)
    assert dates.next_date("every 2 weeks on mon,fri", FRI) == date(2026, 12, 21)
    assert dates.next_date("every 1 months on 31", date(2027, 1, 31)) == date(2027, 2, 28)
    assert dates.next_date("every weekday", FRI) == date(2026, 12, 14)


def test_quick_add_reads_project_labels_and_priority():
    assert dates.quick_add("Buy stamps #Home @errand p1") == \
        {"content": "Buy stamps", "project": "Home", "labels": ["errand"], "priority": 1}
    assert dates.quick_add("Pay invoice #123")["project"] is None   # numbers aren't projects


# ---------------------------------------------------------------- Noggin's list

def test_add_list_and_filter_by_priority_project_and_words(local):
    run(local.add("Water the plants", "today", priority=2, project="Home", labels=["chores"]))
    run(local.add("Send the invoice", (TODAY - timedelta(days=2)).isoformat(), priority=1, project="Work"))
    run(local.add("Read a book"))
    today = run(local.today())
    assert [t["content"] for t in today] == ["Send the invoice", "Water the plants"]  # overdue first
    assert today[0]["overdue"] and not today[1]["overdue"]
    assert [t["content"] for t in run(local.tasks("p1"))] == ["Send the invoice"]
    assert [t["content"] for t in run(local.tasks("p1 | p2"))] == ["Send the invoice", "Water the plants"]
    assert [t["content"] for t in run(local.tasks("#home & @chores"))] == ["Water the plants"]
    assert [t["content"] for t in run(local.tasks("search: invoice & !#Home"))] == ["Send the invoice"]
    assert [t["content"] for t in run(local.inbox())] == ["Read a book"]
    assert run(local.projects()) == ["Inbox", "Follow up", "Home", "To buy", "Work"]


def test_a_bad_filter_says_how_to_write_one(local):
    from app.core.errors import ConnectorError
    with pytest.raises(ConnectorError, match="#Project, @label, p1"):
        run(local.tasks("whatever this is"))


def test_project_names_keep_their_first_spelling(local):
    run(local.add("A", project="Home"))
    assert run(local.add("B", project="home"))["project"] == "Home"


def test_deadlines_and_upcoming(local):
    soon = (TODAY + timedelta(days=3)).isoformat()
    t = run(local.add("File taxes", "tomorrow", deadline=soon, priority=1))
    assert t["deadline"] == soon
    run(local.add("Later", (TODAY + timedelta(days=30)).isoformat()))
    assert [x["content"] for x in run(local.upcoming(7))] == ["File taxes"]
    assert [x["content"] for x in run(local.tasks("deadline 7 days"))] == ["File taxes"]
    assert run(local.update(t["id"], deadline="none"))["deadline"] is None


def test_completing_a_repeating_task_moves_it_on(local):
    t = run(local.add("Stretch", "every day"))
    after = run(local.close(t["id"]))
    assert after["due"] == (TODAY + timedelta(days=1)).isoformat() and not after["completed"]
    overdue = run(local.add("Weekly review", "every 1 weeks", due_parsed=dates.Due(TODAY - timedelta(days=9), None,
                                                                                    "every 1 weeks")))
    assert run(local.close(overdue["id"]))["due"] > TODAY.isoformat()   # skips to after today
    once = run(local.add("Buy stamps"))
    assert run(local.close(once["id"]))["completed"]
    assert [x["content"] for x in run(local.done())][:1] == ["Buy stamps"]


def test_open_tasks_are_in_the_find_copy(local):
    t = run(local.add("Call the plumber", "tomorrow", priority=1))
    assert "tasks" in {r["source"] for r in db.query("SELECT source FROM documents WHERE ref = ?", (t["id"],))}
    from app.plugins.tasks import links
    assert run(links.live_item(t["id"]))["title"] == "Call the plumber"
    run(local.close(t["id"]))
    assert run(links.live_item(t["id"])) is None
    assert not db.query("SELECT 1 FROM documents WHERE source = 'tasks' AND ref = ?", (t["id"],))


def test_reminders_notify_once_when_the_time_comes(local, monkeypatch):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from app.core.config import get_settings
    now = datetime.now(ZoneInfo(get_settings().timezone))
    past = (now - timedelta(minutes=5)).strftime("%H:%M")
    run(local.add("Take the bins out", due_parsed=dates.Due(now.date(), past)))
    run(local.add("Later today", due_parsed=dates.Due(now.date() + timedelta(days=1), "09:00")))
    seen = []
    monkeypatch.setattr(db, "notify", lambda *a, **k: (seen.append(a[1]) or True) if k["key"] not in
                        [x for x in seen] else False)
    assert run(service.remind()) == "1 reminders sent"
    assert seen == ["Take the bins out"]


def test_reminders_are_off_for_todoist(local, monkeypatch):
    monkeypatch.setattr(store, "which", lambda: "todoist")
    assert run(service.remind()) == "off"


# ---------------------------------------------------------------- routes and tools

def test_routes_add_with_quick_add_change_and_close(local):
    with TestClient(app) as c:
        r = c.post("/api/tasks/tasks", json={"content": "Buy stamps #Errands p2", "due": "tomorrow 9am"})
        assert r.status_code == 200, r.text
        t = r.json()
        assert (t["content"], t["project"], t["priority"]) == ("Buy stamps", "Errands", 2)
        assert t["due"] == f"{(TODAY + timedelta(days=1)).isoformat()}T09:00:00"
        assert c.patch(f"/api/tasks/tasks/{t['id']}", json={"priority": 1}).json()["priority"] == 1
        assert c.get("/api/tasks/tasks", params={"filter": "p1"}).json()[0]["id"] == t["id"]
        assert c.post(f"/api/tasks/tasks/{t['id']}/close").status_code == 200
        assert c.get("/api/tasks/tasks").json() == []
        assert c.get("/api/tasks/store").json()["store"] == "local"
        assert c.post("/api/tasks/tasks", json={"content": "x", "due": "someday maybe"}).status_code == 400


def test_tools_log_and_undo(local, monkeypatch):
    from app.core import changes  # noqa: F401  (undo specs are the tools' own)
    logged = []
    monkeypatch.setattr(db, "log_activity", lambda *a, **k: logged.append(a[:2]))
    t = run(tool("tasks_add").handler({"content": "Stretch", "due": "every day", "priority": 3}))
    before = run(tools._task_before({"task_id": t["id"]}))
    run(tool("tasks_complete").handler({"task_id": t["id"]}))
    assert run(local.get(t["id"]))["due"] != t["due"]
    msg = run(tool("tasks_complete").undo({"input": {"task_id": t["id"]}, "before": before, "result": {}}))
    assert "old date" in msg and run(local.get(t["id"]))["due"] == t["due"]
    before = run(tools._task_before({"task_id": t["id"]}))
    run(tool("tasks_update").handler({"task_id": t["id"], "due": "fri", "priority": 1}))
    run(tool("tasks_update").undo({"input": {"task_id": t["id"], "due": "fri", "priority": 1}, "before": before,
                                   "result": {}}))
    back = run(local.get(t["id"]))
    assert back["due"] == t["due"] and back["recurring"] and back["priority"] == 3
    run(tool("tasks_delete").handler({"task_id": t["id"]}))
    run(tool("tasks_delete").undo({"input": {"task_id": t["id"]}, "before": before, "result": {}}))
    again = run(local.tasks("search: stretch"))
    assert len(again) == 1 and again[0]["recurring"]
    assert ("tasks", "add") in logged and ("tasks", "complete") in logged


def test_guidance_and_chip_send_todos_here():
    from app.plugins.tasks import plugin
    assert any("tasks_add" in g and "remind me to" in g for g in plugin.guidance)
    assert plugin.chips[0].tools == ["tasks_add"]


# ---------------------------------------------------------------- Todoist as the store, and the copy

class FakeTodoist:
    TASKS = [
        {"id": "t1", "content": "Water the plants", "description": "", "due": TODAY.isoformat(),
         "due_string": "every day", "recurring": True, "overdue": False, "priority": 2, "project": "Home",
         "labels": ["chores"], "deadline": None, "url": "https://app.todoist.com/app/task/t1"},
        {"id": "t2", "content": "File taxes", "description": "Form 1", "due": f"{TODAY.isoformat()}T09:00:00",
         "due_string": "today 9am", "recurring": False, "overdue": False, "priority": 1, "project": "Inbox",
         "labels": [], "deadline": "2027-04-15", "url": "https://app.todoist.com/app/task/t2"},
        {"id": "t3", "content": "Odd repeat", "description": "", "due": TODAY.isoformat(),
         "due_string": "every last workday", "recurring": True, "overdue": False, "priority": 4,
         "project": "Work", "labels": [], "deadline": None, "url": "https://app.todoist.com/app/task/t3"},
    ]

    def __init__(self):
        self.calls = []

    async def tasks(self, q=None, most=100):
        self.calls.append(("tasks", q))
        return [dict(t) for t in self.TASKS]

    async def today(self):
        return [dict(t) for t in self.TASKS[:2]]

    async def add(self, *a, **k):
        self.calls.append(("add", a, k))
        return {**self.TASKS[1], "id": "t9", "content": a[0]}


@pytest.fixture
def todoist(monkeypatch, local):
    fake = FakeTodoist()
    import app.plugins.todoist as tp
    monkeypatch.setattr(tp, "client", fake)
    monkeypatch.setattr(store, "_todoist", lambda: fake)
    monkeypatch.setattr(service, "plugin_ready", lambda pid: pid == "todoist")
    return fake


def test_todoist_store_passes_filters_and_deadlines(todoist):
    s = store.TodoistStore()
    run(s.tasks("p1 & #Work"))
    assert ("tasks", "p1 & #Work") in todoist.calls
    run(s.upcoming(7))
    assert ("tasks", "overdue | 7 days") in todoist.calls
    t = run(s.add("Renew passport", deadline="dec 30", priority=1))
    assert t["store"] == "todoist"
    assert todoist.calls[-1][2]["deadline"].endswith("-12-30")


def test_copy_from_todoist_keeps_repeats_and_deadlines_and_skips_copies(todoist, local):
    out = run(service.import_from_todoist())
    assert out["copied"] == 3 and out["skipped"] == 0
    assert out["repeats_not_read"] == ["Odd repeat (every last workday)"]
    got = {t["content"]: t for t in run(local.tasks(None))}
    assert got["Water the plants"]["recurring"] and got["Water the plants"]["labels"] == ["chores"]
    assert got["File taxes"]["due"].endswith("T09:00:00") and got["File taxes"]["deadline"] == "2027-04-15"
    assert got["File taxes"]["project"] == "Inbox" and got["Odd repeat"]["project"] == "Work"
    assert not got["Odd repeat"]["recurring"]
    again = run(service.import_from_todoist())
    assert again["copied"] == 0 and again["skipped"] == 3


def test_auto_store_follows_the_todoist_token(monkeypatch, local):
    import sys
    ts = sys.modules["app.plugins.todoist.settings"]
    monkeypatch.setattr(store, "settings", lambda: SimpleNamespace(**{**BASE, "store": "auto"}))
    monkeypatch.setattr(ts, "settings", lambda: SimpleNamespace(token=""))
    assert store.which() == "local"
    monkeypatch.setattr(ts, "settings", lambda: SimpleNamespace(token="x"))
    assert store.which() == "todoist"


def test_a_space_that_lists_todoist_gets_tasks_too(monkeypatch):
    from app.core import plugin as core_plugin
    monkeypatch.setattr(core_plugin.spaces, "space_plugins", lambda space: {"todoist", "notes"})
    assert "tasks" in core_plugin.active_plugins("work")


def test_morning_brief_lists_todays_tasks(local, monkeypatch):
    brief = pytest.importorskip("app.plugins.brief.service")
    run(local.add("Send the invoice", (TODAY - timedelta(days=1)).isoformat(), priority=1))
    run(local.add("Water the plants", "today"))
    monkeypatch.setattr(brief, "plugin_ready", lambda pid: pid == "tasks")
    data = run(brief.gather(TODAY))
    assert [t["task"] for t in data["tasks"]] == ["Send the invoice", "Water the plants"]
    assert "- Send the invoice (overdue)" in brief.plain(data)


# ---------------------------------------------------------------- undo a tick, the done list, comments

def test_undo_a_tick_puts_a_repeating_task_back(local):
    t = run(local.add("Stretch", "every day 7am"))
    run(local.close(t["id"]))
    back = run(local.uncomplete(t["id"]))
    assert back["due"] == t["due"] and back["recurring"] and not back["completed"]
    once = run(local.add("Buy stamps"))
    run(local.close(once["id"]))
    assert not run(local.uncomplete(once["id"]))["completed"]
    assert run(local.done()) == []          # both ticks were undone


def test_done_list_marks_only_the_latest_tick_undoable(local):
    t = run(local.add("Stretch", "every day"))
    run(local.close(t["id"]))
    run(local.close(t["id"]))
    gone = run(local.add("Old"))
    run(local.close(gone["id"]))
    run(local.delete(gone["id"]))
    done = run(local.done())
    assert [(x["content"], x["can_undo"]) for x in done] == [("Old", False), ("Stretch", True), ("Stretch", False)]


def test_comments_on_a_task(local):
    t = run(local.add("Plan the trip"))
    c = run(local.add_comment(t["id"], "Ask about the dates"))
    assert [x["text"] for x in run(local.comments(t["id"]))] == ["Ask about the dates"]
    assert run(local.get(t["id"]))["comments"] == 1
    run(local.delete_comment(c["id"]))
    assert run(local.comments(t["id"])) == []
    from app.core.errors import ConnectorError
    with pytest.raises(ConnectorError):
        run(local.add_comment(t["id"], "  "))


def test_routes_for_undo_done_and_comments(local):
    t = run(local.add("Water the plants", "every 3 days"))
    with TestClient(app) as c:
        assert c.post(f"/api/tasks/tasks/{t['id']}/close").status_code == 200
        assert c.get("/api/tasks/done").json()[0]["can_undo"]
        r = c.post(f"/api/tasks/tasks/{t['id']}/reopen").json()
        assert r["task"]["due"] == t["due"]
        assert c.get(f"/api/tasks/tasks/{t['id']}").json()["content"] == "Water the plants"
        com = c.post(f"/api/tasks/tasks/{t['id']}/comments", json={"text": "Balcony ones too"}).json()
        assert c.get(f"/api/tasks/tasks/{t['id']}/comments").json()[0]["text"] == "Balcony ones too"
        assert c.delete(f"/api/tasks/comments/{com['id']}").status_code == 200


def test_comment_tool_can_be_undone(local):
    t = run(local.add("Plan the trip"))
    got = run(tool("tasks_add_comment").handler({"task_id": t["id"], "text": "Book by Friday"}))
    assert run(tool("tasks_add_comment").undo({"input": {}, "result": got})) == "Deleted the comment again."
    assert run(local.comments(t["id"])) == []


# ---------------------------------------------------------------- subtasks, saved filters, the calendar range

def test_subtasks_follow_their_parent(local):
    trip = run(local.add("Plan the trip", project="Home"))
    book = run(local.add("Book flights", parent_id=trip["id"], project="Work"))
    pack = run(local.add("Pack", parent_id=trip["id"]))
    assert book["project"] == "Home" and book["parent_id"] == trip["id"]
    assert run(local.get(trip["id"]))["subtasks"] == 2
    assert [t["content"] for t in run(local.subtasks(trip["id"]))] == ["Book flights", "Pack"]
    assert [t["content"] for t in run(local.tasks("subtask"))] == ["Book flights", "Pack"]
    from app.core.errors import ConnectorError
    with pytest.raises(ConnectorError, match="itself"):
        run(local.update(trip["id"], parent_id=pack["id"]))
    run(local.update(pack["id"], parent_id="none"))
    assert run(local.get(pack["id"]))["parent_id"] is None
    run(local.close(trip["id"]))                       # completes the open subtask too
    assert run(local.get(book["id"]))["completed"]
    run(local.add("Sub", parent_id=pack["id"]))
    run(local.delete(pack["id"]))                      # and a delete takes the subtasks with it
    assert run(local.tasks("search: sub")) == []


def test_saved_filters(local):
    f = store.save_filter("Work urgent", "#Work & p1")
    assert store.filters() == [f] and f["query"] == "#Work & p1"
    store.save_filter("work urgent", "#Work & p2")          # the same name replaces it
    assert [(x["name"], x["query"]) for x in store.filters()] == [("Work urgent", "#Work & p2")]
    store.save_filter("Work urgent", "#Work & p1")
    from app.core.errors import ConnectorError
    with pytest.raises(ConnectorError):
        store.save_filter("Bad", "nonsense words here")
    run(local.add("Ship it", priority=1, project="Work"))
    run(local.add("Later", priority=4, project="Work"))
    got = run(tool("tasks_list").handler({"saved": "work urgent"}))
    assert [t["content"] for t in got] == ["Ship it"]
    with pytest.raises(ConnectorError, match="Work urgent"):
        run(tool("tasks_list").handler({"saved": "nope"}))
    store.delete_filter(f["id"])
    assert store.filters() == []


def test_calendar_range_and_routes(local):
    run(local.add("In range", (TODAY + timedelta(days=2)).isoformat() + " 9am"))
    run(local.add("Too late", (TODAY + timedelta(days=20)).isoformat()))
    run(local.add("No date"))
    with TestClient(app) as c:
        got = c.get("/api/tasks/range", params={"start": TODAY.isoformat(), "days": 7}).json()
        assert [t["content"] for t in got] == ["In range"] and got[0]["due"].endswith("T09:00:00")
        assert c.get("/api/tasks/range", params={"start": "soon"}).status_code == 400
        f = c.post("/api/tasks/filters", json={"name": "Today p1", "query": "today & p1"}).json()
        assert c.get("/api/tasks/filters").json()[0]["name"] == "Today p1"
        assert c.delete(f"/api/tasks/filters/{f['id']}").status_code == 200
        parent = c.post("/api/tasks/tasks", json={"content": "Trip"}).json()
        kid = c.post("/api/tasks/tasks", json={"content": "Visa", "parent_id": parent["id"]}).json()
        assert c.get(f"/api/tasks/tasks/{parent['id']}/subtasks").json()[0]["id"] == kid["id"]


def test_copy_from_todoist_keeps_subtasks(todoist, local, monkeypatch):
    monkeypatch.setattr(FakeTodoist, "TASKS", FakeTodoist.TASKS + [
        {**FakeTodoist.TASKS[1], "id": "t4", "content": "Find the receipts", "deadline": None, "parent_id": "t2"}])
    run(service.import_from_todoist())
    got = {t["content"]: t for t in run(local.tasks(None))}
    assert got["Find the receipts"]["parent_id"] == got["File taxes"]["id"]


# ---------------------------------------------------------------- lists (Follow up, To buy)

def test_lists_hold_their_own_tasks(local):
    run(local.add("Milk", project="to buy"))
    run(local.add("Ask Ana about the contract", "today", project="Follow up"))
    run(local.add("Read a book"))
    with TestClient(app) as c:
        got = c.get("/api/tasks/lists").json()
    assert [(x["name"], [t["content"] for t in x["tasks"]]) for x in got] == \
        [("Follow up", ["Ask Ana about the contract"]), ("To buy", ["Milk"])]
    assert [t["content"] for t in run(local.today())] == ["Ask Ana about the contract"]
    assert [t["content"] for t in run(local.inbox())] == ["Read a book"]
    assert {"Follow up", "To buy"} <= set(run(local.projects()))


def test_list_names_come_from_the_setting(local, monkeypatch):
    s = SimpleNamespace(**{**BASE, "lists": " #To read, to READ, Inbox, , Gifts"})
    monkeypatch.setattr(store, "settings", lambda: s)
    assert store.list_names() == ["To read", "Gifts"]
    assert store.find_list("to-read") == "To read" and store.find_list("To buy") is None and store.find_list("") is None


def test_the_brain_adds_several_things_at_once_and_undoes_them(local):
    from app.core.errors import ConnectorError
    add = tool("tasks_add_to_list")
    out = run(add.handler({"list": "to-buy", "items": ["milk", "eggs", " "]}))
    assert out["list"] == "To buy" and [t["content"] for t in out["added"]] == ["milk", "eggs"]
    assert len(run(local.in_project("To buy"))) == 2
    run(local.delete(out["added"][0]["id"]))  # one already gone doesn't stop the undo
    run(add.undo({"input": {}, "result": out}))
    assert run(local.in_project("To buy")) == []
    with pytest.raises(ConnectorError, match="Lists: Follow up, To buy"):
        run(add.handler({"list": "Wishes", "items": ["a boat"]}))


def test_a_failure_halfway_keeps_and_reports_what_went_in(local, monkeypatch):
    real = store.LocalStore.add

    async def flaky(self, content, *a, **k):
        if content == "eggs":
            raise RuntimeError("no answer")
        return await real(self, content, *a, **k)
    monkeypatch.setattr(store.LocalStore, "add", flaky)
    out = run(tool("tasks_add_to_list").handler({"list": "To buy", "items": ["milk", "eggs", "tea"]}))
    assert [t["content"] for t in out["added"]] == ["milk"] and out["not_added"] == ["eggs", "tea"]


def test_todoist_makes_the_list_project_only_for_lists(todoist):
    made = []

    async def ensure(name):
        made.append(name)
    todoist.ensure_project = ensure
    s = store.TodoistStore()
    run(s.add("Milk", project="to buy"))
    assert made == ["To buy"] and todoist.calls[-1][1][4] == "To buy"
    run(s.add("Plan", project="Work"))
    assert made == ["To buy"]
