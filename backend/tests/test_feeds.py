import asyncio
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from app.plugins.feeds import service
from app.plugins.feeds import settings as feed_settings

TZ = ZoneInfo("Asia/Manila")
ICS = """BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//test//EN
BEGIN:VEVENT
UID:standup@x
SUMMARY:Team standup
DTSTART:20261207T013000Z
DTEND:20261207T014500Z
RRULE:FREQ=WEEKLY;BYDAY=MO,WE
END:VEVENT
BEGIN:VEVENT
UID:holiday@x
SUMMARY:Feast of the Immaculate Conception
DTSTART;VALUE=DATE:20261208
DTEND;VALUE=DATE:20261209
END:VEVENT
BEGIN:VEVENT
UID:floating@x
SUMMARY:Lunch
DTSTART:20261209T120000
DTEND:20261209T130000
LOCATION:Makati
END:VEVENT
END:VCALENDAR
"""


@pytest.fixture
def feeds(monkeypatch):
    monkeypatch.setenv("CALENDAR_FEEDS", "Work=webcal://example.com/a.ics?x=1,2,Holidays=https://example.com/h.ics")
    monkeypatch.setenv("CALENDAR_FEED_COLORS", "Holidays=#e8590c")
    feed_settings.settings.cache_clear()
    service._cache.clear()
    yield
    feed_settings.settings.cache_clear()
    service._cache.clear()


def test_feed_list_names_urls_and_colours(feeds):
    fl = feed_settings.settings().feed_list
    assert [(f["name"], f["url"]) for f in fl] == [("Work", "webcal://example.com/a.ics?x=1,2"),
                                                   ("Holidays", "https://example.com/h.ics")]
    assert fl[0]["color"] == feed_settings.PALETTE[0] and fl[1]["color"] == "#e8590c"
    assert service._url(fl[0]["url"]) == "https://example.com/a.ics?x=1,2"


def test_auto_colours_skip_hand_picked(monkeypatch):
    monkeypatch.setenv("CALENDAR_FEEDS", "A=https://a/a.ics,B=https://b/b.ics")
    monkeypatch.setenv("CALENDAR_FEED_COLORS", "A=" + feed_settings.PALETTE[1])
    feed_settings.settings.cache_clear()
    fl = feed_settings.settings().feed_list
    feed_settings.settings.cache_clear()
    assert fl[0]["color"] == feed_settings.PALETTE[1] and fl[1]["color"] == feed_settings.PALETTE[0]


def test_parse_expands_repeats_and_keeps_source(feeds):
    f = feed_settings.settings().feed_list[0]
    evs = service.parse_events(ICS, f, datetime(2026, 12, 7, tzinfo=TZ), datetime(2026, 12, 14, tzinfo=TZ))
    titles = [(e["title"], e["start"]) for e in evs]
    assert ("Team standup", "2026-12-07T09:30:00+08:00") in titles
    assert ("Team standup", "2026-12-09T09:30:00+08:00") in titles
    assert ("Feast of the Immaculate Conception", "2026-12-08") in titles
    lunch = next(e for e in evs if e["title"] == "Lunch")
    assert lunch["start"] == "2026-12-09T12:00:00+08:00" and lunch["location"] == "Makati"
    assert all(e["calendar"] == "Work" and e["source"] == "subscription" and e["read_only"] for e in evs)


def test_one_broken_feed_does_not_hide_others(feeds, monkeypatch):
    async def fake_fetch(f, force=False):
        if f["name"] == "Holidays":
            raise service.ConnectorError("boom")
        return ICS
    monkeypatch.setattr(service, "_fetch", fake_fetch)
    out = asyncio.run(service.events(datetime(2026, 12, 7, tzinfo=TZ), datetime(2026, 12, 8, tzinfo=TZ)))
    assert [e["title"] for e in out["events"]] == ["Team standup"]
    assert out["errors"] == [{"calendar": "Holidays", "error": "boom"}]
