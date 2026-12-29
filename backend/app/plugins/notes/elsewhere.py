"""Notes kept in other apps, shown in the Notes tab beside the notes folders so every note is in
one list with where it comes from. Today that is Capacities, while its plugin is on and set up;
without it the Notes tab shows only the folders. They are read here, never written: add to them
in their own tab or ask the brain.

Each one is a note with a path "<kind>:<id>" (a colon can't be in a folder name, so it never
clashes with "<folder>/<file>.md"), kind "capacities" and read_only true.
"""

import logging

from ...core import db
from ...core.errors import ConnectorError
from ...core.plugin import plugin_ready

log = logging.getLogger("kms.notes")
LABELS = {"capacities": "Capacities"}


def kinds() -> list[str]:
    return [k for k in LABELS if plugin_ready(k)]


def is_elsewhere(path: str) -> bool:
    return path.partition(":")[0] in LABELS and ":" in path


def counts() -> dict[str, int]:
    have = db.count_documents()
    return {k: have.get(k, 0) for k in kinds()}


async def search(q: str = "", limit: int = 20) -> list[dict]:
    """Capacities objects matching q: from the nightly copy when there is one (fast, no rate limit,
    newest first for an empty q), else Capacities' own search once q has two letters."""
    if not plugin_ready("capacities"):
        return []
    from ..capacities import client, links

    try:
        space = await links.space_id()
    except Exception:  # an outside error must not break the notes list
        space = None
    if db.count_documents().get("capacities"):
        rows = db.find_documents("capacities", q, limit)
        return [_item(r["ref"], r["title"], links.object_type(r["head"]), r["updated_at"],
                      r["url"] or links.object_url(space, r["ref"])) for r in rows]
    if len(q.strip()) < 2:
        return []
    try:
        found = await client.search(q.strip(), limit=limit)
    except ConnectorError as e:
        log.info("Capacities search for the Notes tab failed: %s", e)
        return []
    return [_item(o.get("id", ""), o.get("title") or "", "", None, links.object_url(space, o.get("id", "")))
            for o in found if o.get("id")]


def _item(ref: str, title: str, folder: str, updated: str | None, url: str | None) -> dict:
    return {"path": f"capacities:{ref}", "source": LABELS["capacities"], "kind": "capacities",
            "title": title or "Untitled", "folder": folder, "tags": [], "modified": updated or "", "url": url,
            "read_only": True}


async def read(path: str) -> dict:
    """One Capacities object as a read-only note. Falls back to the nightly copy when Capacities
    can't be reached, and says so."""
    kind, _, ref = path.partition(":")
    if kind != "capacities" or not plugin_ready("capacities"):
        raise ConnectorError(f"{LABELS.get(kind, kind)} isn't set up, so its notes can't be opened here", status=503)
    from ..capacities import client, links

    copy = db.query("SELECT title, text, url, updated_at FROM documents WHERE source = ? AND ref = ?", (kind, ref))
    offline = False
    try:
        md = await client.get_markdown(ref)
    except ConnectorError:
        if not copy:
            raise
        md, offline = copy[0]["text"], True
    body = md
    if body.startswith("Type: "):  # the nightly copy starts with the object's type
        body = body.split("\n", 1)[1].lstrip("\n") if "\n" in body else ""
    first = body.strip().split("\n", 1)[0].lstrip("# ").strip()
    title = (copy[0]["title"] if copy else "") or first or "Untitled"
    try:
        space = await links.space_id()
    except Exception:
        space = None
    return {**_item(ref, title, links.object_type(copy[0]["text"]) if copy else "",
                    copy[0]["updated_at"] if copy else None, links.object_url(space, ref)),
            "body": body, "frontmatter": {}, "backlinks": [], "outlinks": [], "offline": offline}
