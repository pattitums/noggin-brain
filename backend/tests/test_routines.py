import asyncio
import json
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from app.core import config, db, scheduler, spaces
from app.core.brain import brain, tools
from app.core.plugin import Job, ToolSpec, obj_schema
from app.main import app
from app.plugins.routines import manage, runner, schedule, store  # this file is skipped if the plugin is removed

TZ = ZoneInfo("Asia/Manila")
FRI_5PM = {"every": "week", "days": ["fri"], "at": "17:00"}


def at(*args):
    return datetime(*args, tzinfo=TZ)


@pytest.fixture(autouse=True)
def clean():
    for r in store.all_routines():
        store.delete(r["id"])
    yield


@pytest.fixture
def fake_tools(monkeypatch):
    """A made-up spending tool in place of the real ones, so no source is needed."""
    calls = []

    async def spending(a):
        calls.append(a)
        return {"month": a.get("month"), "total": 12345.5,
                "by_category": [{"name": "Groceries", "amount": 8000}, {"name": "Transport", "amount": 4345.5}]}

    async def broken(a):
        raise RuntimeError("source is down")

    box = {t.name: t for t in [ToolSpec("demo_spending", "Spending", obj_schema({"month": {"type": "string"}}), spending),
                               ToolSpec("demo_broken", "Broken", obj_schema({}), broken)]}
    monkeypatch.setattr(tools, "toolbox", lambda: box)
    return calls


# --- schedules ---

def test_schedule_next_runs():
    s = schedule.normalize(FRI_5PM)
    assert schedule.describe(s) == "Every Friday at 17:00"
    assert schedule.next_after(s, at(2026, 12, 11, 16, 59)) == at(2026, 12, 11, 17, 0)   # a Friday
    assert schedule.next_after(s, at(2026, 12, 11, 17, 0)) == at(2026, 12, 18, 17, 0)

    wd = schedule.normalize({"every": "weekday", "at": "8:05"})
    assert wd == {"every": "week", "at": "08:05", "days": ["mon", "tue", "wed", "thu", "fri"]}
    assert schedule.describe(wd) == "Weekdays at 08:05"
    assert schedule.next_after(wd, at(2026, 12, 12, 9, 0)) == at(2026, 12, 14, 8, 5)     # Saturday -> Monday

    m = schedule.normalize({"every": "month", "days": [31, 1], "at": "09:00"})
    assert schedule.describe(m) == "Monthly on the 1st and the 31st at 09:00"
    assert schedule.next_after(m, at(2027, 2, 2, 0, 0)) == at(2027, 2, 28, 9, 0)        # 31 = last day in February
    last = schedule.normalize({"every": "monthly", "days": "last", "at": "20:00"})
    assert schedule.upcoming(last, at(2026, 12, 31, 21, 0), 2) == [at(2027, 1, 31, 20, 0), at(2027, 2, 28, 20, 0)]

    h = schedule.normalize({"every": "hours", "interval": 4, "at": "08:30", "until": "18:00"})
    assert schedule.describe(h) == "Every 4 hours from 08:30 to 18:00"
    assert schedule.upcoming(h, at(2026, 12, 11, 9, 0), 3) == [at(2026, 12, 11, 12, 30), at(2026, 12, 11, 16, 30),
                                                                 at(2026, 12, 12, 8, 30)]


@pytest.mark.parametrize("bad", [None, {"every": "fortnight"}, {"every": "week", "at": "17:00"},
                                 {"every": "week", "days": ["funday"]}, {"every": "day", "at": "25:00"},
                                 {"every": "month", "days": [0]}, {"every": "hours", "interval": 30}])
def test_bad_schedules_say_why(bad):
    with pytest.raises(schedule.ScheduleError):
        schedule.normalize(bad)


# --- dates and plain output ---

def test_dates_fill_steps_and_prompts():
    d = runner.dates(date(2026, 12, 11))
    assert d["week_start"] == "2026-12-07" and d["week_end"] == "2026-12-13"
    assert d["last_month"] == "2026-11" and d["last_month_end"] == "2026-11-30" and d["month_end"] == "2026-12-31"
    filled = runner.fill({"month": "{month}", "q": ["since {week_start}", "{unknown}"], "n": 3}, d)
    assert filled == {"month": "2026-12", "q": ["since 2026-12-07", "{unknown}"], "n": 3}


def test_render_lays_out_json_without_ai():
    text = runner.render_output(json.dumps({
        "total": 12345.5, "id": "skip-me",
        "tasks": [{"id": "1", "content": "Pay rent", "url": "https://example.com/t/1", "due": "2026-12-15"}]}))
    assert "- total: 12,345.5" in text and "skip-me" not in text
    assert "**[Pay rent](https://example.com/t/1)** · due: 2026-12-15" in text
    assert runner.render_output("Already plain text") == "Already plain text"


