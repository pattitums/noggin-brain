"""Noggin's own calendar: events, repeats, reminders, calendars, quick add, and Google beside it."""

import asyncio
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from app.core import db
from app.core.errors import ConnectorError
from app.main import app
from app.plugins.calendar import quick, repeats, service, store, tools

MANILA = ZoneInfo("Asia/Manila")
TUE = datetime(2026, 12, 29, 12, 30)  # "now" in the tests that read plain words


def run(coro):
    return asyncio.run(coro)


def tool(name):
    return next(t for t in tools.TOOLS if t.name == name)


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    """An empty calendar, no Google, default settings."""
    for table in ("calendar_events", "calendar_calendars"):
        store._db().execute(f"DELETE FROM {table}")
    db.execute("DELETE FROM notifications")
    store._ready.clear()
    monkeypatch.setattr(service, "_google", lambda: None)
    service.settings.cache_clear()
    yield
    service.settings.cache_clear()


def starts(a, b, what=None):
    """When events start between two days, as 'MM-DD HH:MM' (or 'MM-DD' when all day)."""
    t0, t1 = (datetime.fromisoformat(x).replace(tzinfo=MANILA) for x in (a, b))
    return sorted(e["start"][5:16].replace("T", " ") for e in store.events(t0, t1) if not what or e["title"] == what)


def one(start, end, title):
    t0, t1 = (datetime.fromisoformat(x).replace(tzinfo=MANILA) for x in (start, end))
    return next(e for e in store.events(t0, t1) if e["title"] == title)


# ---------------------------------------------------------------- one-off events

def test_add_edit_and_delete_without_any_account():
    with TestClient(app) as c:
        made = c.post("/api/calendar/events", json={"title": "Dentist", "start": "2027-01-04T15:00",
                                                    "end": "2027-01-04T16:00", "location": "Makati"}).json()
        assert made["start"] == "2027-01-04T15:00:00+08:00" and made["calendar_name"] == "Noggin"
        assert not made["recurring"] and made["source"] == "noggin"
        got = c.get("/api/calendar/events", params={"start": "2027-01-04T00:00:00+08:00", "days": 1}).json()
        assert [e["id"] for e in got["events"]] == [made["id"]] and got["errors"] == []
        moved = c.patch(f"/api/calendar/events/{made['id']}", json={"start": "2027-01-05T10:00", "location": ""}).json()
        assert moved["end"] == "2027-01-05T11:00:00+08:00" and moved["location"] is None and moved["title"] == "Dentist"
        assert c.get(f"/api/calendar/events/{made['id']}").json()["start"] == moved["start"]
        assert c.delete(f"/api/calendar/events/{made['id']}").json() == {"ok": True}
        assert c.get(f"/api/calendar/events/{made['id']}").status_code == 404
        assert c.post("/api/calendar/events", json={"title": "x", "start": "soon"}).status_code == 400


def test_all_day_and_times_from_elsewhere():
    store.add("Trip", "2027-01-08", "2027-01-11")
    assert starts("2027-01-10", "2027-01-11") == ["01-08"]  # still on, on its last day
    assert starts("2027-01-11", "2027-01-12") == []          # the end is exclusive
    e = store.add("Call", "2027-01-04T02:00:00Z", "2027-01-04T03:00:00Z")
    assert e["start"] == "2027-01-04T10:00:00+08:00"
    e = store.update(e["id"], start="2027-01-04")  # to all day
    assert (e["start"], e["end"]) == ("2027-01-04", "2027-01-05")
    with pytest.raises(ConnectorError):
        store.add("Backwards", "2027-01-04T10:00", "2027-01-04T09:00")


# ---------------------------------------------------------------- repeats

