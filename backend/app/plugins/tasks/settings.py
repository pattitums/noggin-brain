"""Settings for the Tasks plugin, read from TASKS_* in .env."""

from pydantic_settings import BaseSettings, SettingsConfigDict

from ...core.spaces import per_space


class TasksSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="TASKS_", extra="ignore")

    store: str = "auto"         # TASKS_STORE: where tasks live: local (Noggin), todoist, or auto (Todoist when it's set up, else local)
    project: str = ""           # TASKS_PROJECT: project for new tasks in Noggin's list (empty: the Inbox)
    lists: str = "Follow up, To buy"  # TASKS_LISTS: lists with their own button on the Tasks tab, by comma (each is a project)
    in_brief: bool = True       # TASKS_IN_BRIEF: list today's tasks in the morning brief
    inbox_in_today: bool = True  # TASKS_INBOX_IN_TODAY: show the Inbox under Tasks in the Today view
    reminders: bool = True      # TASKS_REMINDERS: notify you when a task with a time is due (Noggin's list only; Todoist sends its own)
    remind_before: int = 0      # TASKS_REMIND_BEFORE: minutes before the due time to notify (0: at the time)


# Per space (core/spaces.py): another space reads its own WORK_... values.
settings = per_space(TasksSettings)


# Plain-word help for the Settings tab (core/settings_page.py): name, what it does, example, where to get it.
EXPLAIN = {
    "store": {
        "label": "Where your tasks live",
        "what": "\"local\" keeps tasks in Noggin. \"todoist\" uses your Todoist. \"auto\" uses Todoist while a Todoist "
                "key is set, otherwise Noggin. To move, use Copy into Noggin in the Tasks tab first.",
        "example": "local",
    },
    "project": {
        "label": "Project for new tasks",
        "what": "Which project new tasks go into when you don't say. Empty puts them in the Inbox.",
        "example": "Home",
    },
    "lists": {
        "label": "Your lists",
        "what": "Lists that get their own button on the Tasks tab, separated by commas. Each one is a project, so its "
                "tasks can have dates and reminders too. Say \"to buy: milk and eggs\" to the brain and it fills them. "
                "Empty hides the buttons; the tasks stay in their project.",
        "example": "Follow up, To buy, To read",
    },
    "in_brief": {
        "label": "Tasks in the morning brief",
        "what": "Lists today's tasks in the morning brief.",
    },
    "inbox_in_today": {
        "label": "Show the Inbox on Today",
        "what": "Shows tasks waiting in your Inbox under Tasks on the Today view, so you can sort them.",
    },
    "reminders": {
        "label": "Remind me of tasks",
        "what": "Sends a notification when a task with a time is due. Only for tasks kept in Noggin; Todoist sends its own.",
    },
    "remind_before": {
        "label": "Minutes of warning",
        "what": "How many minutes before a task's time to remind you. 0 reminds you right at the time.",
        "example": "15",
    },
}
