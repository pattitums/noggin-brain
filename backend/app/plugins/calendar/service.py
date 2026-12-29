"""What the routes, the brain's tools, the Today view and other plugins use: Noggin's own calendars
and, when Google Calendar is connected, Google's beside them. An event or calendar id says which
side it's on ("noggin-…" is ours), so callers don't need to know."""

import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from ...core import db
from ...core.config import get_settings
from ...core.errors import ConnectorError
from ...core.plugin import active_plugins, plugin_ready
from . import quick, store
from .settings import settings

log = logging.getLogger("kms.calendar")

GOOGLE = "Google Calendar"


def _google():
    """The Google connector's client, or None while it's off or not signed in."""
    if plugin_ready("google_calendar"):
        from ..google_calendar import client
        return client
    return None


async def calendars(refresh: bool = False) -> list[dict]:
    """Every calendar you can add to: {id, name, color, source}, the default for new events marked."""
    out = store.calendars()
    if google := _google():
        out += [{**c, "source": "google"} for c in (await google.calendar_meta(refresh)).values()]
    first = default_calendar()
    return [{**c, "default": c["id"] == first} for c in out]


def default_calendar() -> str:
    """The id of the calendar new events go to when none is named."""
    want = settings().default_calendar.strip()
    google = _google()
    if want:
        if ours := store.find_calendar(want):
            return ours["id"]
        if google:
            return google.resolve_calendar(want)
    return google.resolve_calendar(None) if google else store.calendars()[0]["id"]


def names() -> list[str]:
    google = _google()
    return [c["name"] for c in store.calendars()] + (google.names() if google else [])


def _side(calendar: str | None, event_id: str | None = None):
    """(Google's client or None for Noggin's own, the calendar's id) for an event or a calendar's name or id."""
    if event_id:
        if store.is_ours(event_id):
            return None, None
        google = _google()
        if not google:
            raise ConnectorError("That event is in Google Calendar, which isn't connected", status=503)
        return google, google.resolve_calendar(calendar)
    calendar = calendar or default_calendar()
    if ours := store.find_calendar(calendar):
        return None, ours["id"]
    google = _google()
    if not google:
        raise ConnectorError(f"There's no calendar called {calendar}. You have: {', '.join(names())}", status=404)
    return google, google.resolve_calendar(calendar)


def _parse(t: str) -> datetime:
    try:
        d = datetime.fromisoformat(t)
    except ValueError:
        raise ConnectorError(f"'{t}' isn't a time like 2026-12-29T00:00", status=400)
    return d if d.tzinfo else d.replace(tzinfo=ZoneInfo(get_settings().timezone))


def _sort_key(e: dict) -> tuple:
    if len(e["start"] or "") <= 10:
        return (e["start"] or "")[:10], 0, 0.0
    d = _parse(e["start"]).astimezone(ZoneInfo(get_settings().timezone))
    return d.date().isoformat(), 1, d.timestamp()


async def events(start: str, end: str) -> dict:
    """{"events", "errors"} between two times, from every calendar. A Google problem never hides Noggin's own."""
    t0, t1 = _parse(start), _parse(end)
    out, errors = store.events(t0, t1), []
    if google := _google():
        try:
            out += [{**e, "source": "google"} for e in await google.list_events(t0.isoformat(), t1.isoformat())]
        except Exception as e:
            log.info("google calendar: %s", e)
            errors.append({"calendar": GOOGLE, "error": str(e) or e.__class__.__name__})
    elif p := active_plugins().get("google_calendar"):
        s = p.status()
        if s.state == "needs_signin":  # set up but signed out: say so, or its events would just go missing
            errors.append({"calendar": GOOGLE, "error": "Not signed in, so its events aren't shown.",
                           "action": {"label": s.action_label, "url": s.action_url}})
    return {"events": sorted(out, key=_sort_key), "errors": errors}


async def get(event_id: str, calendar: str | None = None) -> dict:
    google, cal = _side(calendar, event_id)
    return {**await google.get_event(event_id, cal), "source": "google"} if google else store.get(event_id)


def _no_google(**extras) -> None:
    asked = [k for k, v in extras.items() if v]
    if asked:
        raise ConnectorError(f"Noggin can't set {' or '.join(asked)} on an event in Google Calendar. Do it in Google "
                             "Calendar, or keep the event in one of Noggin's calendars.", status=400)


async def create(title: str, start: str, end: str | None = None, description: str | None = None,
                 location: str | None = None, calendar: str | None = None, repeat: str | None = None,
                 remind: int | None = None) -> dict:
    google, cal = _side(calendar)
    if not google:
        return store.add(title, start, end, description, location, cal, repeat, remind)
    _no_google(repeat=repeat, reminder=remind is not None)
    if not end:
        s = datetime.fromisoformat(start)
        end = (s + timedelta(days=1)).date().isoformat() if len(start) == 10 else (s + timedelta(hours=1)).isoformat()
    return {**await google.create_event(title, start, end, description, location, cal), "source": "google"}


async def quick_add(text: str, calendar: str | None = None) -> dict:
    """One line in plain words. Google reads it for a Google calendar; Noggin reads its own (quick.py)."""
    google, cal = _side(calendar)
    if google:
        return {**await google.quick_add(text, cal), "source": "google"}
    e = quick.parse(text, datetime.now(ZoneInfo(get_settings().timezone)))
    return store.add(e["title"], e["start"], e["end"], location=e["location"], calendar=cal, repeat=e["repeat"])


async def update(event_id: str, calendar: str | None = None, scope: str | None = None, to_calendar: str | None = None,
                 repeat: str | None = None, remind: int | None = None, default_remind: bool = False, **fields) -> dict:
    """Changes an event. `calendar` is the one it's on (Google needs it); `to_calendar` moves it to another
    of Noggin's. scope, repeat and reminders are for Noggin's events: see store.update."""
    google, cal = _side(calendar, event_id)
    if google:
        _no_google(repeat=repeat is not None, reminder=remind is not None, calendar=to_calendar,
                   **{"more than one occurrence": scope not in (None, "this")})
        return {**await google.update_event(event_id, cal, **fields), "source": "google"}
    return store.update(event_id, scope, calendar=to_calendar, repeat=repeat, remind=remind,
                        default_remind=default_remind, **fields)


async def delete(event_id: str, calendar: str | None = None, scope: str | None = None) -> dict:
    google, cal = _side(calendar, event_id)
    if not google:
        return store.delete(event_id, scope)
    _no_google(**{"more than one occurrence": scope not in (None, "this")})
    await google.delete_event(event_id, cal)
    return {"deleted": event_id}


# ---------------------------------------------------------------- reminders

def _soon(now: datetime, starts: datetime, allday: bool) -> str:
    days = (starts.date() - now.date()).days
    day = {0: "Today", 1: "Tomorrow"}.get(days, f"{starts:%a, %b} {starts.day}")
    if allday:
        return day
    return f"{day} at {starts:%H:%M}"


async def remind() -> str:
    """Notifies you of events in Noggin's calendars whose reminder time has come."""
    if not settings().reminders:
        return "off"
    now = datetime.now(ZoneInfo(get_settings().timezone))
    sent = 0
    for e, starts in store.due_reminders(now, settings().remind_before):
        body = " · ".join(x for x in (_soon(now, starts.astimezone(now.tzinfo), len(e["start"]) == 10), e["location"]) if x)
        if db.notify("calendar", e["title"], body, store.url(e["id"]), key=f"event:{e['id']}:{e['start']}"):
            sent += 1
    return f"{sent} reminders sent"