@pytest.mark.parametrize("text, rule", [
    ("every day", "FREQ=DAILY"),
    ("every weekday", "FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR"),
    ("weekly", "FREQ=WEEKLY;BYDAY=TU"),
    ("every other friday until mar 1", "FREQ=WEEKLY;INTERVAL=2;BYDAY=FR;UNTIL=20270301"),
    ("every 3 weeks on mon and fri for 10 times", "FREQ=WEEKLY;INTERVAL=3;BYDAY=MO,FR;COUNT=10"),
    ("every month", "FREQ=MONTHLY;BYMONTHDAY=29"),
    ("every month on the first tue", "FREQ=MONTHLY;BYDAY=1TU"),
    ("every last fri of the month", "FREQ=MONTHLY;BYDAY=-1FR"),
    ("every month on the last day", "FREQ=MONTHLY;BYMONTHDAY=-1"),
    ("every 2 months on 15", "FREQ=MONTHLY;INTERVAL=2;BYMONTHDAY=15"),
    ("every year", "FREQ=YEARLY"),
    ("every dec 25", "FREQ=YEARLY;BYMONTH=12;BYMONTHDAY=25"),
    ("RRULE:FREQ=WEEKLY;BYDAY=TU;UNTIL=20270105T160000Z", "FREQ=WEEKLY;BYDAY=TU;UNTIL=20270105T160000"),
])
def test_repeats_in_words_and_back(text, rule):
    got = repeats.from_words(text, TUE, TUE.date())
    assert got == rule
    if "T16" not in rule:
        assert repeats.from_words(repeats.words(got), TUE, TUE.date()) == got


@pytest.mark.parametrize("text", ["sometimes", "every blue moon", "FREQ=SECONDLY", "FREQ=DAILY;UNTIL=soon",
                                  "FREQ=YEARLY;BYMONTH=2;BYMONTHDAY=30", "every day until 2020-01-01"])
def test_repeats_that_cannot_be_used_say_so(text):
    with pytest.raises(ConnectorError):
        repeats.from_words(text, TUE, TUE.date())


def test_a_series_starts_on_a_day_its_rule_allows():
    e = store.add("Yoga", "2026-12-29T18:00", "2026-12-29T19:00", repeat="every mon, thu")
    assert e["start"].startswith("2026-12-31T18:00") and e["repeat_text"] == "every mon, thu"
    assert starts("2026-12-28", "2027-01-08") == ["01-04 18:00", "01-07 18:00", "12-31 18:00"]


def test_change_or_delete_one_occurrence():
    store.add("Class", "2027-01-04T09:00", "2027-01-04T10:00", repeat="every week")
    e = one("2027-01-11", "2027-01-12", "Class")
    moved = store.update(e["id"], title="Class (moved)", start="2027-01-12T11:00")
    assert moved["id"] == e["id"] and moved["end"].startswith("2027-01-12T12:00")
    store.delete(one("2027-01-18", "2027-01-19", "Class")["id"])
    assert starts("2027-01-01", "2027-02-01") == ["01-04 09:00", "01-12 11:00", "01-25 09:00"]
    # Changing the changed one again, then deleting it, leaves the series alone.
    store.update(e["id"], location="Room 2")
    assert store.get(e["id"])["title"] == "Class (moved)"
    store.delete(e["id"])
    assert starts("2027-01-01", "2027-02-01") == ["01-04 09:00", "01-25 09:00"]
    with pytest.raises(ConnectorError):
        store.get(e["id"])


def test_change_this_and_following():
    store.add("Class", "2027-01-04T09:00", "2027-01-04T10:00", repeat="every week for 5 times")
    late = one("2027-01-25", "2027-01-26", "Class")
    store.update(late["id"], title="Exam")  # this one only
    e = one("2027-01-18", "2027-01-19", "Class")
    new = store.update(e["id"], "following", start="2027-01-19T10:30", end="2027-01-19T12:00")
    assert new["repeat_text"] == "every tue for 3 times"
    assert starts("2027-01-01", "2027-03-01") == ["01-04 09:00", "01-11 09:00", "01-19 10:30", "01-25 09:00", "02-02 10:30"]
    store.delete(one("2027-01-25", "2027-01-26", "Exam")["id"], "following")
    assert starts("2027-01-01", "2027-03-01") == ["01-04 09:00", "01-11 09:00", "01-19 10:30"]


