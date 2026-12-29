import asyncio
from datetime import timedelta
from types import SimpleNamespace

import httpx
from fastapi.testclient import TestClient

from app.core.config import local_today
from app.main import app
from app.plugins.todoist import client  # noqa: F401  (this file is skipped if the plugin is removed)

TODAY = local_today()  # the plugin's "today" is in TIMEZONE, not the test machine's


def _task(id, content, due=None, priority=1, project="p1"):
    return {"id": id, "content": content, "description": "", "project_id": project, "priority": priority,
            "labels": [], "due": {"date": due, "string": "made up", "is_recurring": False} if due else None}


class FakeTodoist:
    """Stands in for api.todoist.com: records requests and answers like API v1."""

    def __init__(self):
        self.calls = []
        self.tasks = [_task("1", "Water the plants", TODAY.isoformat(), 1),
                      _task("2", "Send the invoice", (TODAY - timedelta(days=2)).isoformat(), 4)]

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.calls.append(req)
        path = req.url.path.removeprefix("/api/v1")
        if path == "/projects":
            if not req.url.params.get("cursor"):
                return httpx.Response(200, json={"results": [{"id": "p1", "name": "Inbox", "inbox_project": True}],
                                                 "next_cursor": "c2"})
            return httpx.Response(200, json={"results": [{"id": "p2", "name": "Home"}], "next_cursor": None})
        if path in ("/tasks/filter", "/tasks") and req.method == "GET":
            return httpx.Response(200, json={"results": self.tasks, "next_cursor": None})
        if path == "/tasks" and req.method == "POST":
            import json
            body = json.loads(req.content)
            return httpx.Response(200, json=_task("9", body["content"], TODAY.isoformat(), body.get("priority", 1),
                                                  body.get("project_id", "p1")))
        if path == "/tasks/completed/by_completion_date":
            return httpx.Response(200, json={"items": [{"id": "5", "content": "Old one", "completed_at": "2026-12-01T03:00:00Z",
                                                        "due": {"is_recurring": True}}], "next_cursor": None})
        if path == "/comments" and req.method == "GET":
            return httpx.Response(200, json={"results": [{"id": "c1", "content": "Hi", "posted_at": "2026-12-01T03:00:00Z"},
                                                         {"id": "c2", "content": "x", "is_deleted": True}], "next_cursor": None})
        if path == "/comments" and req.method == "POST":
            import json
            return httpx.Response(200, json={"id": "c3", "content": json.loads(req.content)["content"]})
        if path.startswith("/comments/") and req.method == "DELETE":
            return httpx.Response(204)
        if path.endswith("/close") or path.endswith("/reopen"):
            return httpx.Response(204)
        if path.startswith("/tasks/"):
            return httpx.Response(200, json=self.tasks[0])
        return httpx.Response(404, text="not found")


def _fake(monkeypatch, **settings):
    fake = FakeTodoist()
    base = dict(token="test-token", project="", today_filter="today | overdue", in_brief=True, inbox_in_today=True,
                sync=True, sync_at="03:45")
    monkeypatch.setattr(client, "settings", lambda: SimpleNamespace(**{**base, **settings}))
    monkeypatch.setattr(client, "_client", lambda: httpx.AsyncClient(
        base_url=client.BASE, transport=httpx.MockTransport(fake), headers={"Authorization": "Bearer test-token"}))
    client._projects.clear()
    client._inbox.clear()
    return fake


def test_todoist_is_listed():
    with TestClient(app) as c:
        assert "todoist" in {p["id"] for p in c.get("/api/plugins").json()}


def test_unconfigured_returns_503():
    with TestClient(app) as c:
        assert c.get("/api/todoist/today").status_code == 503


def test_today_uses_the_filter_and_reads_every_page(monkeypatch):
    fake = _fake(monkeypatch)
    got = asyncio.run(client.today())
    flt = [r for r in fake.calls if r.url.path.endswith("/tasks/filter")][0]
    assert flt.url.params["query"] == "today | overdue"
    assert sorted(client._projects().values()) == ["Home", "Inbox"]   # followed next_cursor
    # Overdue first (earlier date); priority shown the app's way (API 4 = p1).
    assert [t["content"] for t in got] == ["Send the invoice", "Water the plants"]
    assert got[0]["overdue"] and got[0]["priority"] == 1 and not got[1]["overdue"] and got[1]["priority"] == 4
    assert got[0]["project"] == "Inbox" and got[0]["url"].endswith("/2")


