from pydantic_settings import BaseSettings, SettingsConfigDict

from ...core.spaces import per_space


class EventSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="EVENTS_", extra="ignore")

    # The calendar new events go to when none is picked. Empty: your first Google calendar when
    # Google Calendar is connected, otherwise Noggin's first calendar.
    default_calendar: str = ""
    # Notify before events in Noggin's calendars (Google sends its own for events kept there).
    reminders: bool = True
    # Minutes before an event with a time, unless the event has its own reminder.
    remind_before: int = 10


# Per space (core/spaces.py): another space reads its own WORK_... values.
settings = per_space(EventSettings)


# Plain-word help for the Settings tab (core/settings_page.py): name, what it does, example, where to get it.
EXPLAIN = {
    "default_calendar": {
        "label": "Calendar for new events",
        "what": "Where a new event goes when you don't pick a calendar. Leave it empty to use your first Google "
                "calendar if Google Calendar is connected, or Noggin's own calendar if it isn't.",
        "example": "Noggin",
    },
    "reminders": {
        "label": "Event reminders",
        "what": "Notify you before events kept in Noggin. Google sends its own reminders for events in Google Calendar.",
        "example": "true",
    },
    "remind_before": {
        "label": "Minutes before an event",
        "what": "How early the reminder comes. Each event can have its own instead. All-day events only remind you "
                "if you set a reminder on them.",
        "example": "10",
    },
}
