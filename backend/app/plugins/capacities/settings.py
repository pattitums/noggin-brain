from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from ...core.spaces import per_space


class CapacitiesSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="CAPACITIES_", extra="ignore")

    token: str = Field("", json_schema_extra={"keywords": "connect sign in"})  # CAPACITIES_TOKEN: from Capacities > Settings > Capacities API; bound to one space
    # For links that open an object: the id after app.capacities.io/ in the web app's address.
    # Read from the API when empty.
    space_id: str = ""  # CAPACITIES_SPACE_ID
    # Start what Noggin adds to the daily note with where it came from ("Money: ...", "Capture: ...").
    daily_note_prefix: bool = True  # CAPACITIES_DAILY_NOTE_PREFIX
    # Nightly copy of the space into the local store, so the brain can search it offline.
    sync: bool = True  # CAPACITIES_SYNC
    sync_at: str = "03:00"  # CAPACITIES_SYNC_AT, local time
    sync_full_weekday: int = 6  # CAPACITIES_SYNC_FULL_WEEKDAY: day of the full listing, 0 = Monday ... 6 = Sunday
    sync_skip_types: str = ""  # CAPACITIES_SYNC_SKIP_TYPES: object types to leave out, e.g. "Image,File"


# Per space (core/spaces.py): another space reads its own WORK_... values.
settings = per_space(CapacitiesSettings)


# Plain-word help for the Settings tab (core/settings_page.py): name, what it does, example, where to get it.
EXPLAIN = {
    "token": {
        "label": "Capacities key",
        "what": "Lets Noggin read and add to your Capacities space. One key works for one space.",
        "get": "In the Capacities app, open Settings > Capacities API, create a token for your space and copy it.",
    },
    "space_id": {
        "label": "Capacities space id",
        "what": "Makes links open the right object in Capacities. Leave it empty and Noggin asks Capacities for it.",
        "example": "a1b2c3d4-e5f6-7890-abcd-ef1234567890",
        "get": "Open Capacities in a web browser: it's the part of the address right after app.capacities.io/.",
    },
    "daily_note_prefix": {
        "label": "Label what Noggin adds",
        "what": "Starts each line Noggin adds to your daily note with where it came from, like \"Money:\" or "
                "\"Capture:\". Turn off for plain lines.",
    },
    "sync": {
        "label": "Copy Capacities every night",
        "what": "Keeps a copy of your Capacities notes in Noggin so the brain can search them fast, even when "
                "Capacities is down. Turn off to always ask Capacities directly.",
    },
    "sync_at": {
        "label": "Nightly copy time",
        "what": "When the nightly copy of Capacities runs, in your time zone.",
        "example": "03:00",
    },
    "sync_full_weekday": {
        "label": "Day for a full copy",
        "what": "Most nights only copy what changed. On this day everything is copied again to catch anything missed. "
                "0 is Monday and 6 is Sunday.",
        "example": "6 (Sunday)",
    },
    "sync_skip_types": {
        "label": "Kinds of notes not to copy",
        "what": "Capacities object types to leave out of the nightly copy, separated by commas. Useful for pictures "
                "and files that have no text to search.",
        "example": "Image,File",
    },
}
