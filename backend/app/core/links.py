"""Links between sources: one search across every plugin that can be linked to.

A plugin offers link targets with `link_search(q, limit)`, an async function that
returns items like {"title", "url", "subtitle", "wikilink", "scope"}, and optionally "kind" and
"label" when one plugin holds items of different kinds (notes: Noggin or Obsidian); label then
replaces the plugin's name in the picker, and the dashboard shows the kind's icon and colour. The dashboard's
[[ picker calls GET /api/links?q= and inserts the chosen item as a Markdown link:
[[wikilink]] when the note being written is in the same `scope` (an Obsidian vault
only resolves its own wikilinks), else [title](url).
"""

import asyncio
import logging

from fastapi import APIRouter

from .plugin import active_plugins

log = logging.getLogger("kms.links")
router = APIRouter(prefix="/api/links")
TIMEOUT = 6.0  # seconds; a slow source is left out of this search, not waited for


def _clean(item: dict, plugin) -> dict | None:
    title = " ".join(str(item.get("title") or "").split())
    if not title or not (item.get("url") or item.get("wikilink")):
        return None
    return {"source": plugin.id, "source_name": item.get("label") or plugin.name, "kind": item.get("kind") or None,
            "title": title,
            "subtitle": item.get("subtitle") or "", "url": item.get("url") or None,
            "wikilink": item.get("wikilink") or None, "scope": item.get("scope") or None}


async def _one(plugin, q: str, limit: int) -> tuple[list[dict], str | None]:
    try:
        items = await asyncio.wait_for(plugin.link_search(q, limit), TIMEOUT)
    except TimeoutError:
        return [], f"{plugin.name} took too long"
    except Exception as e:  # not set up, upstream down: the other sources still answer
        log.info("link search in %s failed: %s", plugin.id, e)
        return [], f"{plugin.name}: {e}"
    return [c for c in (_clean(i, plugin) for i in items or []) if c][:limit], None


def linkable() -> list:
    out = []
    for p in active_plugins().values():
        if not p.link_search:
            continue
        try:
            if p.status().state == "ready":
                out.append(p)
        except Exception:
            continue
    return out


async def search(q: str, limit: int = 20, per_source: int = 6, source: str | None = None) -> dict:
    """Results from every linkable source, taken in turns so each source's best
    matches come first, plus a list of sources that couldn't answer."""
    plugins = [p for p in linkable() if not source or p.id == source]
    answers = await asyncio.gather(*(_one(p, q.strip(), per_source) for p in plugins))
    lists = [items for items, _ in answers]
    merged: list[dict] = []
    for i in range(max((len(x) for x in lists), default=0)):
        merged += [x[i] for x in lists if i < len(x)]
    return {"results": merged[:limit],
            "sources": [{"id": p.id, "name": p.name} for p in plugins],
            "errors": [err for _, err in answers if err]}


@router.get("")
async def links(q: str = "", limit: int = 20, source: str | None = None):
    return await search(q, limit=max(1, min(limit, 50)), source=source)