def test_add_converts_priority_and_finds_the_project(monkeypatch):
    import json
    fake = _fake(monkeypatch)
    t = asyncio.run(client.add("Buy stamps", due="tomorrow 9am", priority=1, project="home"))
    body = json.loads([r for r in fake.calls if r.method == "POST"][0].content)
    assert body == {"content": "Buy stamps", "due_string": "tomorrow 9am", "priority": 4, "project_id": "p2"}
    assert t["priority"] == 1 and t["project"] == "Home"


def test_add_to_an_unknown_project_names_the_real_ones(monkeypatch):
    import pytest
    from app.core.errors import ConnectorError
    _fake(monkeypatch)
    with pytest.raises(ConnectorError, match="Inbox, Home"):
        asyncio.run(client.add("x", project="Garden"))


def test_deadline_is_read_and_sent(monkeypatch):
    import json
    fake = _fake(monkeypatch)
    fake.tasks[0] = {**fake.tasks[0], "deadline": {"date": "2026-12-20"}}
    got = asyncio.run(client.tasks(None))
    assert next(t for t in got if t["id"] == "1")["deadline"] == "2026-12-20"
    asyncio.run(client.add("File taxes", deadline="2027-04-15"))
    body = json.loads([r for r in fake.calls if r.method == "POST"][0].content)
    assert body["deadline_date"] == "2027-04-15"
    asyncio.run(client.update("1", deadline=""))
    upd = [r for r in fake.calls if r.method == "POST" and r.url.path.endswith("/tasks/1")][0]
    assert json.loads(upd.content) == {"deadline_date": None}


def test_todoist_brings_the_tasks_plugin():
    from app.plugins.todoist import plugin
    assert plugin.brings == ["tasks"] and not plugin.tools and not plugin.guidance


def test_inbox_lists_the_inbox_project(monkeypatch):
    fake = _fake(monkeypatch)
    got = asyncio.run(client.inbox())
    listed = [r for r in fake.calls if r.url.path.endswith("/tasks") and r.method == "GET"][0]
    assert listed.url.params["project_id"] == "p1"            # found by inbox_project, not by name
    assert [t["content"] for t in got] == ["Send the invoice", "Water the plants"]


def test_add_to_inbox_ignores_the_default_project(monkeypatch):
    import json
    fake = _fake(monkeypatch, project="Home")
    with TestClient(app) as c:
        r = c.post("/api/todoist/tasks", json={"content": "Buy stamps", "inbox": True})
    assert r.status_code == 200
    sent = json.loads([q for q in fake.calls if q.method == "POST"][0].content)
    assert sent["project_id"] == "p1"


def test_link_search_turns_words_into_a_todoist_filter(monkeypatch):
    from app.plugins.todoist import links
    assert links._filter("call (mum) & dad") == "search: call & search: mum & search: dad"
    assert links._filter("  ") == ""
    fake = _fake(monkeypatch)
    out = asyncio.run(links.link_search("plants", 5))
    assert any(c.url.params.get("query") == "search: plants" for c in fake.calls)
    water = next(t for t in out if t["title"] == "Water the plants")  # the fake ignores the filter
    assert water == {"title": "Water the plants", "url": client.TASK_URL + "1", "subtitle": "Inbox · made up"}


def test_update_reschedules_and_moves(monkeypatch):
    import json
    fake = _fake(monkeypatch)
    asyncio.run(client.update("1", due="no date", priority=1, project="Home"))
    upd = [r for r in fake.calls if r.method == "POST" and r.url.path.endswith("/tasks/1")][0]
    assert json.loads(upd.content) == {"due_string": "no date", "priority": 4}
    move = [r for r in fake.calls if r.url.path.endswith("/tasks/1/move")][0]
    assert json.loads(move.content) == {"project_id": "p2"}


def test_update_with_nothing_to_change_says_so(monkeypatch):
    import pytest
    from app.core.errors import ConnectorError
    _fake(monkeypatch)
    with pytest.raises(ConnectorError, match="Nothing to change"):
        asyncio.run(client.update("1"))


def test_delete_and_reopen(monkeypatch):
    fake = _fake(monkeypatch)
    asyncio.run(client.delete("1"))
    assert any(r.method == "DELETE" and r.url.path.endswith("/tasks/1") for r in fake.calls)
    asyncio.run(client.reopen("1"))
    assert any(r.url.path.endswith("/tasks/1/reopen") for r in fake.calls)


def test_tasks_are_kept_locally_and_checked_live(monkeypatch):
    from app.core import db
    fake = _fake(monkeypatch)
    db.delete_documents("todoist")
    asyncio.run(client.tasks(None))                      # a full listing fills the copy
    assert set(db.document_stamps("todoist")) == {"1", "2"}
    asyncio.run(client.close("2"))
    assert set(db.document_stamps("todoist")) == {"1"}
    live = asyncio.run(client.live_task("1"))
    assert live["title"] == "Water the plants"
    fake.tasks[0] = {**fake.tasks[0], "checked": True}
    assert asyncio.run(client.live_task("1")) is None


