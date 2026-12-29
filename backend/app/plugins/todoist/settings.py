"""Settings for the Todoist plugin, read from TODOIST_* in .env."""


from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from ...core.spaces import per_space


class TodoistSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="TODOIST_", extra="ignore")

    token: str = Field("", json_schema_extra={"keywords": "connect sign in"})  # TODOIST_TOKEN: Settings > Integrations > Developer > API token
    project: str = ""               # TODOIST_PROJECT: project name for new tasks (empty: the Inbox)
    today_filter: str = "today | overdue"  # TODOIST_TODAY_FILTER: what "today's tasks" means
    sync: bool = True               # TODOIST_SYNC: keep a local copy of open tasks for the brain's find
    sync_at: str = "03:45"          # TODOIST_SYNC_AT: when the full copy is refreshed each day (local time)
    two_way: bool = True            # TODOIST_TWO_WAY: while tasks are kept in Noggin (TASKS_STORE=local), keep Todoist in step both ways


# Per space (core/spaces.py): another space reads its own WORK_... values.
settings = per_space(TodoistSettings)


# Plain-word help for the Settings tab (core/settings_page.py): name, what it does, example, where to get it.
EXPLAIN = {
    "token": {
        "label": "Todoist key",
        "what": "Lets Noggin read and add to your Todoist tasks.",
        "get": "In Todoist, open Settings > Integrations > Developer and copy the API token.",
    },
    "project": {
        "label": "Todoist project for new tasks",
        "what": "Which Todoist project new tasks go into. Empty puts them in the Inbox.",
        "example": "Home",
    },
    "today_filter": {
        "label": "What counts as today",
        "what": "A Todoist filter for the tasks you see as today's. The default shows tasks due today and late ones.",
        "example": "today | overdue",
        "get": "Any filter you can type in Todoist's Filters works here.",
    },
    "sync": {
        "label": "Keep a copy of Todoist",
        "what": "Keeps a copy of your open tasks in Noggin so the brain finds a task by name at once.",
    },
    "two_way": {
        "label": "Keep Todoist in step",
        "what": "While your tasks are kept in Noggin (Where your tasks live: local), changes go both ways every few "
                "minutes: what you add, change, finish or comment on in Noggin shows up in Todoist, and the other way "
                "round. If both sides change a task at once, the newer change wins and the other is listed on the "
                "Memory tab, where you can put it back.",
    },
    "sync_at": {
        "label": "Daily copy time",
        "what": "When the full copy of Todoist is refreshed each day, in your time zone.",
        "example": "03:45",
    },
}