# --- adding and running ---

def test_data_routine_runs_with_no_ai(fake_tools, monkeypatch):
    async def no_llm(*a, **k):
        raise AssertionError("a data routine must not call the model")
    monkeypatch.setattr(brain, "compose", no_llm)
    monkeypatch.setattr(brain, "chat", no_llm)

    r = manage.create({"name": "Weekly spending", "schedule": FRI_5PM,
                       "steps": [{"tool": "demo_spending", "input": {"month": "{month}"}}]})
    assert r["kind"] == "data" and r["when"] == "Every Friday at 17:00"
    run = asyncio.run(runner.run(store.get(r["id"]), "manual"))
    assert run["ok"] and run["model"] == ""
    assert fake_tools[0]["month"] == config.local_today().strftime("%Y-%m")
    assert "Groceries" in run["output"] and "12,345.5" in run["output"]
    n = [x for x in db.list_notifications() if x["source"] == "routines"][0]
    assert n["title"] == "Weekly spending" and "Groceries" in n["body"]
    assert store.runs(r["id"])[0]["trigger"] == "manual"


def test_summary_routine_uses_one_cheap_call(fake_tools, monkeypatch):
    seen = {}

    async def compose(instructions, material, task="write", tier="frontier"):
        seen.update(instructions=instructions, material=material, task=task, tier=tier)
        return {"text": "You spent 12,345.50 this week, mostly groceries.", "model": "m", "model_label": "Haiku 5.5"}
    monkeypatch.setattr(brain, "compose", compose)

    r = manage.create({"name": "Spending note", "schedule": FRI_5PM, "prompt": "Sum up spending since {week_start}.",
                       "steps": [{"tool": "demo_spending", "input": {"month": "{month}"}, "label": "This month"}]})
    assert r["kind"] == "summary"
    run = asyncio.run(runner.run(store.get(r["id"])))
    assert run["ok"] and run["model"] == "Haiku 5.5" and run["output"].startswith("You spent")
    assert seen["task"] == "routine" and seen["tier"] == "local"          # starts on the easy tier
    assert "Sum up spending since 20" in seen["instructions"] and "{week_start}" not in seen["instructions"]
    assert "Groceries" in seen["material"]


def test_prompt_only_routine_is_a_brain_turn(monkeypatch):
    seen = {}

    async def chat(message, **k):
        seen.update(message=message, **k)
        return {"reply": "Done.", "failed": [], "model_label": "Sonnet 5.5"}
    monkeypatch.setattr(brain, "chat", chat)
    r = manage.create({"name": "Tidy inbox", "schedule": {"every": "day", "at": "21:00"}, "prompt": "Tidy my inbox",
                       "level": "middle"})
    run = asyncio.run(runner.run(store.get(r["id"])))
    assert r["kind"] == "agent" and run["output"] == "Done." and run["model"] == "Sonnet 5.5"
    assert seen["origin"] == "Routine" and seen["tier"] == "middle" and seen["persist"] is False


def test_failed_step_is_reported_not_hidden(fake_tools):
    r = manage.create({"name": "Two pulls", "schedule": FRI_5PM, "notify": False,
                       "steps": [{"tool": "demo_spending"}, {"tool": "demo_broken"}]})
    run = asyncio.run(runner.run(store.get(r["id"])))
    assert not run["ok"] and "Didn't work: source is down" in run["output"] and "Groceries" in run["output"]
    assert not [x for x in db.list_notifications() if "Two pulls" in x["title"]]   # notify off


def test_checks_on_add(fake_tools):
    with pytest.raises(Exception, match="no tool called nope"):
        manage.create({"name": "x", "schedule": FRI_5PM, "steps": [{"tool": "nope"}]})
    with pytest.raises(Exception, match="needs steps"):
        manage.create({"name": "x", "schedule": FRI_5PM})
    with pytest.raises(Exception, match="Schedule"):
        manage.create({"name": "x", "schedule": {"every": "week"}, "prompt": "hi"})


def test_routines_cant_make_routines(fake_tools):
    from app.plugins.routines.tools import _add
    token = brain._origin.set("Routine")
    try:
        with pytest.raises(ValueError):
            asyncio.run(_add({"name": "loop", "schedule": FRI_5PM, "prompt": "again"}))
    finally:
        brain._origin.reset(token)
    assert "routines_add" not in runner.toolbox()


# --- the scheduler ---

