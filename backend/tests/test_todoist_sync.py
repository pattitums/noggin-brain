"""Todoist kept in step with Noggin's task list, both ways (todoist/sync.py on core/twoway.py),
against a stand-in for Todoist's Sync and REST APIs."""

import asyncio
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import pytest

from app.core import db, twoway
from app.core.config import local_today
from app.plugins.tasks import service, store
import app.plugins.todoist as todoist_plugin
from app.plugins.todoist import client
from app.plugins.todoist import sync as todoist_sync

TODAY = local_today()


def run(x):
    return asyncio.run(x)


class Todoist:
    """Keeps tasks and comments, and answers /sync with what changed since the token."""

    def __init__(self):
        self.v = 0
        self.tasks: dict[str, dict] = {}
        self.notes: dict[str, dict] = {}
        self.projects = {"p1": {"id": "p1", "name": "Inbox", "inbox_project": True}, "p2": {"id": "p2", "name": "Home"}}
        self.calls = []
        self.n = 100

    def _tick(self, obj):
        self.v += 1
        obj["_v"] = self.v
        obj["updated_at"] = (datetime.now(timezone.utc) + timedelta(seconds=self.v)).isoformat()

    def add(self, content, due=None, string=None, recurring=False, project="p1", **kw):
        self.n += 1
        t = {"id": str(self.n), "content": content, "description": "", "project_id": project, "priority": 1,
             "labels": [], "checked": False, "is_deleted": False, "note_count": 0,
             "due": {"date": due, "string": string or due, "is_recurring": recurring} if due else None, **kw}
        self._tick(t)
        self.tasks[t["id"]] = t
        return t

    def note(self, task_id, text):
        self.n += 1
        n = {"id": str(self.n), "item_id": task_id, "content": text, "is_deleted": False}
        self._tick(n)
        n["posted_at"] = n["updated_at"]
        self.notes[n["id"]] = n
        return n

    def _out(self, t):
        return {k: v for k, v in t.items() if k != "_v"}

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.calls.append((req.method, req.url.path.removeprefix("/api/v1")))
        path, m = req.url.path.removeprefix("/api/v1"), req.method
        body = json.loads(req.content) if req.content and m == "POST" and path != "/sync" else {}
        if path == "/sync":
            form = dict(x.split("=", 1) for x in req.content.decode().split("&"))
            since = 0 if form["sync_token"] == "%2A" else int(form["sync_token"])
            return httpx.Response(200, json={
                "sync_token": str(self.v), "full_sync": since == 0,
                "projects": list(self.projects.values()) if since == 0 else [],
                "items": [self._out(t) for t in self.tasks.values() if t["_v"] > since
                          and (since or not (t["checked"] or t["is_deleted"]))],
                "notes": [self._out(n) for n in self.notes.values() if n["_v"] > since
                          and (since or not n["is_deleted"])]})
        if path == "/projects" and m == "GET":
            return httpx.Response(200, json={"results": list(self.projects.values()), "next_cursor": None})
        if path == "/projects" and m == "POST":
            p = {"id": f"p{len(self.projects) + 1}", "name": body["name"]}
            self.projects[p["id"]] = p
            return httpx.Response(200, json=p)
        if path == "/tasks" and m == "GET":
            return httpx.Response(200, json={"results": [self._out(t) for t in self.tasks.values()
                                                         if not t["checked"] and not t["is_deleted"]],
                                             "next_cursor": None})
        if path == "/tasks" and m == "POST":
            par = self.tasks.get(body.get("parent_id") or "")
            t = self.add(body["content"], project=par["project_id"] if par else body.get("project_id", "p1"),
                         parent_id=body.get("parent_id"))
            self._edit(t, body)
            return httpx.Response(200, json=self._out(t))
        if path == "/comments" and m == "GET":
            tid = req.url.params["task_id"]
            return httpx.Response(200, json={"results": [self._out(n) for n in self.notes.values()
                                                         if n["item_id"] == tid and not n["is_deleted"]],
                                             "next_cursor": None})
        if path == "/comments" and m == "POST":
            n = self.note(body["task_id"], body["content"])
            return httpx.Response(200, json=self._out(n))
        if path.startswith("/comments/") and m == "DELETE":
            n = self.notes[path.split("/")[2]]
            n["is_deleted"] = True
            self._tick(n)
            return httpx.Response(204)
        parts = path.strip("/").split("/")
        if parts[0] == "tasks" and len(parts) >= 2:
            t = self.tasks.get(parts[1])
            if not t or t["is_deleted"]:
                return httpx.Response(404, text="not found")
            if len(parts) == 3:
                if parts[2] == "close":
                    t["checked"] = True
                elif parts[2] == "reopen":
                    t["checked"] = False
                elif parts[2] == "move" and body.get("parent_id"):
                    t["parent_id"], t["project_id"] = body["parent_id"], self.tasks[body["parent_id"]]["project_id"]
                elif parts[2] == "move":
                    t["project_id"], t["parent_id"] = body["project_id"], None
                self._tick(t)
                return httpx.Response(204)
            if m == "DELETE":
                t["is_deleted"] = True
                self._tick(t)
                return httpx.Response(204)
            if m == "POST":
                self._edit(t, body)
                self._tick(t)
            return httpx.Response(200, json=self._out(t))
        return httpx.Response(404, text="not found")

    def _edit(self, t, body):
        for k in ("content", "description", "priority", "labels"):
            if k in body:
                t[k] = body[k]
        if "deadline_date" in body:
            t["deadline"] = {"date": body["deadline_date"]} if body["deadline_date"] else None
        if "due_date" in body:
            t["due"] = {"date": body["due_date"], "string": body["due_date"], "is_recurring": False}
        if "due_datetime" in body:
            t["due"] = {"date": body["due_datetime"], "string": "at a time", "is_recurring": False}
        if "due_string" in body:
            s = body["due_string"]
            t["due"] = None if s == "no date" else {"date": TODAY.isoformat(), "string": s,
                                                    "is_recurring": s.startswith("every")}


