import asyncio
from datetime import date

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.plugins.brief import service  # noqa: F401  (this file is skipped if the plugin is removed)

DAY = date(2026, 12, 6)


@pytest.fixture(autouse=True)
def fresh_views(monkeypatch):
    monkeypatch.setattr(service, "_views", {})      # each test starts without a kept Today view


def test_today_view_has_only_the_sections_that_are_set_up(monkeypatch):
    monkeypatch.setattr(service, "plugin_ready", lambda pid: pid in ("tasks", "capacities"))

    async def tasks(day):
        return [{"id": "1", "content": "Water the plants", "overdue": False}]

    async def note(day):
        raise RuntimeError("Capacities is down")

    async def inbox(day):
        return None                                             # TASKS_INBOX_IN_TODAY=false

    monkeypatch.setitem(service.SECTIONS, "tasks", (("tasks",), tasks))
    monkeypatch.setitem(service.SECTIONS, "inbox", (("tasks",), inbox))
    monkeypatch.setitem(service.SECTIONS, "daily_note", (("capacities",), note))
    v = asyncio.run(service.today_view(DAY))
    assert v["date"] == "2026-12-06" and v["weekday"] == "Sunday"
    assert set(v["sections"]) == {"tasks", "daily_note"}       # no calendar, feeds or reminders; inbox turned off
    assert v["sections"]["tasks"]["data"][0]["content"] == "Water the plants"
    assert v["sections"]["daily_note"] == {"error": "Capacities is down"}  # one failing source doesn't hide the rest


def test_agenda_merges_every_calendar(monkeypatch):
    from app.plugins.calendar import service as calendar
    from app.plugins.feeds import service as feeds

    monkeypatch.setattr(service, "plugin_ready", lambda pid: pid in ("calendar", "feeds"))

    async def events(t0, t1):
        assert t0.startswith("2026-12-06T00:00:00+08:00")
        return {"events": [
            {"id": "g1", "title": "Dentist", "start": "2026-12-06T15:00:00+08:00", "end": "2026-12-06T16:00:00+08:00",
             "calendar_name": "Personal", "color": "#33b679", "link": "https://calendar.example/g1", "source": "google"},
            {"id": "noggin-1", "title": "Gym", "start": "2026-12-06T18:00:00+08:00", "end": "2026-12-06T19:00:00+08:00",
             "calendar_name": "Noggin", "color": "#0b7285", "link": None, "source": "noggin"}],
            "errors": [{"calendar": "Google Calendar", "error": "slow today"}]}

    async def subs(t0, t1, names=None):
        return {"events": [{"id": "h1", "title": "Made-up Day", "start": "2026-12-06", "end": "2026-12-07",
                            "calendar": "Holidays", "color": "#888"}], "errors": []}

    monkeypatch.setattr(calendar, "events", events)
    monkeypatch.setattr(feeds, "events", subs)
    agenda = asyncio.run(service.today_view(DAY))["sections"]["agenda"]["data"]
    assert [(e["title"], e["source"]) for e in agenda] == [("Made-up Day", "feed"), ("Dentist", "google"), ("Gym", "noggin")]
    data = asyncio.run(service.gather(DAY))
    assert [e.get("calendar") for e in data["events"]] == ["Holidays", "Personal", None]
    assert data["events_error"] == "Google Calendar: slow today"


def test_today_view_route():
    with TestClient(app) as c:
        r = c.get("/api/brief/view", params={"day": "2026-12-06"})
        assert r.status_code == 200 and r.json()["date"] == "2026-12-06"


def test_today_view_has_the_inbox(monkeypatch):
    monkeypatch.setattr(service, "plugin_ready", lambda pid: pid == "tasks")

    async def none(day):
        return []

    async def inbox(day):
        return [{"id": "7", "content": "Sort the receipts", "due": None, "overdue": False}]

    monkeypatch.setitem(service.SECTIONS, "tasks", (("tasks",), none))
    monkeypatch.setitem(service.SECTIONS, "inbox", (("tasks",), inbox))
    v = asyncio.run(service.today_view(DAY))
    assert v["sections"]["inbox"]["data"][0]["content"] == "Sort the receipts"


def test_today_view_reuses_its_sections_until_fresh(monkeypatch):
    monkeypatch.setattr(service, "plugin_ready", lambda pid: pid == "reminders")
    calls = []

    async def bills(day):
        calls.append(day)
        return [{"due": "2026-12-15", "unpaid": [{"name": "Rent"}]}]

    monkeypatch.setitem(service.SECTIONS, "bills", (("reminders",), bills))
    first = asyncio.run(service.today_view(DAY))
    again = asyncio.run(service.today_view(DAY))
    assert len(calls) == 1 and not first["cached"] and again["cached"]
    assert again["sections"] == first["sections"] and again["fetched_at"] == first["fetched_at"]
    asyncio.run(service.today_view(DAY, fresh=True))
    assert len(calls) == 2


def test_today_view_does_not_keep_a_failed_source(monkeypatch):
    monkeypatch.setattr(service, "plugin_ready", lambda pid: pid == "capacities")
    calls = []

    async def note(day):
        calls.append(day)
        raise RuntimeError("Capacities is down")

    monkeypatch.setitem(service.SECTIONS, "daily_note", (("capacities",), note))
    asyncio.run(service.today_view(DAY))
    asyncio.run(service.today_view(DAY))
    assert len(calls) == 2


def test_today_view_never_writes_the_brief(monkeypatch):
    monkeypatch.setattr(service, "plugin_ready", lambda pid: False)

    async def boom(*a, **k):
        raise AssertionError("the Today view must not write the brief")

    monkeypatch.setattr(service, "generate", boom)
    asyncio.run(service.today_view(DAY, fresh=True))   # would raise if it wrote the brief
