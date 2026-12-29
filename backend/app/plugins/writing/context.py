"""What the owner has already written on a topic, and the notes nearest to one note.

Reads the shared search (memories and documents: Capacities, Notion, Markdown notes and any other
source a plugin syncs), so it works with whichever sources are loaded."""

import asyncio
from pathlib import PurePosixPath

from ...core import db, semantic
from ...core.errors import ConnectorError
from ...core.plugin import plugin_ready
from .settings import settings

LABELS = {"notes": "Note", "capacities": "Capacities", "notion": "Notion", "todoist": "Todoist", "tasks": "Task"}


def link_for(source: str, ref: str, title: str, url: str | None) -> str:
    """How a piece of writing cites the item: [[wikilink]] for a Markdown note, else a link."""
    if source == "notes":
        return f"[[{PurePosixPath(ref).stem}]]"
    label = f"{LABELS.get(source, source.title())}: {title}"
    return f"[{label}]({url})" if url else label


def _item(d: dict, excerpt: int) -> dict:
    full = db.get_document(d["id"]) or {}
    text = (full.get("text") or d.get("snippet") or "").strip()
    return {
        "kind": "document", "source": d["source"], "ref": d["ref"], "title": d["title"], "url": d.get("url"),
        "link": link_for(d["source"], d["ref"], d["title"], d.get("url")),
        "match": d.get("match"), "score": d.get("score"), "updated_at": d.get("updated_at"),
        "excerpt": text[:excerpt] + ("…" if len(text) > excerpt else ""),
    }


async def gather(topic: str, limit: int | None = None) -> dict:
    """{"mode": semantic|keyword, "topic", "items": [...]}: documents first, then memories."""
    topic = (topic or "").strip()
    if not topic:
        raise ConnectorError("Name a topic to gather notes on", status=400)
    s = settings()
    limit = max(1, min(limit or s.context_limit, 50))
    if plugin_ready("notes"):
        from ..notes import vault  # optional: picks up notes edited in Obsidian since the last look
        await asyncio.to_thread(vault.refresh)
    r = await semantic.search(topic, limit, kinds=("document", "memory"))
    items = [_item(d, s.excerpt_chars) for d in r.get("documents", [])]
    items += [{"kind": "memory", "source": "memory", "ref": str(m["id"]), "title": m["text"][:80], "url": None,
               "link": "Noggin memory", "match": m.get("match"), "score": m.get("score"),
               "updated_at": m.get("created_at"), "excerpt": m["text"]} for m in r.get("memories", [])]
    return {"mode": r["mode"], "topic": topic, "items": items}


def _note_links(ref: str) -> set[str]:
    """Paths a Markdown note links to or is linked from, when the notes plugin is loaded."""
    if not plugin_ready("notes"):
        return set()
    from ..notes import vault
    try:
        n = vault.read(ref)
    except ConnectorError:
        return set()
    return {o["path"] for o in n.get("outlinks", []) if o.get("path")} | {b["path"] for b in n.get("backlinks", [])}


async def related(ref: str, source: str = "notes", limit: int = 10) -> dict:
    """Items closest in meaning to one item, each marked linked or not (for Markdown notes)."""
    if source == "notes" and plugin_ready("notes"):
        from ..notes import vault
        await asyncio.to_thread(vault.refresh)
        ref = await asyncio.to_thread(vault.resolve, ref) or ref
    rows = db.query("SELECT id FROM documents WHERE source = ? AND ref = ?", (source, ref))
    if not rows:
        raise ConnectorError(f"{ref} isn't in Noggin's search yet (source {source})", status=404)
    hits = await semantic.similar("document", rows[0]["id"], max(1, min(limit, 50)))
    if hits is None:
        return {"mode": "keyword", "ref": ref, "items": [],
                "note": "Search by meaning is off or still indexing, so related notes can't be found yet."}
    linked = await asyncio.to_thread(_note_links, ref) if source == "notes" else set()
    items = []
    for h in hits:
        d = db.get_document(h["id"])
        if not d:
            continue
        it = _item({**d, "score": h["score"], "match": "meaning"}, 300)
        it["linked"] = d["source"] == "notes" and d["ref"] in linked
        items.append(it)
    return {"mode": "semantic", "ref": ref, "items": items}
