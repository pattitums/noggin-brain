"""Calendar subscriptions: read-only iCal/ICS feeds (holidays, a school or team
calendar, an Outlook or Apple calendar shared by link). Kept apart from
your own calendars: every event carries its feed's name and colour, and nothing is ever
written to a feed."""

import logging
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
import icalendar
import recurring_ical_events

from ...core.config import get_settings, local_stamp
from ...core.errors import ConnectorError
from .settings import settings

log = logging.getLogger("kms.feeds")
MAX_BYTES = 10 * 1024 * 1024
_cache: dict[str, dict] = {}  # feed URL -> {"text", "fetched", "error"} (URL, so spaces never share a name)


def _url(u: str) -> str:
    return "https://" + u[len("webcal://"):] if u.lower().startswith("webcal://") else u


def feed(name: str) -> dict:
    for f in settings().feed_list:
        if f["name"].lower() == name.lower():
            return f
    raise ConnectorError(f"No calendar subscription called {name}", status=404)


async def _fetch(f: dict, force: bool = False) -> str:
    c = _cache.get(f["url"])
    if c and not force and time.time() - c["fetched"] < settings().feed_refresh_minutes * 60:
        return c["text"]
    try:
        async with httpx.AsyncClient(timeout=30, follow_redirects=True) as client:
            r = await client.get(_url(f["url"]), headers={"Accept": "text/calendar"})
        r.raise_for_status()
        if len(r.content) > MAX_BYTES:
            raise ValueError("feed is larger than 10 MB")
        text = r.text
        icalendar.Calendar.from_ical(text)  # fail here, not later, on a non-calendar page
        _cache[f["url"]] = {"text": text, "fetched": time.time(), "error": None}
        return text
    except Exception as e:
        if c:  # keep showing the last good copy
            c["error"] = str(e)
            log.warning("feed %s: %s (using copy from %s)", f["name"], e, time.ctime(c["fetched"]))
            return c["text"]
        _cache[f["url"]] = {"text": None, "fetched": 0, "error": str(e)}
        raise ConnectorError(f"Could not load calendar subscription {f['name']}: {e}")


def _when(v, tz: ZoneInfo) -> tuple[str, bool]:
    if isinstance(v, datetime):
        v = v.replace(tzinfo=tz) if v.tzinfo is None else v.astimezone(tz)  # floating times are local
        return v.isoformat(), False
    if isinstance(v, date):
        return v.isoformat(), True
    return str(v), False


def parse_events(text: str, f: dict, start: datetime, end: datetime) -> list[dict]:
    tz = ZoneInfo(get_settings().timezone)
    cal = icalendar.Calendar.from_ical(text)
    out = []
    for ev in recurring_ical_events.of(cal, skip_bad_series=True).between(start, end):
        s, all_day = _when(ev.get("DTSTART").dt, tz)
        e = ev.get("DTEND") or ev.get("DUE")
        e_str = _when(e.dt, tz)[0] if e else s
        out.append({
            "id": f"{ev.get('UID', '')}:{s}",
            "source": "subscription", "calendar": f["name"], "color": f["color"],
            "title": str(ev.get("SUMMARY") or "(no title)"),
            "start": s, "end": e_str, "all_day": all_day,
            "location": str(ev.get("LOCATION")) if ev.get("LOCATION") else None,
            "description": str(ev.get("DESCRIPTION"))[:500] if ev.get("DESCRIPTION") else None,
            "link": str(ev.get("URL")) if ev.get("URL") else None,
            "read_only": True,
        })
    return out


def _sort_key(e: dict) -> str:
    # All-day events sort at the start of their day.
    return e["start"] if len(e["start"]) > 10 else e["start"] + "T00:00"


async def events(start: datetime, end: datetime, names: list[str] | None = None) -> dict:
    """Events from every subscription (or the named ones). One failing feed doesn't hide the rest."""
    chosen = [feed(n) for n in names] if names else settings().feed_list
    out, errors = [], []
    for f in chosen:
        try:
            out += parse_events(await _fetch(f), f, start, end)
        except Exception as e:
            errors.append({"calendar": f["name"], "error": str(e)})
    return {"events": sorted(out, key=_sort_key), "errors": errors}


async def window(days: int = 7, start: str | None = None) -> tuple[datetime, datetime]:
    tz = ZoneInfo(get_settings().timezone)
    t0 = datetime.fromisoformat(start) if start else datetime.now(tz).replace(hour=0, minute=0, second=0, microsecond=0)
    if t0.tzinfo is None:
        t0 = t0.replace(tzinfo=tz)
    return t0, t0 + timedelta(days=days)


def feed_status() -> list[dict]:
    return [{"name": f["name"], "color": f["color"],
             "fetched": local_stamp(c["fetched"]) if (c := _cache.get(f["url"])) and c["fetched"] else None,
             "error": (_cache.get(f["url"]) or {}).get("error")}
            for f in settings().feed_list]


async def refresh() -> list[dict]:
    for f in settings().feed_list:
        try:
            await _fetch(f, force=True)
        except ConnectorError:
            pass
    return feed_status()
