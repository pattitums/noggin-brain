import asyncio
from pathlib import Path

from ...core.errors import ConnectorError
from ...core.plugin import ToolSpec, obj_schema
from . import vault

S = {"type": "string"}
LIST = {"type": "array", "items": S}


# Reads run in a worker thread: a notes folder on a slow mount (iCloud, Docker on a Mac) must not hold
# up other calls. Changes stay on the event loop, one after another, so each one's undo copy is right.

async def _search(a):
    return await asyncio.to_thread(vault.search, a.get("query", ""), source=a.get("source"), folder=a.get("folder"),
                                   tag=a.get("tag"), limit=a.get("limit", 15))


async def _read(a):
    n = await asyncio.to_thread(vault.read, a["note"])
    n["frontmatter"] = {k: str(v) for k, v in n["frontmatter"].items()}
    return n


async def _create(a):
    return vault.create(a["title"], a.get("body", ""), source=a.get("source"), folder=a.get("folder"),
                        tags=a.get("tags"), properties=a.get("properties"))


async def _append(a):
    return vault.append(a["note"], a["text"], heading=a.get("heading"))


async def _edit(a):
    return vault.replace(a["note"], a["old_text"], a.get("new_text", ""), bool(a.get("replace_all")))


async def _rename(a):
    return vault.rename(a["note"], a["title"], via="the brain")


async def _undo_rename(c):
    r = c.get("result") or {}
    if not r.get("changed"):
        return "Nothing to put back."
    vault.rename(r["path"], Path(r["old_path"]).stem, fm_title=r.get("old_title"), via="an undo")
    return f"Renamed it back to {r['old_path']}."


async def _sources(a):
    return await asyncio.to_thread(lambda: {"sources": vault.source_list(), "folders": vault.folders()})


# --- before and undo (core/changes.py) ---

async def _note_before(a):
    return vault.snapshot(a["note"])


async def _undo_create(c):
    vault.remove(c["result"]["path"], c["result"]["version"])
    return "Deleted the new note."


async def _undo_change(c):
    b, r = c.get("before"), c.get("result") or {}
    if not b or not r.get("version"):
        raise ConnectorError("There's no copy of the note from before the change, so it can't be put back")
    try:
        vault.save(b["path"], b["text"], r["version"], via="an undo")
    except ConnectorError as e:
        if e.status == 409:
            raise ConnectorError(f"{b['path']} changed after the brain's edit, so it wasn't put back; "
                                 "undo it by hand", status=409)
        raise
    return "Put the note back as it was."


TOOLS = [
    ToolSpec("notes_sources", "List the user's Markdown notes folders (Obsidian vaults and the like) and the folders inside them.",
             obj_schema({}), _sources),
    ToolSpec("notes_search",
             "Full-text search the user's Markdown/Obsidian notes. Empty query lists the most recently edited. "
             "Filter by source (notes folder name), folder inside it, or tag. Returns paths, titles, tags and snippets.",
             obj_schema({"query": S, "source": S, "folder": S, "tag": S, "limit": {"type": "integer"}}), _search),
    ToolSpec("notes_read",
             "Read one note by path (\"Podcast/Episodes/Ep 12.md\") or by name as in a [[wikilink]]. "
             "Returns frontmatter, body, tags, outgoing links and backlinks.",
             obj_schema({"note": S}, ["note"]), _read),
    ToolSpec("notes_create",
             "Create a new Markdown note (never overwrites). Write Obsidian-style Markdown; link other notes with [[Name]]. "
             "source picks the notes folder (default from settings); folder is a subfolder inside it.",
             obj_schema({"title": S, "body": S, "source": S, "folder": S, "tags": LIST,
                         "properties": {"type": "object", "description": "Extra frontmatter properties"}}, ["title"]), _create,
             effect="write", undo=_undo_create),
    ToolSpec("notes_append",
             "Add text to the end of an existing note, optionally under a new ## heading. Nothing above is changed.",
             obj_schema({"note": S, "text": S, "heading": S}, ["note", "text"]), _append,
             effect="write", before=_note_before, undo=_undo_change),
    ToolSpec("notes_edit",
             "Change text inside an existing note: old_text is copied exactly from notes_read and must appear once "
             "(add surrounding words if needed); new_text replaces it, empty deletes it. Use it to fix, rewrite, "
             "tick a checkbox (\"- [ ] x\" to \"- [x] x\") or change a property line.",
             obj_schema({"note": S, "old_text": S, "new_text": S, "replace_all": {"type": "boolean"}},
                        ["note", "old_text"]), _edit, effect="write", before=_note_before, undo=_undo_change),
    ToolSpec("notes_rename",
             "Give a note a new title: renames its file in the same folder, sets a title property if it has one, "
             "and changes [[links]] to it in the same notes folder so they keep working.",
             obj_schema({"note": S, "title": S}, ["note", "title"]), _rename, effect="write", undo=_undo_rename),
]