def test_change_all_keeps_what_was_changed_on_its_own():
    store.add("Class", "2027-01-04T09:00", "2027-01-04T10:00", location="Room 1", repeat="every week")
    store.update(one("2027-01-11", "2027-01-12", "Class")["id"], title="Quiz")
    store.delete(one("2027-01-18", "2027-01-19", "Class")["id"])
    e = one("2027-01-25", "2027-01-26", "Class")
    # The form sends the times back even when only the place changed: nothing moves.
    out = store.update(e["id"], "all", title="Class", start=e["start"], end=e["end"], location="Room 9")
    assert out["id"] == e["id"]
    assert one("2027-01-11", "2027-01-12", "Quiz")["location"] == "Room 9"
    assert starts("2027-01-01", "2027-02-01") == ["01-04 09:00", "01-11 09:00", "01-25 09:00"]
    # Moving them all a day later moves the whole series, and the deleted one stays deleted.
    out = store.update(e["id"], "all", start="2027-01-26T08:00")
    assert out["repeat_text"] == "every tue"
    assert starts("2027-01-01", "2027-02-01", "Class") == ["01-05 08:00", "01-26 08:00"]


def test_moving_one_day_of_a_two_day_rule():
    store.add("Gym", "2027-01-04T18:00", "2027-01-04T19:00", repeat="every mon, fri")
    out = store.update(one("2027-01-08", "2027-01-09", "Gym")["id"], "all", start="2027-01-09T18:00")
    assert out["repeat_text"] == "every mon, sat" and out["start"].startswith("2027-01-09")
    assert starts("2027-01-01", "2027-01-17") == ["01-04 18:00", "01-09 18:00", "01-11 18:00", "01-16 18:00"]


def test_change_or_stop_the_repeat():
    store.add("Walk", "2027-01-04T07:00", "2027-01-04T08:00", repeat="every week")
    e = one("2027-01-11", "2027-01-12", "Walk")
    with pytest.raises(ConnectorError):
        store.update(e["id"], "this", repeat="every day")
    store.update(e["id"], "following", repeat="every day until 2027-01-13")
    assert starts("2027-01-01", "2027-02-01") == ["01-04 07:00", "01-11 07:00", "01-12 07:00", "01-13 07:00"]
    stopped = store.update(one("2027-01-12", "2027-01-13", "Walk")["id"], repeat="none")
    assert not stopped["recurring"]
    assert starts("2027-01-01", "2027-02-01") == ["01-04 07:00", "01-12 07:00"]
    again = store.update(stopped["id"], repeat="every weekday")
    assert again["recurring"] and len(starts("2027-01-11", "2027-01-18")) == 4


def test_a_series_keeps_its_clock_time_when_clocks_change(monkeypatch):
    from app.core.config import get_settings
    monkeypatch.setattr(get_settings(), "timezone", "Europe/Berlin")
    store.add("Standup", "2027-03-26T09:00", "2027-03-26T09:15", repeat="every day for 4 times")
    berlin = ZoneInfo("Europe/Berlin")
    got = store.events(datetime(2027, 3, 26, tzinfo=berlin), datetime(2027, 4, 1, tzinfo=berlin))
    assert [e["start"] for e in got] == ["2027-03-26T09:00:00+01:00", "2027-03-27T09:00:00+01:00",
                                         "2027-03-28T09:00:00+02:00", "2027-03-29T09:00:00+02:00"]


# ---------------------------------------------------------------- calendars

def test_several_calendars():
    with TestClient(app) as c:
        fam = c.post("/api/calendar/calendars", json={"name": "Family"}).json()
        assert c.post("/api/calendar/calendars", json={"name": "family"}).status_code == 409
        c.patch(f"/api/calendar/calendars/{fam['id']}", json={"name": "Home", "color": "#c2255c"})
        made = c.post("/api/calendar/events", json={"title": "Party", "start": "2027-01-09", "calendar": "home"}).json()
        assert (made["calendar_name"], made["color"], made["end"]) == ("Home", "#c2255c", "2027-01-10")
        cals = c.get("/api/calendar/calendars").json()
        assert [(x["name"], x["source"], x["default"]) for x in cals] == [("Noggin", "noggin", True), ("Home", "noggin", False)]
        assert c.delete(f"/api/calendar/calendars/{fam['id']}").json() == {"moved": 1, "to": "Noggin"}
        assert c.get(f"/api/calendar/events/{made['id']}").json()["calendar_name"] == "Noggin"
        assert c.delete(f"/api/calendar/calendars/{cals[0]['id']}").status_code == 409  # the last one stays


# ---------------------------------------------------------------- quick add

