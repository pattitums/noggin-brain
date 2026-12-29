"""Notion: view, add and update rows in the databases listed in NOTION_DATABASES."""

from ...core.plugin import Job, Plugin, SetupGuide, SetupPick, Status
from . import client, links, sync
from .routes import router
from .settings import settings
from .tools import TOOLS


def status() -> Status:
    s = settings()
    if not s.token:
        return Status("needs_setup", "Set NOTION_TOKEN")
    if not s.db_map:
        return Status("needs_setup", "List databases in NOTION_DATABASES")
    return Status("ready", ", ".join(s.db_map))


def context() -> str | None:
    labels = list(settings().db_map)
    lines = [f"Notion databases: {', '.join(labels)}."] if labels else []
    if synced := sync.context():
        lines.append(synced)
    return " ".join(lines) or None


async def _sync_job() -> str:
    return await sync.run()


JOBS = [Job("notion-sync", "Copy changed Notion pages and rows to the local store",
            settings().sync_at, _sync_job)] if settings().sync else []


def setup_guide() -> SetupGuide:
    return SetupGuide(
        steps=[
            "Open [Notion integrations](https://www.notion.so/profile/integrations) > **New integration**. "
            "Type: Internal; pick your workspace.",
            "Under Capabilities, allow Read content, Update content and Insert content.",
            "Copy the **Internal Integration Secret** into NOTION_TOKEN below and save.",
            "In Notion, open the page that holds your databases > **...** > Connections > add your integration.",
            "Press **Find databases** and tick the ones Noggin should use. Their names become the labels you "
            "use in chat and in other settings.",
        ],
        fields=["NOTION_TOKEN", "NOTION_DATABASES"],
        pick=SetupPick("NOTION_DATABASES", "Databases shared with your integration", client.shared_databases),
    )

plugin = Plugin(
    id="notion",
    name="Notion",
    description="View, add, update and delete rows in your Notion databases.",
    router=router,
    tools=TOOLS,
    jobs=JOBS,
    status=status,
    context=context,
    link_search=links.link_search,
    live_item=client.live_page,
    guidance=["Structured, trackable items (tasks, lists, records) that fit one of the Notion databases in the "
              "context: notion_add. Check notion_databases for the fields and options first if unsure.",
              "Changes to an existing Notion row (done, new status, moved date): find it with notion_query (search by title), "
              "then notion_update."],
    setup=setup_guide,
)
