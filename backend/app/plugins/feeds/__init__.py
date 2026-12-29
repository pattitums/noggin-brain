"""Calendar subscriptions: any number of read-only iCal/ICS feeds, shown beside
your other calendars with their own names and colours."""

from datetime import datetime

from fastapi import APIRouter

from ...core.config import owner
from ...core.plugin import Plugin, SetupGuide, Status, ToolSpec, obj_schema
from . import service
from .settings import settings as feed_settings

router = APIRouter()


@router.get("/events")
async def events(days: int = 7, start: str | None = None, calendar: str | None = None):
    t0, t1 = await service.window(days, start)
    return await service.events(t0, t1, [calendar] if calendar else None)


@router.get("/feeds")
async def feeds():
    return service.feed_status()


@router.post("/refresh")
async def refresh():
    return await service.refresh()


async def _list(a):
    t0 = datetime.fromisoformat(a["start"])
    t1 = datetime.fromisoformat(a["end"])
    if t0.tzinfo is None:
        t0, t1 = (await service.window(0, a["start"]))[0], (await service.window(0, a["end"]))[0]
    return await service.events(t0, t1, [a["calendar"]] if a.get("calendar") else None)


S = {"type": "string"}
TOOLS = [
    ToolSpec("calendar_subscriptions_list",
             "List events from the user's subscribed iCal calendars (not Noggin's own calendars or Google Calendar) between two ISO datetimes. "
             "Each event names its calendar. These are read-only: add new events with calendar_add.",
             obj_schema({"start": S, "end": S, "calendar": S}, ["start", "end"]), _list),
]


def status() -> Status:
    n = len(feed_settings().feed_list)
    if not n:
        return Status("needs_setup", "Add iCal feeds as CALENDAR_FEEDS in .env")
    return Status("ready", ", ".join(f["name"] for f in feed_settings().feed_list))


def context() -> str | None:
    names = [f["name"] for f in feed_settings().feed_list]
    if not names:
        return None
    return (f"Subscribed calendars (read-only iCal feeds, separate from your other calendars): {', '.join(names)}. "
            f"When {owner()} asks what's on, check both calendar_list and calendar_subscriptions_list, "
            "and say which calendar each event is from.")


def setup_guide() -> SetupGuide:
    return SetupGuide(
        steps=[
            "Optional: add calendars you subscribe to by link (holidays, a team calendar, Outlook or iCloud shared "
            "by link). They're read-only.",
            "Copy each calendar's iCal/ICS address (Google: Settings > the calendar > Integrate calendar > "
            "**Public address in iCal format**).",
            "Add them below as Name=URL, separated by commas: Holidays=https://...,Work=webcal://...",
        ],
        fields=["CALENDAR_FEEDS"],
        optional=True,
    )

plugin = Plugin(
    id="feeds",
    name="Calendar subscriptions",
    description="Read-only iCal/ICS calendars, shown beside your other calendars with their own colours.",
    router=router,
    tools=TOOLS,
    status=status,
    context=context,
    setup=setup_guide,
)
