from pydantic_settings import BaseSettings, SettingsConfigDict

from ...core.spaces import per_space


class BriefSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="BRIEF_", extra="ignore")

    at: str = "07:30"               # BRIEF_AT: when to write it (local)
    to_capacities: bool = True      # append it to the Capacities daily note
    use_llm: bool = True            # let the brain write it; falls back to a plain list
    view_cache_seconds: int = 300   # how long the Today view reuses its agenda, tasks, bills and note; 0 = always fetch


# Per space (core/spaces.py): another space reads its own WORK_... values.
settings = per_space(BriefSettings)


# Plain-word help for the Settings tab (core/settings_page.py): name, what it does, example, where to get it.
EXPLAIN = {
    "at": {
        "label": "Morning brief time",
        "what": "When the brief of your day (events, tasks, bills) is written, in your time zone.",
        "example": "07:30",
    },
    "to_capacities": {
        "label": "Put the brief in Capacities",
        "what": "Adds the brief to today's daily note in Capacities. Turn off if you only want it in the dashboard.",
    },
    "use_llm": {
        "label": "Let the AI write the brief",
        "what": "The brain writes the brief as a short, friendly summary. Turn off for a plain list, which costs nothing.",
    },
    "view_cache_seconds": {
        "label": "How long Today keeps its data",
        "what": "Seconds the Today view reuses your agenda, tasks, bills and daily note before loading them again, so "
                "it opens at once. Lower shows changes sooner; 0 always loads fresh. The Refresh button loads at any time.",
        "example": "300 (5 minutes)",
    },
}
