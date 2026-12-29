from pydantic_settings import BaseSettings, SettingsConfigDict

from ...core.spaces import per_space


class RoutinesSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="ROUTINES_", extra="ignore")

    tier: str = "local"           # ROUTINES_TIER: where routines that use AI start on the model ladder
    catch_up_hours: float = 12    # a run missed while the backend was off still happens if it's this late at most
    max_chars: int = 4000         # longest result kept and shown in a notification
    keep_runs: int = 30           # past runs kept per routine


# Per space (core/spaces.py): another space reads its own WORK_ROUTINES_... values.
settings = per_space(RoutinesSettings)


# Plain-word help for the Settings tab (core/settings_page.py): name, what it does, example, where to get it.
EXPLAIN = {
    "tier": {
        "label": "Model for routines",
        "what": "Which model a routine that uses AI tries first: local (cheapest), middle, or frontier (the main model). "
                "Routines that only pull data use no AI at all.",
        "example": "local",
    },
    "catch_up_hours": {
        "label": "Catch up on missed runs",
        "what": "If Noggin was off when a routine should have run, it still runs once it's back, if it's no later "
                "than this many hours. Later than that, it's skipped.",
        "example": "12",
    },
    "max_chars": {
        "label": "Longest routine result",
        "what": "Results longer than this many characters are cut short in the notification.",
        "example": "4000",
    },
    "keep_runs": {
        "label": "Past runs to keep",
        "what": "How many past results to keep for each routine.",
        "example": "30",
    },
}