def test_completed_and_comments(monkeypatch):
    import json
    fake = _fake(monkeypatch)
    done = asyncio.run(client.completed("2026-11-30T00:00:00Z", "2026-12-07T00:00:00Z"))
    assert done == [{"id": "5", "content": "Old one", "done_at": "2026-12-01T03:00:00Z", "recurring": True,
                     "url": client.TASK_URL + "5"}]
    assert [c["text"] for c in asyncio.run(client.comments("1"))] == ["Hi"]
    assert asyncio.run(client.add_comment("1", "Note"))["text"] == "Note"
    sent = [r for r in fake.calls if r.method == "POST" and r.url.path.endswith("/comments")][0]
    assert json.loads(sent.content) == {"task_id": "1", "content": "Note"}
    asyncio.run(client.delete_comment("c1"))
    assert any(r.method == "DELETE" and r.url.path.endswith("/comments/c1") for r in fake.calls)


def test_add_a_subtask_and_list_subtasks(monkeypatch):
    import json
    fake = _fake(monkeypatch, project="Home")
    asyncio.run(client.add("Book flights", parent_id="1"))
    body = json.loads([r for r in fake.calls if r.method == "POST"][0].content)
    assert body == {"content": "Book flights", "parent_id": "1"}       # no project: it follows the parent
    asyncio.run(client.subtasks("1"))
    assert any(r.url.params.get("parent_id") == "1" for r in fake.calls)
    asyncio.run(client.update("2", parent_id="1"))
    move = [r for r in fake.calls if r.url.path.endswith("/tasks/2/move")][0]
    assert json.loads(move.content) == {"parent_id": "1"}


def test_ids_that_leave_the_tasks_endpoint_are_refused(monkeypatch):
    fake = _fake(monkeypatch)
    import pytest
    from app.core.errors import ConnectorError

    for bad in ("../projects/p2", "1/close", "", "1?x=2"):
        with pytest.raises(ConnectorError):
            asyncio.run(client.close(bad))
    assert not fake.calls
    assert client.seg("6X7rM8997g3RQmvh") == "6X7rM8997g3RQmvh"


def test_brain_changes_to_a_shared_project_wait_for_ok(monkeypatch):
    import json

    from app.core import changes
    from app.core.brain import tools
    from app.core.config import get_settings
    from app.plugins.tasks import store

    fake = _fake(monkeypatch)
    real = fake.__call__

    def shared(req):
        if req.url.path.endswith("/projects"):
            return httpx.Response(200, json={"results": [{"id": "p1", "name": "Inbox", "inbox_project": True},
                                                         {"id": "p2", "name": "Home", "is_shared": True}],
                                             "next_cursor": None})
        return real(req)

    monkeypatch.setattr(client, "_client", lambda: httpx.AsyncClient(
        base_url=client.BASE, transport=httpx.MockTransport(shared), headers={"Authorization": "Bearer test-token"}))
    client._shared.clear()
    from app.plugins.tasks import tools as task_tools
    monkeypatch.setattr(store, "which", lambda: "todoist")
    monkeypatch.setattr(task_tools, "plugin_ready", lambda pid: True)
    monkeypatch.setattr("app.core.plugin.plugin_ready", lambda pid: True)  # Todoist counts as set up
    monkeypatch.setattr(get_settings(), "brain_confirm_over", 0)
    box = tools.toolbox()

    async def run(name, args):
        token = changes.start_turn("shared-test")
        try:
            return await changes.call(box[name], args)
        finally:
            changes.end_turn(token)

    held = json.loads(asyncio.run(run("tasks_add", {"content": "Buy paint", "project": "Home"})))
    assert held["waiting_for_ok"] and "shared with other people" in held["note"]
    posted = [c for c in fake.calls if c.method == "POST" and c.url.path.endswith("/tasks")]
    assert not posted
    assert asyncio.run(task_tools._shared({"content": "Buy milk", "project": "Inbox"})) is None


def test_in_project_reads_one_project_and_is_empty_without_it(monkeypatch):
    fake = _fake(monkeypatch)
    assert len(asyncio.run(client.in_project("home"))) == 2
    got = [r for r in fake.calls if r.url.path.endswith("/tasks")][0]
    assert got.url.params["project_id"] == "p2"
    assert asyncio.run(client.in_project("To buy")) == []
