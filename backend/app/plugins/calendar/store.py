"""Noggin's own calendars and events, in the space's database. No account or outside service.

Times are the event's wall-clock time ("2026-12-29T15:00", or "2026-12-29" for all day) with the
time zone it was made in, so a 9:00 event stays at 9:00 when the clocks change. `end` is exclusive,
as in Google and iCal: an all-day event on the 5th ends on the 6th.

A repeating event is one row with an RRULE (repeats.py). An occurrence you change on its own is a
second row with series_id and occurrence (when it was meant to be); one you delete is a time in the
series' `skips`. Event ids:
  noggin-12                  an event, or a whole series
  noggin-12-20261229T1500    one occurrence of a series (noggin-12-20261229 when all day)"""

import json
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from ...core import db
from ...core.config import get_settings
from ...core.errors import ConnectorError
from . import repeats

SCHEMA = """
CREATE TABLE IF NOT EXISTS calendar_calendars (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE, color TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS calendar_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    calendar_id INTEGER NOT NULL,
    title TEXT NOT NULL, description TEXT, location TEXT,
    start TEXT NOT NULL, end TEXT NOT NULL, tz TEXT NOT NULL,
    rrule TEXT, skips TEXT NOT NULL DEFAULT '[]',
    series_id INTEGER, occurrence TEXT,
    remind INTEGER,                          -- minutes before; -1 none; null: EVENTS_REMIND_BEFORE
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS calendar_events_start ON calendar_events(start);
CREATE INDEX IF NOT EXISTS calendar_events_series ON calendar_events(series_id);
"""
PREFIX = "noggin-"
SOURCE = "calendar"  # documents copy for the brain's find
COLORS = ["#0b7285", "#7048e8", "#2f9e44", "#e67700", "#c2255c", "#1c7ed6", "#5c940d", "#862e9c"]
FIRST_NAME = "Noggin"
SCOPES = ("this", "following", "all")
FIELDS = ["id", "calendar_id", "title", "description", "location", "start", "end", "tz", "rrule", "skips", "series_id",
          "occurrence", "remind", "created_at", "updated_at"]
EVENT_ID = re.compile(rf"{PREFIX}(\d+)(?:-(\d{{8}})(?:T(\d{{4}}))?)?")
_ready: set[tuple] = set()


def _db():
    """The current space's database, with the calendar tables and the first calendar made on first use."""
    key = (str(db.path()), id(db.conn()))
    if key not in _ready:
        db.conn().executescript(SCHEMA)
        db.conn().commit()
        _ready.add(key)
        if not db.query("SELECT 1 FROM calendar_calendars LIMIT 1"):
            db.execute("INSERT INTO calendar_calendars(name, color, created_at) VALUES (?,?,?)",
                       (FIRST_NAME, COLORS[0], db.now_iso()))
    return db


# ---------------------------------------------------------------- calendars

def is_ours(event_id: str | None) -> bool:
    return bool(event_id) and bool(EVENT_ID.fullmatch(event_id))


def _calendar(r: dict) -> dict:
    return {"id": f"{PREFIX}{r['id']}", "name": r["name"], "color": r["color"], "source": "noggin"}


def calendars() -> list[dict]:
    return [_calendar(r) for r in _db().query("SELECT * FROM calendar_calendars ORDER BY id")]


def find_calendar(name_or_id: str | None) -> dict | None:
    want = (name_or_id or "").strip().lower()
    return next((c for c in calendars() if want in (c["id"], c["name"].lower())), None)


def _calendar_id(name_or_id: str | None) -> int:
    c = find_calendar(name_or_id) if name_or_id else calendars()[0]
    if not c:
        raise ConnectorError(f"Noggin has no calendar called {name_or_id}", status=404)
    return int(c["id"].removeprefix(PREFIX))


