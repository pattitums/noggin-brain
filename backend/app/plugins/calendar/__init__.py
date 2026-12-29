"""Calendar: Noggin's own calendars, with repeating events and reminders. Nothing to connect.

Google Calendar (the google_calendar plugin) and subscribed iCal calendars (feeds) are optional and
show beside them on the same tab. The brain's calendar_* tools work on Noggin's and Google's alike."""

from ...core.plugin import Chip, Job, Plugin, SetupGuide, Status
from . import links, service, store
from .routes import public, router
from .settings import settings
from .tools import TOOLS


def status() -> Status:
    return Status("ready", ", ".join(c["name"] for c in store.calendars()))


def context() -> str | None:
    try:
        ours = [c["name"] for c in store.calendars()]
        google = [n for n in service.names() if n not in ours]
        first = service.default_calendar()
        found = store.find_calendar(first)
        default = found["name"] if found else google[0] if google and not settings().default_calendar.strip() \
            else settings().default_calendar
    except Exception:
        return None
    return (f"Calendars kept in Noggin: {', '.join(ours)}."
            + (f" Google calendars: {', '.join(google)}." if google else "")
            + f" New events go to {default} unless you pass calendar to calendar_add.")


def setup_guide() -> SetupGuide:
    return SetupGuide(
        steps=[
            "The calendar works as it is: your events are kept in Noggin. Nothing to connect.",
            "Using Google Calendar? Set up the Google Calendar plugin and both show on the Calendar tab. New events "
            "then go to Google unless you pick a calendar here or in the form.",
        ],
        fields=["EVENTS_DEFAULT_CALENDAR", "EVENTS_REMIND_BEFORE"],
        optional=True,
    )


async def _calendar_choices() -> list[str]:
    return service.names()


plugin = Plugin(
    id="calendar",
    name="Calendar",
    description="Your calendars, kept in Noggin: day, week and month views, repeating events and reminders. "
                "Google Calendar and subscribed calendars can show beside them.",
    router=router,
    public_router=public,
    tools=TOOLS,
    jobs=[Job("calendar-reminders", "Notify you before events in Noggin's calendars", "00:00", service.remind,
              every_minutes=1)],
    status=status,
    context=context,
    link_search=links.link_search,
    live_item=links.live_item,
    setting_choices={"EVENTS_DEFAULT_CALENDAR": _calendar_choices},
    guidance=["Something with a date or time (appointment, meeting, deadline), or that happens regularly (a class, a "
              "birthday): calendar_add, with repeat if it comes back."],
    chips=[Chip("event", "Event", "Add it to the calendar with calendar_add.", ["calendar_add"])],
    setup=setup_guide,
)
