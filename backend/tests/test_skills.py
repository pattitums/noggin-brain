"""Skills: procedures the brain saves and follows the same way each time (plugins/skills)."""

import asyncio
import json

import pytest
from fastapi.testclient import TestClient

from app.core import changes, config, db, spaces
from app.core.brain import brain, tools
from app.core.brain.providers.base import TurnResult
from app.core.config import get_settings
from app.main import app
from app.plugins import skills as skills_plugin  # this file is skipped if the plugin is removed
from app.plugins.skills import manage, store, suggest

REVIEW = {"name": "Weekly review", "when": "When asked for a weekly review",
          "steps": "1. tasks_list overdue\n2. money_summary this month\n3. Write three lines."}


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    store._ensure()
    db.execute("DELETE FROM skills")
    db.execute("DELETE FROM changes")
    db.execute("DELETE FROM chats")
    db.execute("DELETE FROM notifications WHERE source = 'skills'")
    monkeypatch.setattr(get_settings(), "brain_confirm_deletes", True)
    yield


class Model:
    """A fake model: makes the scripted tool calls, then replies. A one-step call (brain.write) answers `write`."""

    def __init__(self, calls=(), write="null"):
        self.name, self.model, self.calls, self.write = "fake", "claude-opus-5-5", list(calls), write
        self.answers, self.seen = [], []

    def user_message(self, text, images=None):
        return {"role": "user", "content": text}

    async def run(self, system, context, messages, tool_defs, execute, max_steps=12, emit=None):
        self.seen.append({"system": system, "context": context, "messages": messages})
        if max_steps == 1:
            return TurnResult(text=self.write, messages=messages, tool_calls=[])
        made = []
        for name, args in self.calls:
            try:
                out = await execute(name, args)
                made.append({"name": name, "input": args, "result": out, "ok": True})
            except Exception as e:
                out = f"error: {e}"
                made.append({"name": name, "input": args, "error": str(e), "ok": False})
            self.answers.append(out)
        return TurnResult(text="ok", messages=messages, tool_calls=made)


def chat(monkeypatch, calls, conv="c1"):
    model = Model(calls)
    monkeypatch.setattr(brain, "get_provider", lambda: model)
    out = asyncio.run(brain.chat("do it", conv, persist=False))
    return out, model


def saved(monkeypatch, args, conv="c1"):
    """The brain saves a skill: it waits for the owner's OK (text it read can't plant one), then runs."""
    before = store.all_skills()
    out, model = chat(monkeypatch, [("skills_save", args)], conv)
    assert json.loads(model.answers[0])["waiting_for_ok"] is True and store.all_skills() == before
    [change] = asyncio.run(changes.confirm([out["changes"][0]["id"]]))
    assert change["status"] == "done", change
    result = json.loads(db.query("SELECT result FROM changes WHERE id = ?", (change["id"],))[0]["result"])
    return change, result


def test_brain_saves_a_skill_then_sees_and_uses_it(monkeypatch):
    change, result = saved(monkeypatch, REVIEW)
    assert result["new"] is True
    [s] = store.all_skills()
    assert s["name"] == "Weekly review" and s["use_when"] == "When asked for a weekly review" and s["source"] == "brain"
    assert change["can_undo"]

    # Next chat: the skill is named in the context, with how to use it, and the filing rule is in the prompt.
    _, model = chat(monkeypatch, [("skills_use", {"name": "weekly REVIEW"})], conv="c2")
    assert "Weekly review (When asked for a weekly review)" in model.seen[0]["context"]
    assert "skills_use" in model.seen[0]["context"] and "skills_save" in model.seen[0]["system"]
    used = json.loads(model.answers[0])
    assert used["steps"].startswith("1. tasks_list") and "Follow these steps" in used["note"]
    assert store.get(s["id"])["uses"] == 1 and store.get(s["id"])["last_used"]

    _, model = chat(monkeypatch, [("skills_use", {"name": "Month end"})], conv="c3")
    assert "No skill called" in model.answers[0]


def test_saving_the_same_name_improves_it_and_undo_puts_the_old_one_back(monkeypatch):
    first, _ = manage.save(REVIEW)
    change, result = saved(monkeypatch, {**REVIEW, "name": "weekly review", "steps": "1. Better steps"})
    assert result["new"] is False
    assert [s["steps"] for s in store.all_skills()] == ["1. Better steps"]
    undone = asyncio.run(changes.undo([change["id"]]))
    assert undone[0]["status"] == "undone"
    assert store.get(first["id"])["steps"] == REVIEW["steps"] and store.get(first["id"])["name"] == "Weekly review"

    # Undoing a new skill removes it.
    change, _ = saved(monkeypatch, {"name": "Trip prep", "steps": "1. Pack"}, conv="c4")
    asyncio.run(changes.undo([change["id"]]))
    assert [s["name"] for s in store.all_skills()] == ["Weekly review"]


def test_delete_waits_for_ok_and_can_be_undone(monkeypatch):
    s, _ = manage.save(REVIEW)
    out, _ = chat(monkeypatch, [("skills_delete", {"name": "Weekly review"})])
    [c] = out["changes"]
    assert c["status"] == "pending" and c["summary"] == "skills delete: Weekly review"
    assert store.get(s["id"])
    asyncio.run(changes.confirm([c["id"]]))
    assert store.all_skills() == []
    asyncio.run(changes.undo([c["id"]]))
    assert store.get(s["id"])["name"] == "Weekly review"