def _check_calendar(name: str | None, color: str | None, but: str | None = None) -> None:
    if name is not None:
        if not name.strip():
            raise ConnectorError("A calendar needs a name", status=400)
        same = find_calendar(name)
        if same and same["id"] != but:
            raise ConnectorError(f"There's already a calendar called {same['name']}", status=409)
    if color is not None and not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
        raise ConnectorError("A colour looks like #0b7285", status=400)


def add_calendar(name: str, color: str | None = None) -> dict:
    _check_calendar(name, color)
    used = {c["color"].lower() for c in calendars()}
    color = color or next((c for c in COLORS if c not in used), COLORS[len(used) % len(COLORS)])
    _db().execute("INSERT INTO calendar_calendars(name, color, created_at) VALUES (?,?,?)",
                  (name.strip(), color, db.now_iso()))
    return find_calendar(name)


def edit_calendar(calendar_id: str, name: str | None = None, color: str | None = None) -> dict:
    n = _calendar_id(calendar_id)
    _check_calendar(name, color, but=f"{PREFIX}{n}")
    if name is not None:
        _db().execute("UPDATE calendar_calendars SET name = ? WHERE id = ?", (name.strip(), n))
    if color is not None:
        _db().execute("UPDATE calendar_calendars SET color = ? WHERE id = ?", (color, n))
    return find_calendar(f"{PREFIX}{n}")


def delete_calendar(calendar_id: str) -> dict:
    """Removes a calendar. Its events move to the first one left, so nothing is lost."""
    n = _calendar_id(calendar_id)
    left = [c for c in calendars() if c["id"] != f"{PREFIX}{n}"]
    if not left:
        raise ConnectorError("This is Noggin's only calendar, so it stays. Rename it instead.", status=409)
    cur = _db().execute("UPDATE calendar_events SET calendar_id = ? WHERE calendar_id = ?",
                        (_calendar_id(left[0]["id"]), n))
    _db().execute("DELETE FROM calendar_calendars WHERE id = ?", (n,))
    return {"moved": cur.rowcount, "to": left[0]["name"]}


# ---------------------------------------------------------------- times

def _tz() -> str:
    return get_settings().timezone


def _all_day(text: str) -> bool:
    return len(text) == 10


def _dt(text: str) -> datetime:
    """A stored time as a naive datetime (midnight for an all-day date)."""
    return datetime.fromisoformat(text)


def _text(d: datetime, all_day: bool) -> str:
    return d.date().isoformat() if all_day else d.isoformat(timespec="minutes")


def _read(value: str, tz: str) -> str:
    """A time from a caller as it's stored. A time with an offset ("…+08:00", "…Z") is turned into tz."""
    value = (value or "").strip()
    try:
        if _all_day(value):
            return date.fromisoformat(value).isoformat()
        d = datetime.fromisoformat(value)
    except ValueError:
        raise ConnectorError(f"'{value}' isn't a time like 2026-12-29T15:00 or a date like 2026-12-29", status=400)
    if d.tzinfo:
        d = d.astimezone(ZoneInfo(tz)).replace(tzinfo=None)
    return d.isoformat(timespec="minutes")


def _span(start: str, end: str | None) -> tuple[str, str]:
    """A checked start and end of the same kind. No end: an hour, or one day."""
    if end and _all_day(start) != _all_day(end):
        raise ConnectorError("Start and end must both be dates (all day) or both have a time", status=400)
    if not end:
        end = _text(_dt(start) + (timedelta(days=1) if _all_day(start) else timedelta(hours=1)), _all_day(start))
    if _all_day(start) and end == start:  # one day, given with an inclusive end
        end = _text(_dt(start) + timedelta(days=1), True)
    if end <= start:
        raise ConnectorError("An event has to end after it starts", status=400)
    return start, end


def _stamp(text: str, tz: str) -> str:
    """A stored time as clients get it: a date, or a time with the offset of the owner's time zone."""
    if _all_day(text):
        return text
    return _dt(text).replace(tzinfo=ZoneInfo(tz)).astimezone(ZoneInfo(_tz())).isoformat()


# ---------------------------------------------------------------- reading

