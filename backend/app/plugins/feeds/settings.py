import re

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from ...core.spaces import per_space

# Colours for subscriptions, picked in order. Noggin's own and Google's calendars have their own.
PALETTE = ["#0ca678", "#e8590c", "#ae3ec9", "#d6336c", "#f08c00", "#1098ad", "#5c940d", "#862e9c"]


def _pairs(raw: str) -> list[tuple[str, str]]:
    # Split on commas that start a new "Name=" entry, so a URL may itself contain commas.
    parts = re.split(r",\s*(?=[^,=]+=)", raw.strip()) if raw.strip() else []
    out = []
    for p in parts:
        if "=" in p:
            k, v = p.split("=", 1)
            if k.strip() and v.strip():
                out.append((k.strip(), v.strip()))
    return out


class FeedSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="CALENDAR_", extra="ignore")

    # Subscribed iCal/ICS calendars, read-only: "Name=URL,Name=URL". webcal:// works too.
    # Private calendar links work like passwords, so exports leave them out unless secrets are included.
    feeds: str = Field("", json_schema_extra={"private": True})
    # Optional colour per feed: "Holidays=#e8590c,Work=#0ca678". Others get one from PALETTE.
    feed_colors: str = ""
    # How long a fetched feed is reused before downloading it again.
    feed_refresh_minutes: int = 15

    @property
    def feed_list(self) -> list[dict]:
        colors = dict(_pairs(self.feed_colors))
        # Automatic colours skip any already chosen by hand, so no two feeds look alike.
        free = iter([c for c in PALETTE if c.lower() not in {v.lower() for v in colors.values()}] * 4)
        return [{"name": n, "url": u, "color": colors.get(n) or next(free)} for n, u in _pairs(self.feeds)]


# Per space (core/spaces.py): another space reads its own WORK_... values.
settings = per_space(FeedSettings)


# Plain-word help for the Settings tab (core/settings_page.py): name, what it does, example, where to get it.
EXPLAIN = {
    "feeds": {
        "label": "Calendars to subscribe to",
        "what": "Calendars you can see but not change, such as public holidays, a sports team or a shared work "
                "calendar. Each one is a name, =, and its web address, separated by commas.",
        "example": "Holidays=https://example.com/holidays.ics,Work=webcal://example.com/team.ics",
        "get": "Look for \"Subscribe\", \"iCal\" or \"ICS\" on the calendar's site. In Google Calendar it's the "
               "\"Secret address in iCal format\" in the calendar's settings; in Outlook, Publish a calendar.",
    },
    "feed_colors": {
        "label": "Subscription colours",
        "what": "Your own colour for a subscribed calendar, by its name. Others get a colour of their own automatically.",
        "example": "Holidays=#e8590c",
    },
    "feed_refresh_minutes": {
        "label": "How often to check subscriptions",
        "what": "Minutes before a subscribed calendar is downloaded again. Lower shows changes sooner; "
                "higher is lighter on the calendar's site.",
        "example": "15",
    },
}
