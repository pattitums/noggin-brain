from ...core import db
from ...core.brain import brain
from ...core.plugin import ToolSpec, obj_schema
from . import client

S = {"type": "string"}


async def _search(a):
    return await client.search(a["query"])


async def _read(a):
    return await client.get_markdown(a["object_id"])


async def _daily(a):
    await client.append_daily_note(a["markdown"], brain.origin())  # "Capture" or "Brain"
    db.log_activity("capacities", "daily_note", a["markdown"][:300])
    return "Appended to today's daily note."


async def _link(a):
    obj = await client.save_weblink(a["url"], a.get("note"))
    db.log_activity("capacities", "weblink", f"Saved link {a['url']}", obj)
    return obj


async def _create(a):
    obj = await client.create_object(a.get("type") or "Page", a["title"], a.get("markdown", ""))
    db.log_activity("capacities", "create", f"New {a.get('type') or 'Page'} '{a['title']}'", obj)
    return obj


async def _append(a):
    await client.append_to_object(a["object_id"], a["markdown"])
    db.log_activity("capacities", "append", f"Added to {a['object_id']}: {a['markdown'][:200]}", {"id": a["object_id"]})
    return f"Added to object {a['object_id']}."


TOOLS = [
    ToolSpec("capacities_search", "Search Capacities objects by title/text. Returns ids, types and titles.",
             obj_schema({"query": S}, ["query"]), _search),
    ToolSpec("capacities_read", "Read one Capacities object as Markdown.", obj_schema({"object_id": S}, ["object_id"]), _read),
    ToolSpec("capacities_daily_note", "Append Markdown to today's Capacities daily note. Don't start it with a source label: "
             "Noggin adds one (e.g. \"Capture:\").",
             obj_schema({"markdown": S}, ["markdown"]), _daily, effect="write"),
    ToolSpec("capacities_save_link", "Save a web link to Capacities, with an optional note.",
             obj_schema({"url": S, "note": S}, ["url"]), _link, effect="write"),
    ToolSpec("capacities_create", "Create a new Capacities object (a page, or another type by name, e.g. \"Person\" or "
             "\"Book\") with a title and a Markdown body. Use it when the user asks for a new page or object in "
             "Capacities; quick thoughts still go to the daily note.",
             obj_schema({"type": S, "title": S, "markdown": S}, ["title"]), _create, effect="write"),
    ToolSpec("capacities_append", "Add Markdown to the end of an existing Capacities object (object_id from "
             "capacities_search). Nothing already there changes.",
             obj_schema({"object_id": S, "markdown": S}, ["object_id", "markdown"]), _append, effect="write"),
]