def _row(row_id: int) -> dict:
    rows = _db().query("SELECT * FROM calendar_events WHERE id = ?", (row_id,))
    if not rows:
        raise ConnectorError("That event isn't in Noggin's calendar any more", status=404)
    return rows[0]


def _changed_ones(series_id: int) -> dict[str, dict]:
    """Occurrences of a series that were changed on their own, by when they were meant to be."""
    rows = _db().query("SELECT * FROM calendar_events WHERE series_id = ?", (series_id,))
    return {r["occurrence"]: r for r in rows}


def _at(series: dict, when: datetime) -> dict:
    """The series' row as its occurrence at `when`."""
    allday = _all_day(series["start"])
    length = _dt(series["end"]) - _dt(series["start"])
    at = _text(when, allday)
    return {**series, "start": at, "end": _text(when + length, allday), "series_id": series["id"], "occurrence": at}


def _event(r: dict, series: dict | None = None, cals: dict | None = None) -> dict:
    """What clients get. The same fields as a Google event, plus the ones only Noggin's have."""
    cals = cals or {c["id"]: c for c in calendars()}
    cal = cals.get(f"{PREFIX}{r['calendar_id']}") or calendars()[0]
    eid = f"{PREFIX}{r['series_id'] or r['id']}"
    if r["occurrence"]:
        eid += "-" + re.sub(r"[-:]", "", r["occurrence"])
    rule = (series or r)["rrule"]
    return {
        "id": eid, "calendar": cal["id"], "calendar_name": cal["name"], "color": cal["color"], "source": "noggin",
        "title": r["title"], "start": _stamp(r["start"], r["tz"]), "end": _stamp(r["end"], r["tz"]),
        "location": r["location"], "description": r["description"], "link": None,
        "recurring": bool(rule), "repeat": rule, "repeat_text": repeats.words(rule) if rule else None,
        "remind": r["remind"],
    }


def _find(event_id: str) -> tuple[dict, dict | None, str | None]:
    """(the event as it stands, its series if it repeats, the occurrence's time). An id of a whole
    series means its first occurrence."""
    m = EVENT_ID.fullmatch(event_id or "")
    if not m:
        raise ConnectorError(f"{event_id} isn't an event in Noggin's calendar", status=404)
    row = _row(int(m.group(1)))
    if not row["rrule"]:
        return row, None, None
    if m.group(2):
        at = f"{m.group(2)[:4]}-{m.group(2)[4:6]}-{m.group(2)[6:]}"
        at += f"T{m.group(3)[:2]}:{m.group(3)[2:]}" if m.group(3) else ""
        if _all_day(at) != _all_day(row["start"]) or at in json.loads(row["skips"]) \
                or not repeats.happens(row["rrule"], _dt(row["start"]), _dt(at)):
            raise ConnectorError("That event isn't in Noggin's calendar any more", status=404)
    else:
        at = row["start"]
    return _changed_ones(row["id"]).get(at) or _at(row, _dt(at)), row, at


def get(event_id: str) -> dict:
    row, series, _ = _find(event_id)
    return _event(row, series)


def _bounds(r: dict, home: ZoneInfo) -> tuple[datetime, datetime]:
    """When a row starts and ends for real. All-day events follow the owner's day, wherever they were made."""
    tz = home if _all_day(r["start"]) else ZoneInfo(r["tz"])
    return _dt(r["start"]).replace(tzinfo=tz), _dt(r["end"]).replace(tzinfo=tz)


