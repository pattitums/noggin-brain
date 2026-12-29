"""Writing: help for writing from your own notes. Gathers what you've already written on a topic,
finds related notes, and runs writing steps (mine, interview, shape, draft, sharpen, ship) for the
Writing Support plugin in Obsidian. The steps never supply opinions or stories: gaps stay visible."""

from ...core import semantic
from ...core.plugin import Plugin, Status
from .routes import router
from .tools import TOOLS


def status() -> Status:
    if not semantic.enabled():
        return Status("ready", "Search by meaning is off, so topics match by words only")
    return Status("ready")


plugin = Plugin(
    id="writing",
    name="Writing",
    description="Help for writing from your own notes: what you've written on a topic, related notes, and writing steps for Obsidian.",
    router=router,              # mounted at /api/writing/
    tools=TOOLS,
    status=status,
)