def test_checks_on_save():
    with pytest.raises(Exception, match="needs a name"):
        manage.save({"steps": "1. x"})
    with pytest.raises(Exception, match="needs its steps"):
        manage.save({"name": "Empty"})


def _procedure_chat(chat_id="chat1", tools_used=("tasks_list", "money_summary", "calendar_list", "notes_create")):
    db.add_chat_turn(chat_id, "Let's do a review of my week", "Here's your week.",
                     [{"name": t, "input": {"when": "this week"}} for t in tools_used])


def test_quiet_chat_with_a_procedure_gets_one_suggestion(monkeypatch):
    model = Model(write='```json\n{"name": "Week review", "when": "Asked to review the week", '
                        '"steps": ["List overdue tasks", "Sum spending"]}\n```')
    monkeypatch.setattr(brain, "get_provider", lambda: model)
    suggest.since()
    _procedure_chat()
    _procedure_chat("short", tools_used=("tasks_list",))                 # too few steps: not read by the model
    _procedure_chat("saved", tools_used=("tasks_list", "money_summary", "calendar_list", "skills_save"))

    out = asyncio.run(suggest.run(idle_minutes=0))
    assert out["chats"] == 3 and out["suggested"] == ["Week review"]
    assert len([s for s in model.seen if "NEW:" in s["messages"][-1]["content"]]) == 1
    sent = model.seen[-1]["messages"][-1]["content"]
    assert 'called money_summary {"when": "this week"}' in sent
    [s] = store.all_skills("suggested")
    assert s["steps"] == "1. List overdue tasks\n2. Sum spending" and s["chat_id"] == "chat1"
    assert s["chat_title"] == "Let's do a review of my week"
    assert store.all_skills() == []                                        # nothing active until kept
    assert any(n["source"] == "skills" for n in db.list_notifications(unread_only=True))

    # Read once: running again does nothing, and a continued chat is read again without repeating the name.
    assert asyncio.run(suggest.run(idle_minutes=0))["chats"] == 0
    _procedure_chat()
    assert asyncio.run(suggest.run(idle_minutes=0))["suggested"] == []
    assert "- Week review: Asked to review the week" in model.seen[-1]["messages"][-1]["content"]


def test_keep_edit_skip_from_the_tab(monkeypatch):
    c = TestClient(app)
    a = store.create("Week review", "", "1. a", status="suggested", source="suggested")
    b = store.create("Bill check", "", "1. b", status="suggested", source="suggested")
    assert [s["name"] for s in c.get("/api/skills", params={"status": "suggested"}).json()] == ["Bill check", "Week review"]
    kept = c.post(f"/api/skills/{a['id']}/keep", json={"name": "Weekly review", "steps": "1. a, edited"}).json()
    assert kept["status"] == "active" and kept["name"] == "Weekly review" and kept["steps"] == "1. a, edited"
    assert c.post(f"/api/skills/{b['id']}/skip").json()["status"] == "skipped"
    assert c.post(f"/api/skills/{b['id']}/keep").status_code == 404        # only waiting ones
    assert [s["name"] for s in c.get("/api/skills").json()] == ["Weekly review"]
    assert skills_plugin.plugin.status().detail == "1 skill"


def test_routes():
    c = TestClient(app)
    made = c.post("/api/skills", json=REVIEW)
    assert made.status_code == 200, made.text
    sid = made.json()["id"]
    assert made.json()["source"] == "owner"
    assert c.post("/api/skills", json={"name": "No steps"}).status_code == 400
    other = c.post("/api/skills", json={"name": "Month end", "steps": "1. x"}).json()
    assert c.put(f"/api/skills/{other['id']}", json={"name": "weekly review"}).status_code == 400  # name taken
    assert c.put(f"/api/skills/{sid}", json={"steps": "1. new"}).json()["steps"] == "1. new"
    assert c.get("/api/skills/suggest/status").json()["enabled"] is True
    assert c.delete(f"/api/skills/{sid}").json() == {"ok": True}
    assert c.delete(f"/api/skills/{sid}").status_code == 404
    assert skills_plugin.plugin.status().detail == "1 skill"


def test_each_space_has_its_own_skills(monkeypatch):
    monkeypatch.setenv("SPACES", "Work")
    config.get_settings.cache_clear()
    spaces.reset()
    try:
        manage.save(REVIEW)
        with spaces.use("work"):
            assert store.all_skills() == []
            manage.save({"name": "Standup notes", "steps": "1. x"})
            assert [s["name"] for s in store.all_skills()] == ["Standup notes"]
        assert [s["name"] for s in store.all_skills()] == ["Weekly review"]
    finally:
        with spaces.use("work"):
            db.execute("DELETE FROM skills")
        monkeypatch.delenv("SPACES")
        config.get_settings.cache_clear()
        spaces.reset()


def test_parse_is_tolerant():
    assert suggest.parse("null") is None
    assert suggest.parse("<think>x</think> nothing here") is None
    assert suggest.parse('{"name": "", "steps": "1. x"}') is None
    assert suggest.parse('{"name": " Plan  week ", "steps": "1. x"}') == {"name": "Plan week", "when": "", "steps": "1. x"}