def _rows_between(t0: datetime, t1: datetime) -> list[tuple[dict, dict | None]]:
    """(row, its series) for everything that overlaps [t0, t1), repeats spelled out."""
    home = ZoneInfo(_tz())
    pad = timedelta(days=2)  # stored times are wall-clock, so look a little wider, then check exactly
    lo, hi = (t0 - pad).date().isoformat(), (t1 + pad).date().isoformat()
    out = []
    for r in _db().query("SELECT * FROM calendar_events WHERE start < ? AND (rrule IS NOT NULL OR end > ?)", (hi, lo)):
        if r["rrule"]:
            tz = home if _all_day(r["start"]) else ZoneInfo(r["tz"])
            length = _dt(r["end"]) - _dt(r["start"])
            a, b = (t.astimezone(tz).replace(tzinfo=None) for t in (t0, t1))
            skip = set(json.loads(r["skips"])) | set(_changed_ones(r["id"]))
            out += [(o, r) for d in repeats.between(r["rrule"], _dt(r["start"]), a - length, b)
                    if (o := _at(r, d))["occurrence"] not in skip]
        else:
            out.append((r, _row(r["series_id"]) if r["series_id"] else None))
    return [(r, s) for r, s in out if (b := _bounds(r, home))[0] < t1 and b[1] > t0]


def events(t0: datetime, t1: datetime) -> list[dict]:
    cals = {c["id"]: c for c in calendars()}
    return [_event(r, s, cals) for r, s in _rows_between(t0, t1)]


def search(q: str, limit: int) -> list[dict]:
    """Events whose title or place has every word, the ones closest to today first."""
    words = q.lower().split()
    rows = [r for r in _db().query("SELECT * FROM calendar_events WHERE series_id IS NULL")
            if all(w in f"{r['title']} {r['location'] or ''}".lower() for w in words)]
    now = datetime.now(ZoneInfo(_tz())).replace(tzinfo=None)
    rows.sort(key=lambda r: timedelta() if r["rrule"] else abs(_dt(r["start"]) - now))
    return [_event(r) for r in rows[:limit]]


# ---------------------------------------------------------------- writing

def _remember(row_id: int) -> None:
    """Keeps the copy the brain's find searches in step with an event or series."""
    rows = _db().query("SELECT * FROM calendar_events WHERE id = ? AND series_id IS NULL", (row_id,))
    if not rows:
        db.delete_document(SOURCE, f"{PREFIX}{row_id}")
        return
    e = _event(rows[0])
    when = e["start"][:16].replace("T", " ") + (f", {e['repeat_text']}" if e["repeat_text"] else "")
    text = "\n".join(x for x in (e["title"], when, e["location"], e["description"]) if x)
    db.upsert_document(SOURCE, e["id"], e["title"], text, url(e["id"]), rows[0]["updated_at"])


def url(event_id: str) -> str:
    return f"/?tab=calendar&event={event_id}"