def test_tick_runs_due_routines_once_and_skips_long_missed_ones(fake_tools, monkeypatch):
    r = manage.create({"name": "Due now", "schedule": FRI_5PM, "steps": [{"tool": "demo_spending"}]})
    old = manage.create({"name": "Long missed", "schedule": FRI_5PM, "steps": [{"tool": "demo_spending"}]})
    store.update(r["id"], next_run="2026-12-11T17:00:00+08:00")
    store.update(old["id"], next_run="2026-12-04T17:00:00+08:00")
    monkeypatch.setattr(runner, "now", lambda: at(2026, 12, 11, 17, 0, 40))

    async def go():
        out = await runner.tick()
        await asyncio.gather(*[t for t in runner._running.values() if not t.done()])
        return out
    out = asyncio.run(go())
    assert out == "Started Due now; Missed Long missed"
    assert store.get(r["id"])["next_run"] == "2026-12-18T17:00:00+08:00"
    assert store.runs(r["id"])[0]["ok"] and store.runs(old["id"])[0]["trigger"] == "missed"
    assert asyncio.run(runner.tick()) == "Nothing due"                     # not run twice


def test_paused_routine_doesnt_run_and_resuming_skips_the_missed_one(fake_tools, monkeypatch):
    r = manage.create({"name": "Paused", "schedule": FRI_5PM, "steps": [{"tool": "demo_spending"}]})
    manage.change(r["id"], {"enabled": False})
    store.update(r["id"], next_run="2020-01-03T17:00:00+08:00")
    assert asyncio.run(runner.tick()) == "Nothing due"
    back = manage.change("paused", {"enabled": True})                       # by name, any case
    assert back["next_run"] > "2026"


def test_every_minute_jobs(monkeypatch):
    async def h():
        return "ok"
    job = Job("often", "t", "00:00", h, every_minutes=1)
    t = at(2026, 12, 11, 10, 0, 0)
    assert scheduler.is_due(job, t) and scheduler.when(job) == "every minute"
    scheduler.mark_scheduled(job, t)
    assert not scheduler.is_due(job, at(2026, 12, 11, 10, 0, 30))
    assert scheduler.is_due(job, at(2026, 12, 11, 10, 1, 0))


def test_each_space_has_its_own_routines(fake_tools, monkeypatch):
    monkeypatch.setenv("SPACES", "Work")
    config.get_settings.cache_clear()
    spaces.reset()
    try:
        manage.create({"name": "Personal one", "schedule": FRI_5PM, "steps": [{"tool": "demo_spending"}]})
        with spaces.use("work"):
            assert store.all_routines() == []
            manage.create({"name": "Work one", "schedule": FRI_5PM, "steps": [{"tool": "demo_spending"}]})
            assert [r["name"] for r in store.all_routines()] == ["Work one"]
        assert [r["name"] for r in store.all_routines()] == ["Personal one"]
    finally:
        with spaces.use("work"):
            for r in store.all_routines():
                store.delete(r["id"])
        monkeypatch.delenv("SPACES")
        config.get_settings.cache_clear()
        spaces.reset()


# --- routes ---

def test_routes(fake_tools):
    c = TestClient(app)
    made = c.post("/api/routines", json={"name": "From the tab", "schedule": {"every": "day", "at": "07:00"},
                                         "steps": [{"tool": "demo_spending", "input": {"month": "{last_month}"}}]})
    assert made.status_code == 200, made.text
    rid = made.json()["id"]
    assert c.post("/api/routines", json={"name": "Bad", "schedule": {"every": "day"}}).status_code == 400
    listed = c.get("/api/routines").json()
    assert listed[0]["when"] == "Every day at 07:00" and len(listed[0]["upcoming"]) == 3
    assert {t["name"] for t in c.get("/api/routines/tools").json()} == {"demo_spending", "demo_broken"}
    assert "month" in c.get("/api/routines/placeholders").json()
    ran = c.post(f"/api/routines/{rid}/run").json()
    assert ran["ok"] and "Groceries" in ran["output"]
    assert c.put(f"/api/routines/{rid}", json={"enabled": False}).json()["enabled"] is False
    assert len(c.get(f"/api/routines/{rid}/runs").json()) == 1
    assert c.delete(f"/api/routines/{rid}").json() == {"ok": True}
    assert c.get(f"/api/routines/{rid}/runs").status_code == 404


def test_a_routine_step_that_changes_something_can_be_undone(monkeypatch):
    from app.core import changes
    done = []

    async def add_task(a):
        done.append(a)
        return {"id": "t1", "title": a["content"]}

    box = {"demo_add": ToolSpec("demo_add", "Add", obj_schema({"content": {"type": "string"}}), add_task, effect="write")}
    monkeypatch.setattr(tools, "toolbox", lambda: box)
    r = manage.create({"name": "Weekly review task", "schedule": FRI_5PM, "notify": False,
                       "steps": [{"tool": "demo_add", "input": {"content": "Review {week_start}"}}]})
    run = asyncio.run(runner.run(store.get(r["id"])))
    assert run["ok"] and done[0]["content"].startswith("Review 20")      # ran, not held: nobody is there to OK it
    assert changes.recent(5)[0]["tool"] == "demo_add"