@pytest.fixture
def todo(monkeypatch):
    fake = Todoist()
    tset = SimpleNamespace(token="test-token", project="", today_filter="today | overdue", sync=True,
                           sync_at="03:45", two_way=True)
    for mod in (client, todoist_sync, todoist_plugin):
        monkeypatch.setattr(mod, "settings", lambda: tset)
    monkeypatch.setattr(client, "_client", lambda: httpx.AsyncClient(
        base_url=client.BASE, transport=httpx.MockTransport(fake), headers={"Authorization": "Bearer test-token"}))
    s = SimpleNamespace(store="local", project="", lists="Follow up, To buy", in_brief=True, inbox_in_today=True, reminders=True, remind_before=0)
    for mod in (store, service):
        monkeypatch.setattr(mod, "settings", lambda: s)
    client._projects.clear()
    client._inbox.clear()
    for t in ("tasks_items", "tasks_done", "tasks_comments"):
        store._db().execute(f"DELETE FROM {t}")
    for t in ("sync_links", "sync_log", "sync_conflicts"):
        db.execute(f"DELETE FROM {t}")
    db.execute("DELETE FROM kv WHERE key LIKE 'twoway:%'")
    fake.settings = tset
    return fake


def sync():
    return run(twoway.run("todoist", todoist_sync.SYNC))


def local_titles(open_only=True):
    q = "SELECT content FROM tasks_items" + (" WHERE completed_at IS NULL" if open_only else "")
    return sorted(r["content"] for r in store._db().query(q))


def open_in_todoist(fake):
    return sorted(t["content"] for t in fake.tasks.values() if not t["checked"] and not t["is_deleted"])