@pytest.mark.parametrize("line, want", [
    ("Dentist Fri 3pm", ("Dentist", "2027-01-01T15:00", "2027-01-01T16:00", None, None)),
    ("Lunch with Ana Friday 12pm to 1:30pm at Cafe Luna", ("Lunch with Ana", "2027-01-01T12:00", "2027-01-01T13:30", "Cafe Luna", None)),
    ("Lunch with Tom tomorrow noon", ("Lunch with Tom", "2026-12-30T12:00", "2026-12-30T13:00", None, None)),
    ("Standup every weekday 9:15am for 15 minutes",
     ("Standup", "2026-12-29T09:15", "2026-12-29T09:30", None, "FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR")),
    ("Trip Jan 3 - 6", ("Trip", "2027-01-03", "2027-01-07", None, None)),
    ("Meeting in rooms 2-3 on jan 5 14:00-15:00", ("Meeting in rooms 2-3", "2027-01-05T14:00", "2027-01-05T15:00", None, None)),
    ("call mum 9am", ("call mum", "2026-12-30T09:00", "2026-12-30T10:00", None, None)),  # 9 has passed today
    ("Flight tomorrow 11pm-2am", ("Flight", "2026-12-30T23:00", "2026-12-31T02:00", None, None)),
])
def test_quick_add_reads_plain_words(line, want):
    got = quick.parse(line, TUE)
    assert (got["title"], got["start"], got["end"], got["location"], got["repeat"]) == want


def test_quick_add_needs_a_date_or_time():
    with TestClient(app) as c:
        r = c.post("/api/calendar/events", json={"quick": "buy a hat"})
        assert r.status_code == 400 and "date or time" in r.json()["error"]
        r = c.post("/api/calendar/events", json={"quick": "Dentist tomorrow 3pm"}).json()
        assert r["title"] == "Dentist" and r["source"] == "noggin"


# ---------------------------------------------------------------- reminders

def test_reminders_once_and_on_time():
    now = datetime.now(MANILA).replace(second=0, microsecond=0)
    soon = now + timedelta(minutes=5)
    e = store.add("Call the bank", soon.isoformat(), location="Desk")
    store.add("Quiet", soon.isoformat(), remind=-1)
    store.add("Much later", (now + timedelta(hours=3)).isoformat())
    store.add("Early bird", (now + timedelta(hours=2)).isoformat(), remind=130)
    assert run(service.remind()) == "0 reminders sent"  # just made, after their reminder time
    store._db().execute("UPDATE calendar_events SET updated_at = '2026-01-01T00:00:00+00:00'")
    assert run(service.remind()) == "2 reminders sent"
    assert run(service.remind()) == "0 reminders sent"
    notes = {n["title"]: n for n in db.list_notifications()}
    assert set(notes) == {"Call the bank", "Early bird"}
    assert notes["Call the bank"]["url"] == f"/?tab=calendar&event={e['id']}" and "Desk" in notes["Call the bank"]["body"]


def test_all_day_reminders_only_when_asked():
    day = date(2027, 1, 10)
    store.add("Holiday", day.isoformat())
    store.add("Birthday", day.isoformat(), remind=1440, repeat="every year")
    store._db().execute("UPDATE calendar_events SET updated_at = '2026-01-01T00:00:00+00:00'")
    at = lambda d, h: datetime(2027, 1, d, h, 1, tzinfo=MANILA)  # noqa: E731
    assert [e["title"] for e, _ in store.due_reminders(at(9, 9), 10)] == ["Birthday"]
    assert store.due_reminders(at(9, 8), 10) == []


# ---------------------------------------------------------------- the brain's tools

def test_undo_puts_a_series_back_exactly():
    run(tool("calendar_add").handler({"title": "Class", "start": "2027-01-04T09:00", "end": "2027-01-04T10:00",
                                      "repeat": "every week"}))
    store.update(one("2027-01-11", "2027-01-12", "Class")["id"], title="Quiz")
    before_rows = store._db().query("SELECT * FROM calendar_events ORDER BY id")
    target = one("2027-01-18", "2027-01-19", "Class")["id"]
    for name, args in (("calendar_update", {"scope": "following", "start": "2027-01-19T10:00"}),
                       ("calendar_update", {"scope": "all", "repeat": "none"}),
                       ("calendar_delete", {"scope": "all"}), ("calendar_delete", {})):
        a = {"event_id": target, "calendar": "Noggin", **args}
        t = tool(name)
        before = run(t.before(a))
        result = run(t.handler(a))
        assert store._db().query("SELECT * FROM calendar_events ORDER BY id") != before_rows
        run(t.undo({"input": a, "before": before, "result": result}))
        assert store._db().query("SELECT * FROM calendar_events ORDER BY id") == before_rows
    made = run(tool("calendar_add").handler({"title": "Oops", "start": "2027-01-04T09:00", "end": "2027-01-04T10:00",
                                             "repeat": "every day"}))
    run(tool("calendar_add").undo({"input": {}, "before": None, "result": made}))
    assert store._db().query("SELECT * FROM calendar_events ORDER BY id") == before_rows


