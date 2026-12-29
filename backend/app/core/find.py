"""The brain's find tool: local copy first, then a live check.

Sources that keep a local copy (the documents table, filled by nightly syncs and, for some,
as they are used) answer a search at once and even when the source is down. The copy can be
hours old, so the best matches are then checked against the source itself through the
owning plugin's `live_item(ref)`: items gone upstream are dropped from the answer and from
the copy, and the rest carry their current values. A check that fails or is slow leaves the
item marked unchecked rather than holding up the answer."""

import asyncio
import logging

from . import db
from .plugin import active_plugins

log = logging.getLogger("kms.find")
TIMEOUT = 6.0  # seconds for all live checks together


async def _check(plugin, ref: str) -> tuple[str, dict | None]:
    try:
        live = await plugin.live_item(ref)
    except Exception as e:  # not set up, upstream down, rate limited
        status = getattr(e, "status", None)
        if status == 404:
            return "gone", None
        return f"unchecked: {str(e)[:120]}", None
    return ("live", live) if live else ("gone", None)


async def find(q: str, source: str | None = None, limit: int = 8, check_live: bool = True) -> dict:
    plugins = active_plugins()
    sources = [source] if source else sorted(db.count_documents())
    rows: list[dict] = []
    for s in sources:
        rows += db.find_documents(s, q, limit)
    # Titles that start with the words first, then shorter titles, across sources.
    ql = " ".join(q.lower().split())
    rows.sort(key=lambda r: (not r["title"].lower().startswith(ql), ql not in r["title"].lower(), len(r["title"])))
    rows = rows[:limit]

    checks: dict[int, tuple[str, dict | None]] = {}
    todo = [r for r in rows if check_live and getattr(plugins.get(r["source"]), "live_item", None)]
    if todo:
        tasks = [asyncio.ensure_future(_check(plugins[r["source"]], r["ref"])) for r in todo]
        done, pending = await asyncio.wait(tasks, timeout=TIMEOUT)
        for t in pending:
            t.cancel()
        for r, t in zip(todo, tasks):
            checks[r["id"]] = t.result() if t in done and not t.cancelled() else ("unchecked: too slow", None)

    out, gone = [], []
    for r in rows:
        state, live = checks.get(r["id"], ("unchecked: no live check" if check_live else "not checked", None))
        if state == "gone":
            db.delete_document(r["source"], r["ref"])
            gone.append(r["title"])
            continue
        item = {"source": r["source"], "id": r["ref"], "title": r["title"], "url": r["url"],
                "copied": r["updated_at"], "status": state}
        if live:
            item["current"] = live
            item["title"] = live.get("title") or item["title"]
            item["url"] = live.get("url") or item["url"]
        else:
            item["preview"] = r["head"]
        out.append(item)
    missing = [s for s in sources if s not in plugins]
    note = ("Nothing matched in the local copy; search the source with its own tool." if not out else
            "status live = checked just now against the source; unchecked = from the local copy, which can be "
            "out of date, so read it live before changing it or quoting its values.")
    return {"results": out, "removed_as_gone": gone, "searched": [s for s in sources if s not in missing],
            "note": note}