def test_after_copying_in_nothing_doubles_and_new_tasks_go_both_ways(todo):
    todo.add("Water the plants", TODAY.isoformat())
    todo.add("Pay rent", TODAY.isoformat(), "every month on 1", recurring=True)
    assert run(service.import_from_todoist())["copied"] == 2
    local = store.LocalStore()
    run(local.add("Buy stamps", "tomorrow"))
    todo.add("From the phone")

    sync()

    assert local_titles() == ["Buy stamps", "From the phone", "Pay rent", "Water the plants"]
    assert open_in_todoist(todo) == ["Buy stamps", "From the phone", "Pay rent", "Water the plants"]
    stamps = next(t for t in todo.tasks.values() if t["content"] == "Buy stamps")
    assert stamps["due"]["date"] == (TODAY + timedelta(days=1)).isoformat()
    # Copying again later finds them all paired
    assert run(service.import_from_todoist())["copied"] == 0


def test_finish_edit_and_delete_go_both_ways(todo):
    a = todo.add("Call mum")
    b = todo.add("Renew passport")
    sync()
    local = store.LocalStore()
    ids = {r["content"]: str(r["id"]) for r in store._db().query("SELECT id, content FROM tasks_items")}

    run(local.update(ids["Call mum"], content="Call mum on Sunday", priority=1, project="Home"))
    run(local.close(ids["Renew passport"]))
    sync()
    assert (a["content"], a["priority"], a["project_id"]) == ("Call mum on Sunday", 4, "p2")
    assert b["checked"]

    a["checked"] = True  # ticked off in Todoist
    todo._tick(a)
    sync()
    assert local_titles() == []

    run(local.reopen(ids["Call mum"]))
    sync()
    assert not a["checked"]

    run(local.delete(ids["Call mum"]))
    sync()
    assert a["is_deleted"]


def test_comments_go_both_ways(todo):
    t = todo.add("Plan the trip")
    todo.note(t["id"], "Check the train times")
    sync()
    lid = str(store._db().query("SELECT id FROM tasks_items")[0]["id"])
    local = store.LocalStore()
    assert [c["text"] for c in run(local.comments(lid))] == ["Check the train times"]

    run(local.add_comment(lid, "Booked the hotel"))
    sync()
    assert sorted(n["content"] for n in todo.notes.values() if not n["is_deleted"]) == \
        ["Booked the hotel", "Check the train times"]

    todo.note(t["id"], "Bring the charger")  # only a comment changed there
    sync()
    assert [c["text"] for c in run(local.comments(lid))] == \
        ["Check the train times", "Booked the hotel", "Bring the charger"]


def test_todoist_keeps_its_own_repeat_words_when_only_the_name_changes(todo):
    t = todo.add("Gym", TODAY.isoformat(), "every 3rd friday", recurring=True)
    sync()
    lid = str(store._db().query("SELECT id FROM tasks_items")[0]["id"])
    run(store.LocalStore().update(lid, content="Gym, legs"))
    sync()
    assert (t["content"], t["due"]["string"]) == ("Gym, legs", "every 3rd friday")


def test_no_sync_while_tasks_live_in_todoist(todo, monkeypatch):
    monkeypatch.setattr(store, "settings", lambda: SimpleNamespace(store="todoist", project="", lists=""))
    todo.add("Stays put")
    assert sync().startswith("Off")
    assert local_titles(open_only=False) == []


def test_turned_off_in_settings(todo):
    todo.settings.two_way = False
    assert sync() == "Off in settings"
    assert twoway.connectors("tasks") == []


def test_subtasks_keep_their_parent_both_ways(todo):
    trip = todo.add("Trip", project="p2")
    todo.add("Pack socks", project="p2", parent_id=trip["id"])
    sync()
    rows = {r["content"]: r for r in store._db().query("SELECT id, content, parent_id FROM tasks_items")}
    assert rows["Pack socks"]["parent_id"] == rows["Trip"]["id"]

    local = store.LocalStore()
    charger = run(local.add("Pack the charger", parent_id=str(rows["Trip"]["id"])))
    run(local.update(str(rows["Pack socks"]["id"]), parent_id="none"))
    sync()
    by = {t["content"]: t for t in todo.tasks.values()}
    assert by["Pack the charger"]["parent_id"] == trip["id"]
    assert by["Pack socks"].get("parent_id") is None
    assert charger["parent_id"] == str(rows["Trip"]["id"])
