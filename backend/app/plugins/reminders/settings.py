from pydantic_settings import BaseSettings, SettingsConfigDict

from ...core.spaces import per_space


class ReminderSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="REMINDERS_", extra="ignore")

    at: str = "09:00"          # REMINDERS_AT: daily check time (local)
    lead_days: int = 2         # remind this many days before the due date, and on the day
    overdue_days: int = 3      # keep nudging this many days after, while still unpaid
    calendar_events: bool = False  # also put an all-day "Bills due" event on the calendar


# Per space (core/spaces.py): another space reads its own WORK_... values.
settings = per_space(ReminderSettings)


# Plain-word help for the Settings tab (core/settings_page.py): name, what it does, example, where to get it.
EXPLAIN = {
    "at": {
        "label": "Reminder time",
        "what": "When Noggin checks for unpaid bills each day, in your time zone.",
        "example": "09:00",
    },
    "lead_days": {
        "label": "Days of warning",
        "what": "How many days before a bill is due to start reminding you. You're reminded on the day too.",
        "example": "2",
    },
    "overdue_days": {
        "label": "Days to keep reminding",
        "what": "How many days after the due date to keep reminding you while a bill is still unpaid.",
        "example": "3",
    },
    "calendar_events": {
        "label": "Put due bills on the calendar",
        "what": "Also adds an all-day \"Bills due\" event to your Google Calendar.",
    },
}
