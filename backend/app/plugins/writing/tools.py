from ...core.plugin import ToolSpec, obj_schema
from . import context

S = {"type": "string"}
N = {"type": "integer"}


async def _context(a):
    return await context.gather(a["topic"], a.get("limit"))


async def _related(a):
    return await context.related(a["note"], a.get("source") or "notes", a.get("limit") or 10)


TOOLS = [
    ToolSpec("writing_context",
             "Gather what the owner has already written about a topic, across their notes (Markdown/Obsidian, "
             "Capacities, Notion) and saved memories, ranked by meaning, with an excerpt, a date and a link to "
             "cite for each. Use before helping them write about the topic.",
             obj_schema({"topic": S, "limit": N}, ["topic"]), _context),
    ToolSpec("writing_related",
             "Find the items closest in meaning to one note (a Markdown note path or name by default), and say "
             "which of them the note already links to. Use to find notes that belong together but aren't linked.",
             obj_schema({"note": S, "source": S, "limit": N}, ["note"]), _related),
]
