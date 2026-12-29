from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from ...core.spaces import per_space


class GoogleCalendarSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="GOOGLE_", extra="ignore")

    client_id: str = Field("", json_schema_extra={"keywords": "google sign in calendar connect oauth"})  # from Google Cloud > APIs & Services > Credentials (an OAuth client); see docs/setup.md
    client_secret: str = Field("", json_schema_extra={"keywords": "google sign in calendar connect oauth"})  # shown beside the client id; then sign in from the status line
    # GOOGLE_CALENDAR_IDS: comma-separated calendar ids, each optionally named:
    # "Personal=primary,Family=abc123@group.calendar.google.com". Unnamed ones use
    # the calendar's own name in Google.
    calendar_ids: str = "primary"
    # Optional colours: "Family=#d6336c". Otherwise the calendar's colour in Google is used.
    calendar_colors: str = ""

    @property
    def aliases(self) -> dict[str, str]:
        """calendar id -> name given in .env (empty when none)."""
        out = {}
        for part in self.calendar_ids.split(","):
            part = part.strip()
            if not part:
                continue
            name, sep, cid = part.rpartition("=")
            out[cid.strip()] = name.strip() if sep else ""
        return out

    @property
    def calendars(self) -> list[str]:
        return list(self.aliases)

    @property
    def colors(self) -> dict[str, str]:
        return {k.strip(): v.strip() for k, _, v in (p.partition("=") for p in self.calendar_colors.split(",")) if v.strip()}


# Per space (core/spaces.py): another space reads its own WORK_... values.
settings = per_space(GoogleCalendarSettings)


# Plain-word help for the Settings tab (core/settings_page.py): name, what it does, example, where to get it.
EXPLAIN = {
    "client_id": {
        "label": "Google sign-in id",
        "what": "Together with the Google sign-in secret, lets Noggin ask Google for your calendar. "
                "After saving both, press Sign in next to Google Calendar in the status line.",
        "example": "1234567890-abc123.apps.googleusercontent.com",
        "get": "In Google Cloud Console, make a project, turn on the Google Calendar API, then go to APIs & Services > "
               "Credentials > Create credentials > OAuth client ID (Web application). docs/setup.md has every step.",
    },
    "client_secret": {
        "label": "Google sign-in secret",
        "what": "The secret that goes with the Google sign-in id.",
        "example": "GOCSPX-…",
        "get": "Shown next to the client id when you create it in Google Cloud Console > APIs & Services > Credentials.",
    },
    "calendar_ids": {
        "label": "Which calendars to show",
        "what": "\"primary\" is your main Google calendar. Add others to see them too, each with a name if you like "
                "(name=id), separated by commas.",
        "example": "Personal=primary,Family=abc123@group.calendar.google.com",
        "get": "In Google Calendar on the web, open a calendar's Settings and copy the Calendar ID under Integrate calendar.",
    },
    "calendar_colors": {
        "label": "Calendar colours",
        "what": "Your own colour for a calendar, by its name. Calendars you leave out keep their colour from Google.",
        "example": "Family=#d6336c,Work=#1098ad",
    },
}
