"""Capacities (API v1): search and read notes, append to the daily note, save links."""

from ...core.plugin import Chip, Job, Plugin, SetupGuide, Status, plugin_ready
from . import links, sync
from .routes import router
from .settings import settings
from .tools import TOOLS


def status() -> Status:
    return Status("ready") if settings().token else Status("needs_setup", "Set CAPACITIES_TOKEN")


async def _sync_job() -> str:
    return await sync.run()


JOBS = [Job("capacities-sync", "Copy changed Capacities objects to the local store",
            settings().sync_at, _sync_job)] if settings().sync else []


def setup_guide() -> SetupGuide:
    return SetupGuide(
        steps=[
            "In the Capacities desktop app: **Settings > Capacities API**, create a token for your space with read "
            "and write access.",
            "Paste it into CAPACITIES_TOKEN below and save.",
            "Optional: CAPACITIES_SPACE_ID is the id after app.capacities.io/ when you open the space on the web. "
            "It's read from Capacities when empty.",
        ],
        fields=["CAPACITIES_TOKEN", "CAPACITIES_SPACE_ID"],
    )

def daily_rule() -> str:
    """The daily note is the default home for loose thoughts, unless Noggin keeps notes of its own
    in a folder it can write to: then those come first and the daily note is used when asked for."""
    if plugin_ready("notes"):
        from ..notes import vault  # only when the notes plugin is on
        if vault.writable_default():
            return "Something {owner} asks to put in Capacities or in today's daily note: capacities_daily_note."
    return "Thoughts, ideas, to-dos and anything else: capacities_daily_note (the default)."


plugin = Plugin(
    id="capacities",
    name="Capacities",
    description="Search and read notes, create objects, add to them and to the daily note, save links.",
    router=router,
    tools=TOOLS,
    jobs=JOBS,
    status=status,
    context=sync.context,
    link_search=links.link_search,
    live_item=links.live_item,
    guidance=[
        "A link: capacities_save_link, with {owner}'s words as the note.",
        ("A new Capacities page or object {owner} asks for by name: capacities_create. Adding to an existing one: "
         "capacities_search, then capacities_append."),
        daily_rule,
    ],
    chips=[Chip("daily", "Daily note", "Add it to today's Capacities daily note with capacities_daily_note.",
                ["capacities_daily_note"]),
           Chip("link", "Save link", "Save the link to Capacities with capacities_save_link, with {owner}'s words "
                "as the note.", ["capacities_save_link"])],
    setup=setup_guide,
)
