"""Tasks: Noggin's own to-do list, with projects, labels, priorities, due dates in plain words,
repeats, deadlines and reminders. Todoist is optional: with TASKS_STORE=todoist (or auto and a
Todoist token) the same tab, tools and Today view work on your Todoist account instead."""

from ...core.plugin import Chip, Job, Plugin, SetupGuide, Status
from . import links, service, store, sync
from .routes import router
from .settings import settings
from .tools import TOOLS


def status() -> Status:
    if store.which() == "todoist":
        from ...core.plugin import plugin_ready
        if not plugin_ready("todoist"):
            return Status("needs_setup", "TASKS_STORE is todoist: set up the Todoist plugin, or set TASKS_STORE=local")
        return Status("ready", "Kept in Todoist")
    return Status("ready", "Kept in Noggin")


def context() -> str | None:
    try:
        if store.which() == "todoist":
            from ..todoist import client
            names, where = client.project_names(), "Todoist"
        else:
            names, where = store.LocalStore().project_names(), "Noggin's own task list"
    except Exception:
        return None
    default = settings().project or "Inbox"
    lists = store.list_names()
    return (f"Tasks are kept in {where}" + (f"; projects: {', '.join(names)}" if names else "")
            + f" (new tasks go to {default} unless you pass project)."
            + (f" Lists on the Tasks tab, for tasks_add_to_list: {', '.join(lists)}." if lists else ""))


def setup_guide() -> SetupGuide:
    return SetupGuide(
        steps=[
            "Tasks work as they are: they're kept in Noggin. Nothing to connect.",
            "Using Todoist? Set up the Todoist plugin and tasks stay in Todoist (TASKS_STORE auto). To move "
            "to Noggin's list, use **Copy into Noggin** on the Tasks tab, then set TASKS_STORE to local: Todoist "
            "then stays in step both ways, every few minutes (TODOIST_TWO_WAY).",
        ],
        fields=["TASKS_STORE", "TASKS_PROJECT"],
        optional=True,
    )


async def _projects() -> list[str]:
    return await store.LocalStore().projects()


plugin = Plugin(
    id="tasks",
    name="Tasks",
    description="Your to-do list: today, upcoming, projects, priorities, deadlines, repeats and reminders. "
                "Kept in Noggin, or in Todoist.",
    router=router,
    tools=TOOLS,
    jobs=[Job("tasks-reminders", "Notify tasks in Noggin's list when their time comes", "00:00", service.remind,
              every_minutes=5)],
    status=status,
    context=context,
    link_search=links.link_search,
    live_item=links.live_item,
    setting_choices={"TASKS_PROJECT": _projects},
    guidance=[
        "A to-do or task for {owner}, or \"remind me to…\" (with or without a date): tasks_add, with any date or "
        "time as due (\"tomorrow 9am\") and a must-be-done-by date as deadline. This wins over the daily note for "
        "to-dos; use calendar_add only for appointments and meetings. \"Done with…\" or \"finished…\": "
        "tasks_list, then tasks_complete. To reschedule, rename, reprioritise or move a task: tasks_list with "
        "\"search: words\", then tasks_update.",
        "Something for {owner} to buy (\"we're out of coffee\", a shopping list), or someone to chase or hear back from "
        "(\"waiting on Ana for the contract\", \"follow up with the bank\"): tasks_add_to_list with the list whose name "
        "fits, one item per thing, and for a follow-up who and what in the text and any day to check back as due. "
        "If no list fits, use tasks_add. Something already bought is an expense, not this.",
    ],
    chips=[Chip("todo", "Todo", "Add it as a task with tasks_add, with any date or time as due.", ["tasks_add"]),
           # No tools: they share one, so only the prefix says which of the two was meant.
           Chip("buy", "To buy", "Add each thing to the list of things to buy with tasks_add_to_list.", []),
           Chip("follow-up", "Follow up", "Add it to the follow-up list with tasks_add_to_list: who and what, with any "
                "day to check back as due.", [])],
    setup=setup_guide,
    homes=[sync.HOME],  # Todoist (and later others) can keep Noggin's list in step, both ways
)
