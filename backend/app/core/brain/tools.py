"""The brain's toolbox: core memory tools plus every enabled plugin's tools."""

import json

from .. import changes, db, find, semantic, spaces
from ..config import personalize
from ..errors import ConnectorError
from ..plugin import ToolSpec, all_tools, obj_schema
from .providers.base import Tool

S = {"type": "string"}


async def _remember(a: dict):
    from .brain import origin  # here, not at the top: brain imports this module
    who = origin()
    return db.add_memory(a["text"], a.get("kind", "fact"), source="chat" if who == "Brain" else who.lower())


async def _forget(c: dict):
    memory = c.get("result") or {}
    db.delete_memory(int(memory["id"]))
    return "Forgot it again."


KINDS = ["fact", "preference", "person", "project", "event"]


def _memory(a: dict) -> dict:
    try:
        m = db.get_memory(int(a["id"]))
    except (KeyError, TypeError, ValueError):
        m = None
    if not m:
        raise ConnectorError("No memory with that id; the ids are in \"Things you remember\" or from recall.",
                             status=404)
    return m


async def _memory_before(a: dict):
    return _memory(a)


async def _memory_update_before(a: dict):
    # "was" rather than "text", so the change is listed by the memory's new text.
    m = _memory(a)
    return {"id": m["id"], "was": m["text"], "kind": m["kind"]}


async def _memory_update(a: dict):
    _memory(a)
    kind = a.get("kind") if a.get("kind") in KINDS else None
    return db.update_memory(int(a["id"]), a.get("text"), kind)


async def _memory_update_undo(c: dict):
    old = c.get("before") or {}
    if not db.update_memory(int(old["id"]), old["was"], old["kind"]):
        raise ConnectorError("That memory has been forgotten since, so there is nothing to put back.")
    return "Put the memory back as it was."


async def _memory_forget(a: dict):
    m = _memory(a)
    db.delete_memory(m["id"])
    return {"forgot": m["id"], "text": m["text"]}


async def _memory_forget_undo(c: dict):
    old = c.get("before") or {}
    db.add_memory(old["text"], old.get("kind") or "fact", old.get("source"), old.get("ref"),
                  memory_id=old.get("id"), created_at=old.get("created_at"))
    return "Remembered it again."


async def _recall(a: dict):
    return await semantic.search(a["query"], limit=8)


async def _find(a: dict):
    return await find.find(a.get("query", ""), source=a.get("source") or None, limit=int(a.get("limit") or 8),
                           check_live=a.get("check_live", True) is not False)


CORE_TOOLS = [
    ToolSpec("remember", "Save a durable fact, preference or note about the user so you can use it in later "
             "conversations. Use for things the user tells you that will still matter next week.",
             obj_schema({"text": S, "kind": {
                 "type": "string", "enum": ["fact", "preference", "person", "project", "event"],
                 "description": "person: someone the user knows and who they are (\"Ana is my accountant\"). "
                                "preference: what the user likes or wants done a certain way. "
                                "project: something the user is working on. event: something dated that happened "
                                "or will happen. fact: anything else (the default)."}}, ["text"]),
             _remember, effect="write", undo=_forget),
    ToolSpec("memory_update", "Correct a saved memory: new text, or a new kind. id is the number in \"Things you "
             "remember\" or from recall. Use it when {owner} says a memory is wrong or out of date, instead of "
             "saving a second one.",
             obj_schema({"id": {"type": "integer"}, "text": S, "kind": {"type": "string", "enum": KINDS}}, ["id"]),
             _memory_update, effect="write", before=_memory_update_before, undo=_memory_update_undo),
    ToolSpec("memory_forget", "Forget a saved memory (id as for memory_update), when {owner} says it's wrong "
             "and shouldn't be kept at all.",
             obj_schema({"id": {"type": "integer"}}, ["id"]),
             _memory_forget, effect="delete", before=_memory_before, undo=_memory_forget_undo),
    ToolSpec("recall", "Search saved memories, the log of everything added through the app, and synced documents "
             "(notes and pages from connected sources). Matches by meaning when semantic search is set up, so "
             "describe what you're looking for in plain words; otherwise it matches the words themselves.",
             obj_schema({"query": S}, ["query"]), _recall),
    ToolSpec("find", "Find a page, row, task or object by name to read or change it. Searches the local copy of "
             "the synced sources first (fast, works when a source is offline), then checks the best matches live "
             "against the source: each result has source, id (use it with that source's tools), title, url and "
             "status (live = confirmed just now, with current values; unchecked = only the local copy). Items "
             "deleted or completed upstream are left out. source limits it to one source (e.g. notion).",
             obj_schema({"query": S, "source": S, "limit": {"type": "integer"},
                         "check_live": {"type": "boolean", "description": "false skips the live check"}}, ["query"]),
             _find),
]


def toolbox() -> dict[str, ToolSpec]:
    """The current space's tools; other_space too when there are several spaces."""
    from .spaces_tool import OTHER_SPACE  # here: it imports this module
    extra = [OTHER_SPACE] if spaces.several() else []
    return {t.name: t for t in CORE_TOOLS + changes.TOOLS + extra + all_tools()}


def definitions(box: dict[str, ToolSpec]) -> list[Tool]:
    return [Tool(t.name, personalize(t.description), t.input_schema) for t in box.values()]


def executor(box: dict[str, ToolSpec]):
    async def execute(name: str, args: dict) -> str:
        if name not in box:
            raise ValueError(f"Unknown tool {name}")
        result = await changes.call(box[name], args)  # records a change for undo, or holds it for an OK
        if isinstance(result, changes.Held):
            return result
        return result if isinstance(result, str) else json.dumps(result, default=str)[:20000]
    return execute
