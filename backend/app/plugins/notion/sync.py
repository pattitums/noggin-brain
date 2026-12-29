"""Nightly copy of Notion into the local documents table.

It lists the rows of your databases (with their properties) and, unless
NOTION_SYNC_PAGES is off, every other page shared with the integration. Only pages
edited since the last copy are fetched again, as Markdown. Pages that are gone from
Notion (or no longer shared) leave the local copy, but only after a listing that
finished, so a failed call never wipes anything.
"""

import logging

from ...core import db
from ...core import sync as core_sync
from ...core.errors import ConnectorError
from . import client
from .settings import settings

log = logging.getLogger("kms.sync.notion")
SOURCE = "notion"


def _labels() -> dict[str, str]:
    s = settings()
    wanted = [x.strip() for x in s.sync_databases.split(",") if x.strip()]
    return {k: v for k, v in s.db_map.items() if not wanted or k in wanted}


def _fmt(value) -> str:
    if isinstance(value, list):
        return ", ".join(str(v) for v in value if v not in (None, ""))
    if isinstance(value, bool):
        return "yes" if value else "no"
    return "" if value is None else str(value)


def row_text(label: str, title_prop: str | None, properties: dict) -> str:
    """Database name and the row's filled-in properties, one per line."""
    lines = [f"Database: {label}"]
    for name, value in properties.items():
        text = _fmt(value)
        if name != title_prop and text:
            lines.append(f"{name}: {text}")
    return "\n".join(lines)


async def run(pace: core_sync.Pace | None = None) -> str:
    s = settings()
    pace = pace or core_sync.Pace(min_interval=0.4)  # Notion allows about 3 requests a second
    pages: dict[str, dict] = {}
    complete = True
    notes: list[str] = []

    for label in _labels():
        try:
            ds = await pace.call(client.data_source, label)
            rows = await pace.call(client.query, label, limit=s.sync_max_rows)
        except ConnectorError as e:
            if e.status == 401:
                raise
            complete = False
            notes.append(f"{label} failed ({e.status})")
            continue
        if len(rows) >= s.sync_max_rows:
            complete = False  # there may be more rows than we listed
            notes.append(f"{label} has over {s.sync_max_rows} rows")
        title_prop = next((n for n, p in ds.get("properties", {}).items() if p.get("type") == "title"), None)
        for row in rows:
            pages[row["id"]] = {"title": str(row["properties"].get(title_prop) or "") if title_prop else "",
                                "url": row.get("url"), "last_edited": row.get("last_edited"),
                                "head": row_text(label, title_prop, row["properties"])}

    if s.sync_pages:
        try:
            found, done = await pace.call(client.search_pages)
        except ConnectorError as e:
            if e.status == 401:
                raise
            found, done = [], False
            notes.append(f"listing other pages failed ({e.status})")
        complete = complete and done
        for p in found:
            pages.setdefault(p["id"], {**p, "head": ""})

    stamps = db.document_stamps(SOURCE)
    stored, failed = 0, 0
    for ref, p in pages.items():
        if ref in stamps and stamps[ref] == p.get("last_edited"):
            continue
        body = ""
        if s.sync_bodies:
            try:
                body = await pace.call(client.page_markdown, ref)
            except ConnectorError as e:
                if e.status == 401:
                    raise
                log.warning("reading Notion page %s failed: %s", ref, e)
                failed += 1
                continue
        text = "\n\n".join(x for x in (p["head"], body.strip()) if x)
        db.upsert_document(SOURCE, ref, p["title"], text, p.get("url"), p.get("last_edited"))
        stored += 1

    removed = db.delete_documents(SOURCE, keep_refs=pages.keys()) if complete else 0
    core_sync.save_state(SOURCE, {"since": core_sync.utc_now(), "complete": complete})
    await core_sync.index_new()
    extra = "; ".join(notes) + (". Nothing removed: the listing was incomplete." if not complete else "")
    return core_sync.summary(stored, len(pages) - stored - failed, removed, failed,
                             db.count_documents().get(SOURCE, 0), extra.strip("; "))


def context() -> str | None:
    n = db.count_documents().get(SOURCE, 0)
    if not n:
        return None
    last = core_sync.state(SOURCE).get("since", "")[:10]
    return f"{n} Notion pages and rows are copied locally (synced {last}); recall searches them."
