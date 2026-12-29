from ...core import db
from ...core.errors import ConnectorError
from ...core.plugin import ToolSpec, obj_schema
from . import service, store

S = {"type": "string"}
I = {"type": "integer"}  # noqa: E741
SCOPE = {"type": "string", "enum": list(store.SCOPES)}


async def _list(a):
    got = await service.events(a["start"], a["end"])
    out = {"events": [{k: v for k, v in e.items() if v is not None and k not in ("color", "repeat")} for e in got["events"]]}
    return {**out, "errors": got["errors"]} if got["errors"] else out


async def _add(a):
    ev = await service.create(a["title"], a["start"], a.get("end"), a.get("description"), a.get("location"),
                              a.get("calendar"), a.get("repeat"), a.get("remind"))
    db.log_activity("calendar", "add", f"Event '{ev['title']}' at {ev['start']}", ev)
    return ev


async def _update(a):
    ev = await service.update(a["event_id"], a.get("calendar"), a.get("scope"), a.get("to_calendar"), a.get("repeat"),
                              a.get("remind"), title=a.get("title"), start=a.get("start"), end=a.get("end"),
                              description=a.get("description"), location=a.get("location"))
    db.log_activity("calendar", "edit", f"Event '{ev['title']}' at {ev['start']}", ev)
    return ev


async def _delete(a):
    out = await service.delete(a["event_id"], a.get("calendar"), a.get("scope"))
    db.log_activity("calendar", "delete", f"Deleted event {out.get('title') or a['event_id']}", a)
    return out


# --- before and undo (core/changes.py) ---

async def _event_before(a):
    if store.is_ours(a["event_id"]):
        return store.snapshot(a["event_id"])
    return await service.get(a["event_id"], a.get("calendar"))


def _rows(c) -> list[dict] | None:
    """The rows behind one of Noggin's events before the change; None for a Google event."""
    b = c.get("before")
    if not isinstance(b, dict):
        raise ConnectorError("There's no copy of the event from before the change, so it can't be put back")
    return b.get("rows")


async def _undo_add(c):
    ev = c["result"]
    await service.delete(ev["id"], ev.get("calendar"), "all" if store.is_ours(ev["id"]) else None)
    return "Deleted the event again."


async def _undo_update(c):
    b, a = c.get("before"), c["input"]
    if rows := _rows(c):
        store.restore(rows, (c.get("result") or {}).get("id"))
        return "Put the event back as it was."
    changed = lambda k: a.get(k) is not None  # noqa: E731
    await service.update(a["event_id"], b.get("calendar") or a.get("calendar"),
                         title=b["title"] if changed("title") else None,
                         start=b["start"] if changed("start") else None,
                         end=b["end"] if changed("end") else None,
                         description=(b.get("description") or "") if changed("description") else None,
                         location=(b.get("location") or "") if changed("location") else None)
    return "Put the event back as it was."


async def _undo_delete(c):
    b = c.get("before")
    if rows := _rows(c):
        store.restore(rows)
        db.log_activity("calendar", "add", f"Put back event '{b['title']}' at {b['start']}")
        return "Put the event back as it was."
    ev = await service.create(b["title"], b["start"], b["end"], b.get("description"), b.get("location"), b.get("calendar"))
    db.log_activity("calendar", "add", f"Put back event '{ev['title']}' at {ev['start']}", ev)
    return "Added the event back as a new event (guests and repeats aren't copied)."


REPEAT = ("repeat: how often, in plain words (\"every weekday\", \"every 2 weeks on mon, fri\", \"every month on the "
          "first tue\", \"every year\"), with \"until 2027-03-01\" or \"for 10 times\" if it ends. remind: minutes "
          "before, -1 for none. repeat and remind work only on Noggin's own calendars, not Google's.")

TOOLS = [
    ToolSpec("calendar_list", "List calendar events between two ISO 8601 datetimes, from Noggin's own calendars and "
             "Google Calendar if it's connected. Each event has calendar_name (e.g. Personal, Family); say which "
             "calendar when it matters. If errors is there, some events may be missing: say so.",
             obj_schema({"start": S, "end": S}, ["start", "end"]), _list),
    ToolSpec("calendar_add", "Create a calendar event. start/end are ISO datetimes (local time) or YYYY-MM-DD for "
             "all-day (end is the day after the last day). calendar: a calendar name from the context (default: the one "
             "named there). " + REPEAT,
             obj_schema({"title": S, "start": S, "end": S, "description": S, "location": S, "calendar": S, "repeat": S,
                         "remind": I}, ["title", "start", "end"]), _add, effect="write", undo=_undo_add),
    ToolSpec("calendar_update", "Change a calendar event: its title, start/end (ISO local datetimes, or YYYY-MM-DD for "
             "all-day), location or description. event_id and calendar come from calendar_list. Only the fields you "
             "pass change. For a repeating event this changes that one occurrence; for one in Noggin's calendars, "
             "scope \"following\" changes it and later ones and \"all\" the whole series. to_calendar moves it to "
             "another of Noggin's calendars. repeat \"none\" stops it repeating. " + REPEAT,
             obj_schema({"event_id": S, "calendar": S, "title": S, "start": S, "end": S, "description": S, "location": S,
                         "scope": SCOPE, "to_calendar": S, "repeat": S, "remind": I}, ["event_id", "calendar"]),
             _update, effect="write", before=_event_before, undo=_undo_update),
    ToolSpec("calendar_delete", "Delete a calendar event (event_id and calendar from calendar_list). Ask the user to "
             "confirm which event first. For a repeating event this deletes that one occurrence; for one in Noggin's "
             "calendars, scope \"following\" or \"all\" deletes more. Ask which they mean if it isn't clear.",
             obj_schema({"event_id": S, "calendar": S, "scope": SCOPE}, ["event_id", "calendar"]), _delete,
             effect="delete", before=_event_before, undo=_undo_delete),
]