def test_events_are_found_and_linked():
    from app.plugins.calendar import links
    e = store.add("Piano recital", "2027-01-09T16:00", location="School hall")
    assert db.search_documents("recital", source="calendar")[0]["ref"] == e["id"]
    assert run(links.link_search("piano", 5))[0]["url"] == f"/?tab=calendar&event={e['id']}"
    store.delete(e["id"])
    assert run(links.live_item(e["id"])) is None and not db.search_documents("recital", source="calendar")


# ---------------------------------------------------------------- Google beside it

class FakeGoogle:
    def __init__(self, fail=False):
        self.fail, self.calls = fail, []

    def names(self):
        return ["Personal"]

    def resolve_calendar(self, name):
        return "primary" if name in (None, "Personal", "primary") else name

    async def calendar_meta(self, refresh=False):
        return {"primary": {"id": "primary", "name": "Personal", "color": "#33b679"}}

    async def list_events(self, t0, t1):
        if self.fail:
            raise RuntimeError("Google is down")
        return [{"id": "g1", "calendar": "primary", "calendar_name": "Personal", "title": "From Google",
                 "start": "2027-01-04T08:00:00+08:00", "end": "2027-01-04T09:00:00+08:00"}]

    async def create_event(self, *a):
        self.calls.append(("create", a))
        return {"id": "g2", "title": a[0], "start": a[1], "calendar": a[5]}

    async def update_event(self, *a, **k):
        self.calls.append(("update", a, k))
        return {"id": a[0], "title": "x", "start": "2027-01-04"}


def test_google_shows_beside_noggin_and_keeps_new_events(monkeypatch):
    google = FakeGoogle()
    monkeypatch.setattr(service, "_google", lambda: google)
    store.add("Mine", "2027-01-04T07:00")
    got = run(service.events("2027-01-04T00:00", "2027-01-05T00:00"))
    assert [(e["title"], e["source"]) for e in got["events"]] == [("Mine", "noggin"), ("From Google", "google")]
    assert [(c["name"], c["default"]) for c in run(service.calendars())] == [("Noggin", False), ("Personal", True)]
    # As before Noggin had its own calendar, a connected Google gets new events unless you say otherwise.
    run(service.create("Lunch", "2027-01-04T12:00", "2027-01-04T13:00"))
    assert google.calls[-1] == ("create", ("Lunch", "2027-01-04T12:00", "2027-01-04T13:00", None, None, "primary"))
    assert run(service.create("Gym", "2027-01-04T18:00", calendar="Noggin", repeat="every day"))["source"] == "noggin"
    monkeypatch.setenv("EVENTS_DEFAULT_CALENDAR", "noggin")
    service.settings.cache_clear()
    assert run(service.create("Walk", "2027-01-04T19:00"))["source"] == "noggin"
    run(service.update("g1", "Personal", title="Renamed"))
    assert google.calls[-1] == ("update", ("g1", "primary"), {"title": "Renamed"})
    for bad in ({"repeat": "every day"}, {"scope": "all"}, {"remind": 5}):
        with pytest.raises(ConnectorError):
            run(service.update("g1", "Personal", **bad))


def test_a_google_problem_never_hides_noggins_events(monkeypatch):
    monkeypatch.setattr(service, "_google", lambda: FakeGoogle(fail=True))
    store.add("Mine", "2027-01-04T07:00")
    got = run(service.events("2027-01-04T00:00", "2027-01-05T00:00"))
    assert [e["title"] for e in got["events"]] == ["Mine"]
    assert got["errors"] == [{"calendar": "Google Calendar", "error": "Google is down"}]


def test_without_google_a_google_event_says_so():
    with pytest.raises(ConnectorError, match="isn't connected"):
        run(service.delete("abc123", "primary"))