def _insert(r: dict) -> int:
    cols = [f for f in FIELDS if f in r]
    cur = _db().execute(f"INSERT INTO calendar_events({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                        tuple(r[c] for c in cols))
    return cur.lastrowid


def _save(row_id: int, changes: dict) -> None:
    changes = {**changes, "updated_at": db.now_iso()}
    _db().execute(f"UPDATE calendar_events SET {', '.join(f'{k} = ?' for k in changes)} WHERE id = ?",
                  (*changes.values(), row_id))


def _remove(row_id: int) -> None:
    _db().execute("DELETE FROM calendar_events WHERE id = ? OR series_id = ?", (row_id, row_id))


def _remind(v) -> int | None:
    if v is None:
        return None
    v = int(v)
    if v > 40320:
        raise ConnectorError("A reminder can be up to 4 weeks before", status=400)
    return max(-1, v)


def _rule_from(text: str, start: str) -> str:
    today = datetime.now(ZoneInfo(_tz())).date()
    return repeats.from_words(text, _dt(start), today)


def _aligned(rule: str, start: str, end: str) -> tuple[str, str]:
    """Moves a new series to the first day its rule allows ("every Friday", made on a Tuesday)."""
    at = repeats.first(rule, _dt(start))
    allday = _all_day(start)
    return _text(at, allday), _text(at + (_dt(end) - _dt(start)), allday)


NO_REPEAT = ("", "none", "never", "no")


def add(title: str, start: str, end: str | None = None, description: str | None = None, location: str | None = None,
        calendar: str | None = None, repeat: str | None = None, remind: int | None = None) -> dict:
    tz = _tz()
    start, end = _span(_read(start, tz), _read(end, tz) if end else None)
    rule = None
    if repeat and repeat.strip().lower() not in NO_REPEAT:
        rule = _rule_from(repeat, start)
        start, end = _aligned(rule, start, end)
    now = db.now_iso()
    row_id = _insert({"calendar_id": _calendar_id(calendar), "title": (title or "").strip() or "(untitled)",
                      "description": description or None, "location": location or None, "start": start, "end": end,
                      "tz": tz, "rrule": rule, "remind": _remind(remind), "created_at": now, "updated_at": now})
    _remember(row_id)
    return get(f"{PREFIX}{row_id}")


def _scope(scope: str | None, default: str = "this") -> str:
    scope = scope or default
    if scope not in SCOPES:
        raise ConnectorError("scope is this, following or all", status=400)
    return scope


def _new_times(row: dict, start: str | None, end: str | None) -> tuple[str, str] | None:
    """The new start and end when they really change, else None. Only a new start keeps the length."""
    if start is None and end is None:
        return None
    s = _read(start, row["tz"]) if start is not None else row["start"]
    if end is not None:
        e = _read(end, row["tz"])
    elif _all_day(s) == _all_day(row["start"]):
        e = _text(_dt(s) + (_dt(row["end"]) - _dt(row["start"])), _all_day(s))
    else:
        e = None
    s, e = _span(s, e)
    return None if (s, e) == (row["start"], row["end"]) else (s, e)


def update(event_id: str, scope: str | None = None, *, title: str | None = None, start: str | None = None,
           end: str | None = None, description: str | None = None, location: str | None = None,
           calendar: str | None = None, repeat: str | None = None, remind: int | None = None,
           default_remind: bool = False) -> dict:
    """Changes an event. Fields left as None stay; an empty description or location clears it.
    For a repeating event, `scope` says which: "this" occurrence (the default), this and the
    "following" ones, or "all". Changing `repeat` ("none" stops it) needs following or all, and
    means all when no scope is given. default_remind goes back to the reminder in Settings."""
    row, series, at = _find(event_id)
    text = {k: v for k, v in (("title", (title.strip() or "(untitled)") if title is not None else None),
                              ("description", description), ("location", location)) if v is not None}
    text = {k: v or None for k, v in text.items()}
    if calendar is not None:
        text["calendar_id"] = _calendar_id(calendar)
    if default_remind:
        text["remind"] = None
    elif remind is not None:
        text["remind"] = _remind(remind)
    times = _new_times(row, start, end)
    if repeat is not None and repeat.strip().lower() in NO_REPEAT:
        repeat = ""

    if not series:
        s, e = times or (row["start"], row["end"])
        changes = {**text, "start": s, "end": e}
        if repeat:
            changes["rrule"] = _rule_from(repeat, s)
            changes["start"], changes["end"] = _aligned(changes["rrule"], s, e)
        _save(row["id"], changes)
        _remember(row["id"])
        return get(f"{PREFIX}{row['id']}")

    if repeat is not None and repeat != "" and _rule_from(repeat, row["start"]) == series["rrule"]:
        repeat = None  # the same rule as before
    scope = _scope(scope, "all" if repeat is not None else "this")
    if scope == "this":
        if repeat is not None:
            raise ConnectorError("To change how often it repeats, change this and following events, or all of them",
                                 status=400)
        return _update_one(row, series, at, text, times)
    if scope == "following" and _dt(at) > repeats.first(series["rrule"], _dt(series["start"])):
        series = _split(series, at)
        row = _changed_ones(series["id"]).get(at) or _at(series, _dt(at))
    return _update_all(row, series, at, text, times, repeat)


def _update_one(row: dict, series: dict, at: str, text: dict, times: tuple | None) -> dict:
    new = {**text, **({"start": times[0], "end": times[1]} if times else {})}
    if row["id"] != series["id"]:  # changed on its own before
        _save(row["id"], new)
    else:
        now = db.now_iso()
        _insert({**{k: v for k, v in row.items() if k != "id"}, "rrule": None, "skips": "[]", **new,
                 "created_at": now, "updated_at": now})
    return get(_occurrence_id(series["id"], at))


def _occurrence_id(series_id: int, at: str) -> str:
    return f"{PREFIX}{series_id}-" + re.sub(r"[-:]", "", at)


def _split(series: dict, at: str) -> dict:
    """Ends a series before `at` and carries it on in a new one from there. Returns the new series."""
    before, after = repeats.split_at(series["rrule"], _dt(series["start"]), _dt(at))
    skips = json.loads(series["skips"])
    first = _at(series, _dt(at))
    now = db.now_iso()
    new_id = _insert({**{k: v for k, v in series.items() if k != "id"}, "start": first["start"], "end": first["end"],
                      "rrule": after, "skips": json.dumps([x for x in skips if x >= at]), "created_at": now,
                      "updated_at": now})
    _db().execute("UPDATE calendar_events SET series_id = ? WHERE series_id = ? AND occurrence >= ?",
                  (new_id, series["id"], at))
    _save(series["id"], {"rrule": before, "skips": json.dumps([x for x in skips if x < at])})
    _remember(series["id"])
    return _row(new_id)


def _update_all(row: dict, series: dict, at: str, text: dict, times: tuple | None, repeat: str | None) -> dict:
    """Changes a whole series, as asked on its occurrence at `at`."""
    changed = _changed_ones(series["id"])
    text = {k: v for k, v in text.items() if v != row[k]}  # what the opened one already has isn't a change
    new = dict(text)
    if repeat == "":  # one event is left: the one that was opened
        s, e = times or (row["start"], row["end"])
        one = {k: row[k] for k in ("title", "description", "location", "calendar_id", "remind")}
        _save(series["id"], {**one, **new, "start": s, "end": e, "rrule": None, "skips": "[]"})
        _db().execute("DELETE FROM calendar_events WHERE series_id = ?", (series["id"],))
        _remember(series["id"])
        return get(f"{PREFIX}{series['id']}")

    rule, move = series["rrule"], lambda x: x
    start, end = series["start"], series["end"]
    if times:
        old_day, new_day = _dt(at).date(), _dt(times[0]).date()
        days = new_day - old_day
        rule = repeats.moved(rule, old_day, new_day)
        several = repeats.parts(rule).get("FREQ") == "WEEKLY" and "," in repeats.parts(series["rrule"]).get("BYDAY", "") \
            and days.days % 7
        allday, clock = _all_day(times[0]), _dt(times[0]).time()

        def move(x: str) -> str:
            # On "every Mon and Fri", moving Friday to Saturday leaves the Mondays where they are.
            day = _dt(x).date()
            if not (several and day.weekday() != old_day.weekday()):
                day += days
            return _text(datetime.combine(day, clock), allday)
        start = move(start)
        end = _text(_dt(start) + (_dt(times[1]) - _dt(times[0])), allday)
    if repeat:
        rule = _rule_from(repeat, times[0] if times else row["start"])
    if times or repeat:
        start, end = _aligned(rule, start, end)
        new |= {"start": start, "end": end, "rrule": rule,
                "skips": json.dumps(sorted(x for s in json.loads(series["skips"])
                                           if repeats.happens(rule, _dt(start), _dt(x := move(s)))))}
    _save(series["id"], new)
    for occurrence, one in changed.items():
        there = move(occurrence)
        if not repeats.happens(rule, _dt(start), _dt(there)):
            _db().execute("DELETE FROM calendar_events WHERE id = ?", (one["id"],))
            continue
        # What was changed on this one alone stays; the rest follows the series.
        follow = {k: v for k, v in text.items() if one[k] == series[k] or one["id"] == row["id"]}
        if times and one["id"] == row["id"]:
            follow |= {"start": times[0], "end": times[1]}
        _save(one["id"], {**follow, "occurrence": there})
    _remember(series["id"])
    here = move(at)
    if repeats.happens(rule, _dt(start), _dt(here)):
        return get(_occurrence_id(series["id"], here))
    return get(f"{PREFIX}{series['id']}")


def delete(event_id: str, scope: str | None = None) -> dict:
    """Deletes an event, or for a repeating one this occurrence, this and following, or all."""
    row, series, at = _find(event_id)
    gone = {"deleted": event_id, "title": row["title"], "start": row["start"]}
    if not series:
        _remove(row["id"])
        _remember(row["id"])
        return gone
    scope = _scope(scope)
    start = _dt(series["start"])
    if scope == "following" and _dt(at) <= repeats.first(series["rrule"], start):
        scope = "all"
    if scope == "all":
        _remove(series["id"])
    elif scope == "following":
        before, _ = repeats.split_at(series["rrule"], start, _dt(at))
        _save(series["id"], {"rrule": before,
                             "skips": json.dumps([x for x in json.loads(series["skips"]) if x < at])})
        _db().execute("DELETE FROM calendar_events WHERE series_id = ? AND occurrence >= ?", (series["id"], at))
    else:
        _db().execute("DELETE FROM calendar_events WHERE series_id = ? AND occurrence = ?", (series["id"], at))
        skips = sorted({*json.loads(series["skips"]), at})
        _save(series["id"], {"skips": json.dumps(skips)})
    _remember(series["id"])
    return {**gone, "scope": scope}


# ---------------------------------------------------------------- undo of the brain's changes

def snapshot(event_id: str) -> dict:
    """An event as it is, with every row behind it, so restore() can put it back exactly."""
    row, series, _ = _find(event_id)
    sid = (series or row)["id"]
    return {**_event(row, series),
            "rows": _db().query("SELECT * FROM calendar_events WHERE id = ? OR series_id = ?", (sid, sid))}


def restore(rows: list[dict], result_id: str | None = None) -> None:
    """Puts a snapshot's rows back, and takes away a series that a "following" change split off."""
    ids = {r["id"] for r in rows if not r["series_id"]}
    if result_id and (m := EVENT_ID.fullmatch(result_id)):
        ids.add(int(m.group(1)))
    known = {c["id"] for c in calendars()}
    for i in ids:
        _remove(i)
    for r in rows:
        if f"{PREFIX}{r['calendar_id']}" not in known:  # its calendar was removed since
            r = {**r, "calendar_id": _calendar_id(None)}
        _insert(r)
    for i in ids:
        _remember(i)


# ---------------------------------------------------------------- reminders

ALL_DAY_AT = timedelta(hours=9)  # an all-day event's reminder counts back from 9:00 on its day


def due_reminders(now: datetime, default: int) -> list[tuple[dict, datetime]]:
    """(event, when it starts) for events whose reminder time has come and that aren't over yet."""
    top = _db().query("SELECT max(remind) AS m FROM calendar_events")[0]["m"] or 0
    home, out = ZoneInfo(_tz()), []
    cals = {c["id"]: c for c in calendars()}
    ahead = timedelta(minutes=max(top, default, 0)) + timedelta(minutes=1)
    for r, series in _rows_between(now - timedelta(minutes=30), now + ahead):
        allday = _all_day(r["start"])
        before = r["remind"] if r["remind"] is not None else (-1 if allday else default)
        if before < 0:
            continue
        starts = _bounds(r, home)[0]
        at = starts + (ALL_DAY_AT if allday else timedelta()) - timedelta(minutes=before)
        late = now - starts > (timedelta(days=1) if allday else timedelta(minutes=15))
        # An event made or moved after its reminder time doesn't remind you at once.
        made = datetime.fromisoformat(r["updated_at"]) - timedelta(minutes=2)
        if at <= now and not late and made <= at:
            out.append((_event(r, series, cals), starts))
    return out
