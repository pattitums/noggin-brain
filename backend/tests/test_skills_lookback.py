"""Looking back over past chats, captures and routines for habits to save as skills (plugins/skills/lookback.py)."""

import asyncio
import json
from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.core import db
from app.core.brain import brain
from app.core.brain.providers.base import TurnResult
from app.main import app
from app.plugins.skills import lookback, store  # this file is skipped if the plugin is removed

REVIEW_TOOLS = ["tasks_list", "money_summary", "calendar_list"]


@pytest.fixture(autouse=True)
def clean():
    store._ensure()
    for table in ("skills", "chats"):
        db.execute(f"DELETE FROM {table}")
    db.execute("DELETE FROM activity WHERE source = 'capture'")
    db.execute("DELETE FROM notifications WHERE source = 'skills'")
    db.execute("DELETE FROM kv WHERE key LIKE 'skills_lookback:%'")
    yield


class Writer:
    """A fake model for brain.write: answers `reply` and keeps what it was sent."""
    name, model = "fake", "claude-opus-5-5"

    def __init__(self, reply="[]"):
        self.reply, self.sent = reply, []

    def user_message(self, text, images=None):
        return {"role": "user", "content": text}

    async def run(self, system, context, messages, tool_defs, execute, max_steps=12, emit=None):
        self.sent.append(messages[-1]["content"])
        return TurnResult(text=self.reply, messages=messages, tool_calls=[])


def days_ago(n: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=n)).isoformat(timespec="seconds")


def past_chat(chat_id, asked, tools, ago):
    db.add_chat_turn(chat_id, asked, "Done.", [{"name": t, "input": {}} for t in tools])
    db.execute("UPDATE chats SET created_at = ?, updated_at = ? WHERE id = ?", (days_ago(ago), days_ago(ago), chat_id))


def weekly_reviews(n=3, start=21):
    for i in range(n):
        past_chat(f"review{i}", f"How did my week go? ({i})", REVIEW_TOOLS + (["recall"] if i else []), start - 7 * i)


def test_habits_group_similar_episodes_seen_on_different_days():
    weekly_reviews()
    past_chat("same-day-a", "Plan a trip", ["notes_search", "notes_create"], 3)
    past_chat("same-day-b", "Plan a trip again", ["notes_search", "notes_create"], 3)
    past_chat("one-tool", "Add a task", ["tasks_add"], 2)
    past_chat("as-skill", "Weekly review", REVIEW_TOOLS + ["skills_use"], 1)          # already a skill: left out
    past_chat("too-old", "How did my week go?", REVIEW_TOOLS, 200)
    eps = lookback.episodes(days_ago(90))
    assert {e["ref"] for e in eps} == {"review0", "review1", "review2", "same-day-a", "same-day-b"}
    assert all("recall" not in e["tools"] for e in eps)                                # common tools say nothing
    [h] = lookback.habits(eps, 3)
    assert h["count"] == 3 and h["days"] == 3 and h["tools"] == sorted(REVIEW_TOOLS)
    assert h["asked"][0] == "How did my week go? (2)" and h["chat_id"] == "review2"
    # Two on the same day isn't a habit, however low the bar.
    assert all("notes_create" not in h["tools"] for h in lookback.habits(eps, 2))


def test_captures_count_too():
    for i in range(3):
        db.log_activity("capture", "dashboard", f"receipt {i} → Added the expense and a task", {
            "tools": ["money_add_expense", "tasks_add"]})
        db.execute("UPDATE activity SET created_at = ? WHERE id = (SELECT max(id) FROM activity)", (days_ago(10 * i + 1),))
    [h] = lookback.habits(lookback.episodes(days_ago(90)), 3)
    assert h["tools"] == ["money_add_expense", "tasks_add"] and h["chat_id"] is None


