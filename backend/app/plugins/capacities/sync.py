"""Nightly copy of the Capacities space into the local documents table.

Each night it asks Capacities what changed since the last run and stores those
objects' Markdown. Once a week (and on the first run, or after a run that didn't
finish) it lists every object, so objects deleted in Capacities leave the local copy
and anything missed is fetched. Capacities allows about 30 object calls a minute,
so the first run of a large space takes a while (about 2 seconds per object).
"""

import logging
from datetime import datetime, timedelta, timezone

from ...core import db
from ...core import sync as core_sync
from ...core.config import local_today
from ...core.errors import ConnectorError
from . import client
from .settings import settings

log = logging.getLogger("kms.sync.capacities")
SOURCE = "capacities"
OVERLAP = timedelta(hours=1)  # re-ask a little before the last run, so edits made during it aren't missed


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _structures(raw) -> dict[str, str]:
    items = raw.get("structures", []) if isinstance(raw, dict) else raw or []
    return {s["id"]: s.get("title") or s.get("pluralName") or "" for s in items if isinstance(s, dict) and "id" in s}


def _skipped_types() -> set[str]:
    return {t.strip().lower() for t in settings().sync_skip_types.split(",") if t.strip()}


async def run(full: bool | None = None, pace: core_sync.Pace | None = None) -> str:
    """Sync once. `full` forces (True) or prevents (False) the complete listing."""
    pace = pace or core_sync.Pace(min_interval=2.1)
    st = core_sync.state(SOURCE)
    started = datetime.now(timezone.utc)
    since = st.get("since")
    if full is None:
        full = not since or st.get("full_pending", False) or local_today().weekday() == settings().sync_full_weekday
    if full:
        core_sync.save_state(SOURCE, {**st, "full_pending": True})

    types = _structures(await pace.call(client.structures))
    skip = _skipped_types()
    wanted = {sid: title for sid, title in types.items() if title.lower() not in skip}

    changed: dict[str, dict] = {}
    if since:
        start = datetime.fromisoformat(since.replace("Z", "+00:00")) - OVERLAP
        for o in await pace.call(client.list_updated, _iso(start), _iso(started)):
            changed[o["id"]] = o

    listing: dict[str, dict] | None = None
    listed_all = True  # False when a type couldn't be listed: then nothing is removed this run
    if full:
        listing = {}
        for sid in wanted:
            try:
                objects = await pace.call(client.list_by_structure, sid)
            except ConnectorError as e:
                if e.status in (401, 403):
                    raise
                log.warning("listing Capacities type %s failed: %s", types.get(sid, sid), e)
                listed_all = False
                continue
            for o in objects:
                listing[o["id"]] = o

    stamps = db.document_stamps(SOURCE)
    todo = {k: v for k, v in changed.items() if v.get("structureId") in wanted}
    for ref in st.get("retry", []):  # objects that failed last time
        todo.setdefault(ref, (listing or {}).get(ref) or changed.get(ref) or {"id": ref})
    if listing is not None:
        todo.update({k: v for k, v in listing.items() if k not in stamps})

    stored = 0
    failed: list[str] = []
    stamp = _iso(started)
    for ref, obj in todo.items():
        try:
            markdown = await pace.call(client.get_markdown, ref)
        except ConnectorError as e:
            if e.status in (401, 403):
                raise  # the token stopped working: stop now, keep the state for the next run
            log.warning("reading Capacities object %s failed: %s", ref, e)
            failed.append(ref)
            continue
        kind = types.get(obj.get("structureId"), "")
        title = obj.get("title") or markdown.strip().split("\n", 1)[0].lstrip("# ").strip()
        db.upsert_document(SOURCE, ref, title, f"Type: {kind}\n\n{markdown}" if kind else markdown, None, stamp)
        stored += 1

    removed = 0
    if listing is not None and listed_all:
        removed = db.delete_documents(SOURCE, keep_refs=listing.keys())
    total = db.count_documents().get(SOURCE, 0)
    seen = len(listing) if listing is not None else len(todo)

    new_state = {"since": stamp, "full_pending": bool(full and not listed_all), "retry": failed[:1000],
                 "last_full": stamp if full else st.get("last_full")}
    core_sync.save_state(SOURCE, new_state)
    await core_sync.index_new()
    return core_sync.summary(stored, max(0, seen - stored - len(failed)), removed, len(failed), total,
                             ("Full listing." if listed_all else "Some types couldn't be listed; "
                              "nothing removed, the full listing runs again next time.") if full else "")

def context() -> str | None:
    n = db.count_documents().get(SOURCE, 0)
    if not n:
        return None
    last = core_sync.state(SOURCE).get("since", "")[:10]
    return f"{n} Capacities objects are copied locally (synced {last}); recall searches them."
