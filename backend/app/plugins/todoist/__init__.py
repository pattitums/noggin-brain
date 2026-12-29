"""Todoist as a connector for the Tasks plugin. While TASKS_STORE is todoist (or auto, with a
token here), the Tasks tab, the brain's tasks_* tools, the Today view and the brief read and
change your Todoist tasks through this plugin. Tasks > Copy into Noggin copies them into the
Noggin's own list. It also keeps a local copy of open tasks for the brain's find, and offers
Todoist tasks in the [[ link picker.

With TASKS_STORE=local, Todoist becomes a two-way connector instead: Noggin's list and Todoist
stay in step every few minutes (sync.py, TODOIST_TWO_WAY)."""

from ...core.plugin import Job, Plugin, SetupGuide, Status
from . import client, links, sync
from .routes import router
from .settings import settings


def status() -> Status:
    if not settings().token:
        return Status("needs_setup", "Set TODOIST_TOKEN")
    return Status("ready", f"New tasks go to {settings().project or 'the Inbox'}")


async def _sync_job() -> str:
    tasks = await client.tasks(None, most=2000)  # every open task; the local copy drops the rest
    return f"{len(tasks)} open tasks copied"


JOBS = [Job("todoist-sync", "Copy your open Todoist tasks to the local store", settings().sync_at, _sync_job)] \
    if settings().sync else []


def setup_guide() -> SetupGuide:
    return SetupGuide(
        steps=[
            "In Todoist (web or desktop): **Settings > Integrations > Developer**, copy your **API token**.",
            "Paste it into TODOIST_TOKEN below and save. Optional: TODOIST_PROJECT sends new tasks to that project "
            "instead of the Inbox.",
            "The Tasks tab then works on your Todoist tasks. To move to Noggin's own list later, use "
            "**Copy into Noggin** on the Tasks tab.",
        ],
        fields=["TODOIST_TOKEN", "TODOIST_PROJECT"],
    )


async def _project_choices() -> list[str]:
    return sorted((await client.projects(refresh=True)).values())


plugin = Plugin(
    id="todoist",
    name="Todoist",
    description="Keeps your tasks in Todoist, or keeps Noggin's own task list in step with Todoist both ways.",
    router=router,
    jobs=JOBS,
    brings=["tasks"],
    status=status,
    link_search=links.link_search,
    live_item=client.live_task,
    setting_choices={"TODOIST_PROJECT": _project_choices},
    setup=setup_guide,
    sync=[sync.SYNC],  # both ways with Noggin's task list while TASKS_STORE is local (TODOIST_TWO_WAY)
)