def test_first_look_goes_back_a_year_suggests_and_doesnt_repeat(monkeypatch):
    writer = Writer('Here: [{"habit": 1, "name": "Weekly review", "when": "When Sam asks how the week went", '
                    '"steps": ["List open tasks", "Sum this week\'s spending", "Check next week"]}, '
                    '{"habit": 7, "name": "Stray", "steps": "1. x"}]')
    monkeypatch.setattr(brain, "get_provider", lambda: writer)
    weekly_reviews(start=300)  # older than SKILLS_LOOKBACK_DAYS, inside the first year
    assert lookback.due()

    out = asyncio.run(lookback.look())
    assert out["days"] == 365 and out["habits"] == 1 and out["new"] == 1
    assert out["suggested"] == ["Weekly review", "Stray"]
    assert "Habit 1: 3 times on 3 days" in writer.sent[0] and "tasks_list" in writer.sent[0]
    s = store.find("Weekly review", status="suggested")
    assert s["steps"].startswith("1. List open tasks") and s["chat_id"] == "review2"
    assert s["why"].startswith("You did this 3 times between ")
    assert store.find("Stray", status="suggested")["why"] == "From what you've done so far"   # no such habit number
    assert store.all_skills() == []                                                         # nothing active until kept
    [n] = [n for n in db.list_notifications(unread_only=True) if n["source"] == "skills"]
    assert n["title"] == "Noggin suggests 2 skills from what you've done so far"
    assert not lookback.due()

    # The same habit isn't sent again until it happens more often.
    again = asyncio.run(lookback.look(days=365))
    assert again["habits"] == 1 and again["new"] == 0 and len(writer.sent) == 1
    past_chat("review9", "Weekly review please", REVIEW_TOOLS, 1)
    writer.reply = '[{"habit": 1, "name": "weekly  review", "steps": "1. y"}]'          # a skill that exists: dropped
    third = asyncio.run(lookback.look(days=365))
    assert third["new"] == 1 and third["suggested"] == [] and "- Weekly review:" in writer.sent[-1]


def test_nothing_repeated_costs_nothing(monkeypatch):
    writer = Writer()
    monkeypatch.setattr(brain, "get_provider", lambda: writer)
    past_chat("once", "Plan a trip", ["notes_search", "notes_create"], 3)
    out = asyncio.run(lookback.look())
    assert out["habits"] == 0 and writer.sent == []


def test_a_failed_model_call_tries_the_habit_again(monkeypatch):
    class Down(Writer):
        async def run(self, *a, **k):
            raise RuntimeError("rate limited")
    monkeypatch.setattr(brain, "get_provider", lambda: Down())
    weekly_reviews()
    out = asyncio.run(lookback.look())
    assert out["error"] and out["suggested"] == []
    assert lookback._fresh(lookback.habits(lookback.episodes(days_ago(90)), 3))  # still new next time


def test_due_follows_the_interval(monkeypatch):
    db.kv_set("skills_lookback:last", json.dumps({"at": "2026-12-01T03:00:00+00:00"}))
    assert not lookback.due(date(2026, 12, 7))
    assert lookback.due(date(2026, 12, 8))


def test_routes_and_job(monkeypatch):
    writer = Writer('[{"habit": 1, "name": "Weekly review", "steps": "1. a"}]')
    monkeypatch.setattr(brain, "get_provider", lambda: writer)
    weekly_reviews()
    c = TestClient(app)
    status = c.get("/api/skills/lookback/status").json()
    assert status["enabled"] is True and status["last"] is None and status["repeat_min"] == 3
    ran = c.post("/api/skills/lookback/run", params={"days": 60}).json()
    assert ran["days"] == 60 and ran["suggested"] == ["Weekly review"]
    listed = c.get("/api/skills", params={"status": "suggested"}).json()
    assert listed[0]["why"].startswith("You did this 3 times")
    assert c.get("/api/skills/lookback/status").json()["last"]["suggested"] == ["Weekly review"]
    assert asyncio.run(lookback.job()).startswith("Looked back on ")                     # not due again yet

