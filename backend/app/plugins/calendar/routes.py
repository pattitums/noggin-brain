from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

from ...core import db
from ...core.config import local_today
from . import service, store

router = APIRouter()
public = APIRouter()


@router.get("/events")
async def events(days: int = 7, start: str | None = None):
    """{"events", "errors"} from Noggin's calendars and, when it's connected, Google's."""
    t0 = datetime.fromisoformat(start) if start else datetime.now(timezone.utc)
    if t0.tzinfo is None:
        t0 = t0.replace(tzinfo=timezone.utc)
    return await service.events(t0.isoformat(), (t0 + timedelta(days=days)).isoformat())


@router.get("/events/{event_id}")
async def event(event_id: str, calendar: str | None = None):
    return await service.get(event_id, calendar)


class EventIn(BaseModel):
    title: str | None = None
    start: str | None = None
    end: str | None = None
    description: str | None = None
    location: str | None = None
    quick: str | None = None  # plain words, e.g. "Dentist tomorrow 3pm"
    calendar: str | None = None  # a calendar's name or id; none: the default one
    repeat: str | None = None  # plain words ("every 2 weeks on fri until mar 1") or an RRULE; Noggin's calendars only
    remind: int | None = None  # minutes before, -1 for none; Noggin's calendars only


@router.post("/events")
async def add_event(ev: EventIn):
    if ev.quick:
        out = await service.quick_add(ev.quick, ev.calendar)
    else:
        start = ev.start or local_today().isoformat()
        out = await service.create(ev.title or "(untitled)", start, ev.end, ev.description, ev.location,
                                   ev.calendar, ev.repeat, ev.remind)
    db.log_activity("calendar", "add", f"Event '{out['title']}' at {out['start']}", out)
    return out


class EventPatch(BaseModel):
    calendar: str | None = None  # the calendar the event is on (its id or name)
    title: str | None = None
    start: str | None = None
    end: str | None = None
    description: str | None = None
    location: str | None = None
    # For events in Noggin's calendars:
    scope: str | None = None  # a repeating event: this | following | all
    to_calendar: str | None = None  # move it to another of Noggin's calendars
    repeat: str | None = None  # "none" stops it repeating
    remind: int | None = None
    default_remind: bool = False  # back to the reminder in Settings


@router.patch("/events/{event_id}")
async def edit_event(event_id: str, ev: EventPatch):
    out = await service.update(event_id, **ev.model_dump())
    db.log_activity("calendar", "edit", f"Event '{out['title']}' at {out['start']}", out)
    return out


@router.delete("/events/{event_id}")
async def remove_event(event_id: str, calendar: str | None = None, scope: str | None = None):
    out = await service.delete(event_id, calendar, scope)
    db.log_activity("calendar", "delete", f"Deleted event '{out['title']}'" if out.get("title") else
                    f"Deleted event {event_id}", {**out, "calendar": calendar})
    return {"ok": True}


# --- calendars ---

@router.get("/calendars")
async def calendars(refresh: bool = False):
    """Noggin's calendars and the configured Google ones, with the name and colour the dashboard shows."""
    return await service.calendars(refresh)


class CalendarIn(BaseModel):
    name: str
    color: str | None = None


class CalendarPatch(BaseModel):
    name: str | None = None
    color: str | None = None


@router.post("/calendars")
async def add_calendar(c: CalendarIn):
    return store.add_calendar(c.name, c.color)


@router.patch("/calendars/{calendar_id}")
async def edit_calendar(calendar_id: str, c: CalendarPatch):
    return store.edit_calendar(calendar_id, c.name, c.color)


@router.delete("/calendars/{calendar_id}")
async def remove_calendar(calendar_id: str):
    """Removes one of Noggin's calendars; its events move to the first one left."""
    return store.delete_calendar(calendar_id)


# Google sends its sign-in back here, the address OAuth clients were registered with when this plugin
# was Google Calendar. The connector finishes it, and checks the state (google_calendar/routes.py).
@public.get("/callback")
async def google_callback(request: Request):
    return RedirectResponse(f"/auth/google_calendar/callback?{request.url.query}")
