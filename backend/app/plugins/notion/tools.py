import json

from ...core import db
from ...core.errors import ConnectorError
from ...core.plugin import ToolSpec, obj_schema
from . import client
from .settings import settings

S = {"type": "string"}


async def _databases(a):
    return {label: client.schema(await client.data_source(label)) for label in settings().db_map}


async def _query(a):
    if (a.get("search") or "").strip():
        return await client.search_rows(a["database"], a["search"].strip(), a.get("limit", 25))
    return await client.query(a["database"], a.get("limit", 25))


async def _delete(a):
    page = await client.trash_page(a["page_id"])
    db.log_activity("notion", "delete", f"Moved '{page['title'] or a['page_id']}' to the Notion trash", page)
    return {"trashed": page["id"], "title": page["title"], "note": "Restorable from Notion's trash for 30 days."}


async def _add(a):
    page = await client.create_page(a["database"], a["values"], a.get("body"))
    db.log_activity("notion", "add", f"Row in {a['database']}: {json.dumps(a['values'])[:200]}", page)
    return page


async def _update(a):
    page = await client.update_page(a["database"], a["page_id"], a["values"])
    db.log_activity("notion", "update", f"Updated row in {a['database']}: {json.dumps(a['values'])[:200]}", page)
    return page


# --- before and undo (core/changes.py) ---

async def _page_before(a):
    return await client.live_page(a["page_id"])  # {title, url, properties}; None when already trashed


async def _undo_add(c):
    await client.trash_page(c["result"]["id"])
    return "Moved the new row to Notion's trash."


def _old_value(value):
    """A property as live_page reads it, back in the form notion_update takes."""
    if isinstance(value, str) and " → " in value:  # a date range
        return value.replace(" → ", "/")
    return value


async def _undo_update(c):
    before = (c.get("before") or {}).get("properties")
    if before is None:
        raise ConnectorError("There's no copy of the row from before the change, so it can't be put back")
    a = c["input"]
    names = {k.lower(): k for k in before}
    values = {names[k.lower()]: _old_value(before[names[k.lower()]]) for k in a["values"] if k.lower() in names}
    if not values:
        raise ConnectorError("None of the changed properties were in the copy from before")
    await client.update_page(a["database"], a["page_id"], values)
    return "Put back " + ", ".join(values) + "."


async def _undo_delete(c):
    page = await client.restore_page(c["input"]["page_id"])
    db.log_activity("notion", "restore", f"Took '{page['title'] or page['id']}' out of the Notion trash", page)
    return "Took it out of Notion's trash."


TOOLS = [
    ToolSpec("notion_databases", "List the Notion databases you can use, with each property's type and options.",
             obj_schema({}), _databases),
    ToolSpec("notion_query", "List rows of a Notion database (by label), most recently edited first. search "
             "finds rows whose title contains those words; use it to find an older row to change.",
             obj_schema({"database": S, "search": S, "limit": {"type": "integer"}}, ["database"]), _query),
    ToolSpec("notion_add", "Add a row to a Notion database. values maps property names to plain values: text, "
             "option names (a list for multi-select), ISO dates or 'start/end' ranges, numbers, booleans. "
             "Check notion_databases first for exact property and option names.",
             obj_schema({"database": S, "values": {"type": "object"}, "body": S}, ["database", "values"]), _add,
             effect="write", undo=_undo_add),
    ToolSpec("notion_update", "Change properties on an existing Notion row (page_id from notion_query), e.g. set a "
             "status, move a date or tick a checkbox. Name only the properties to change, with the same plain "
             "values as notion_add; null or \"\" clears one.",
             obj_schema({"database": S, "page_id": S, "values": {"type": "object"}}, ["database", "page_id", "values"]), _update,
             effect="write", before=_page_before, undo=_undo_update),
    ToolSpec("notion_delete", "Move a Notion row or page to the trash (page_id from notion_query). Only when the "
             "user asks to delete or remove it; it can be restored from Notion's trash for 30 days.",
             obj_schema({"page_id": S}, ["page_id"]), _delete, effect="delete", before=_page_before,
             undo=_undo_delete),
]
