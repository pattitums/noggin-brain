"""Two-way sync between built-ins and outside services (B1 in docs/built-ins.md).

A built-in plugin keeps items of a kind ("tasks") and says so with a SyncHome. A connector plugin
(Todoist) keeps them in step with its service with a Sync for that kind. The core runs each Sync
as a job, every few minutes in each space:

  1. Pull: what changed in the service since the last cursor is applied to the built-in. Items are
     paired through sync_links (local id <-> the service's id). Items copied in before (the
     built-in's refs) are paired on the first sync instead of doubled.
  2. Push: changes made in Noggin since last time (sync_log, written by changed()) are sent in order.
     The first sync also sends the built-in's open items the service doesn't have yet.

When both sides changed the same item since the last sync, the newer change wins and the other
version goes to sync_conflicts. The Memory tab lists them; "Put back" applies the lost version
(it then syncs out like any change). An item deleted or finished in the service (Remote.item None)
is archived in Noggin, and that always wins: putting back the local version brings it back.

Changes the pull applies are never sent back (see _applying). Everything lives in the space's own
database, so each space syncs with its own connectors.
"""

import json
import logging
from contextvars import ContextVar
from datetime import datetime, timezone

import httpx

from . import db
from .errors import ConnectorError
from .plugin import Pushed, Sync, SyncHome, active_plugins

log = logging.getLogger("kms.twoway")

# True while a pull applies a service's change, so the built-in's changed() calls are ignored.
_applying: ContextVar[bool] = ContextVar("kms_twoway_applying", default=False)
TRANSIENT = {429, 500, 502, 503, 504, 529}


# ---------------------------------------------------------------- lookups

def home(kind: str) -> tuple[str, SyncHome] | None:
    """(plugin id, SyncHome) of the built-in that keeps this kind in the current space."""
    for p in active_plugins().values():
        for h in p.homes:
            if h.kind == kind:
                return p.id, h
    return None


def connectors(kind: str) -> list[tuple[str, Sync]]:
    """(plugin id, Sync) for each connector that syncs this kind and is switched on."""
    out = []
    for p in active_plugins().values():
        for s in p.sync:
            if s.kind != kind:
                continue
            try:
                if s.enabled():
                    out.append((p.id, s))
            except Exception:
                log.exception("sync %s/%s: enabled() failed", p.id, kind)
    return out


def _ts(v: str | None) -> datetime | None:
    if not v:
        return None
    try:
        d = datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _key(kind: str, connector: str) -> str:
    return f"twoway:{kind}:{connector}"


def state(kind: str, connector: str) -> dict:
    raw = db.kv_get(_key(kind, connector))
    return json.loads(raw) if raw else {}


def _save_state(kind: str, connector: str, st: dict) -> None:
    db.kv_set(_key(kind, connector), json.dumps(st))


def _link_ext(kind: str, connector: str, external_id: str) -> dict | None:
    rows = db.query("SELECT * FROM sync_links WHERE kind = ? AND connector = ? AND external_id = ?",
                    (kind, connector, external_id))
    return rows[0] if rows else None


def _link_local(kind: str, connector: str, local_id: str) -> dict | None:
    rows = db.query("SELECT * FROM sync_links WHERE kind = ? AND connector = ? AND local_id = ?",
                    (kind, connector, local_id))
    return rows[0] if rows else None


def link_of(kind: str, connector: str, local_id: str) -> str | None:
    """The service's id for a local item, if it has been synced (for a built-in that wants to link to it)."""
    link = _link_local(kind, connector, str(local_id))
    return link["external_id"] if link else None


def external_ids(kind: str, connector: str) -> set[str]:
    """The service's ids of every item that is paired with a local one."""
    return {r["external_id"] for r in db.query("SELECT external_id FROM sync_links WHERE kind = ? AND connector = ?",
                                               (kind, connector))}


def _save_link(kind: str, connector: str, local_id: str, external_id: str, remote_updated: str | None = None,
               local_updated: str | None = None, skip_through: int | None = None) -> None:
    old = _link_local(kind, connector, local_id)
    db.execute("DELETE FROM sync_links WHERE kind = ? AND connector = ? AND (local_id = ? OR external_id = ?)",
               (kind, connector, local_id, external_id))
    db.execute(
        "INSERT INTO sync_links(kind, connector, local_id, external_id, remote_updated, local_updated, synced_at, "
        "skip_through) VALUES (?,?,?,?,?,?,?,?)",
        (kind, connector, local_id, external_id,
         remote_updated or (old or {}).get("remote_updated"), local_updated or (old or {}).get("local_updated"),
         db.now_iso(), skip_through if skip_through is not None else (old or {}).get("skip_through") or 0))


def _drop_link(kind: str, connector: str, local_id: str) -> None:
    db.execute("DELETE FROM sync_links WHERE kind = ? AND connector = ? AND local_id = ?", (kind, connector, local_id))


# ---------------------------------------------------------------- the built-in's side

def changed(kind: str, local_id: str, op: str = "upsert") -> None:
    """A built-in calls this after each change it makes to an item: "upsert" for a new or changed
    item, "delete" when it's gone, or its own op ("complete", "reopen") that a connector understands.
    Nothing is recorded while no connector syncs this kind, or while a pull is applying a change."""
    if _applying.get() or not connectors(kind):
        return
    _log(kind, local_id, op)


def _log(kind: str, local_id: str, op: str) -> None:
    db.execute("INSERT INTO sync_log(kind, local_id, op, at) VALUES (?,?,?,?)",
               (kind, str(local_id), op, datetime.now(timezone.utc).isoformat(timespec="microseconds")))


async def _apply(h: SyncHome, local_id: str | None, item: dict | None) -> str:
    token = _applying.set(True)
    try:
        return str(await h.apply(local_id, item))
    finally:
        _applying.reset(token)


def _title(*items) -> str:
    for i in items:
        if isinstance(i, dict) and str(i.get("title") or "").strip():
            return str(i["title"]).strip()[:120]
    return "(untitled)"


def _conflict(kind: str, connector: str, local_id: str | None, external_id: str | None, winner: str,
              kept: dict | None, lost: dict | None, note: str = "") -> None:
    db.execute(
        "INSERT INTO sync_conflicts(kind, connector, local_id, external_id, winner, title, kept, lost, note, created_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?)",
        (kind, connector, local_id, external_id, winner, _title(kept, lost),
         json.dumps(kept, default=str) if kept is not None else None,
         json.dumps(lost, default=str) if lost is not None else None, note, db.now_iso()))


# ---------------------------------------------------------------- one run

class _Later(Exception):
    """An item points at another (its parent) that this pull hasn't brought in yet."""


def _ids_in(kind: str, connector: str, h: SyncHome, item: dict | None, strict: bool) -> dict | None:
    """The item with the service's ids in h.id_fields swapped for local ones."""
    if not item or not h.id_fields:
        return item
    item = dict(item)
    for f in h.id_fields:
        if item.get(f):
            link = _link_ext(kind, connector, str(item[f]))
            if not link and strict:
                raise _Later
            item[f] = link["local_id"] if link else None
    return item


def _ids_out(kind: str, connector: str, h: SyncHome, item: dict | None) -> dict | None:
    if not item or not h.id_fields:
        return item
    item = dict(item)
    for f in h.id_fields:
        if item.get(f):
            item[f] = link_of(kind, connector, str(item[f]))
    return item


def _pending(kind: str, local_id: str, after: int) -> list[dict]:
    return db.query("SELECT * FROM sync_log WHERE kind = ? AND local_id = ? AND seq > ? ORDER BY seq",
                    (kind, local_id, after))


def _max_seq() -> int:
    return db.query("SELECT coalesce(max(seq), 0) AS n FROM sync_log")[0]["n"]


async def run(connector: str, spec: Sync) -> str:
    """One round of pull then push for a connector's Sync. Returns a line for the job log."""
    kind = spec.kind
    found = home(kind)
    if not found:
        return f"Off: nothing keeps {kind} in Noggin in this space"
    _, h = found
    if not spec.enabled():
        return "Off in settings"
    if not h.accepts(connector):
        return f"Off: {kind} aren't kept in Noggin (the built-in's setting)"
    st = state(kind, connector)
    first = not st.get("seeded")
    if first:
        st["pushed"] = _max_seq()  # older changes predate this connection; the seed below covers them
    n = {"in": 0, "out": 0, "unchanged": 0, "conflicts": 0, "errors": 0}

    # 1. pull
    pulled = await spec.pull(None if first else st.get("cursor"))
    refs = h.refs(connector) if (h.refs and first) else {}
    seen = {r.external_id for r in pulled.items}

    async def pull_one(r, strict: bool) -> bool:
        """False: its parent hasn't come in yet."""
        try:
            await _pull_one(connector, kind, h, r, st, refs, n, strict)
        except _Later:
            return False
        except Exception as e:
            log.exception("sync %s/%s: pulling %s failed", connector, kind, r.external_id)
            n["errors"] += 1
            if isinstance(e, (ConnectorError, httpx.TransportError)) and getattr(e, "status", 503) in TRANSIENT:
                raise  # the cursor stays where it was, so the next run picks it up again
        return True

    later = [r for r in pulled.items if not await pull_one(r, True)]
    while later:  # children that came before their parents: again, until no more fall into place
        left = [r for r in later if not await pull_one(r, True)]
        if len(left) == len(later):
            for r in left:  # the parent isn't in the service's answer: bring them in without it
                await pull_one(r, False)
            break
        later = left
    if first:
        # Copied in before, gone from the service since (finished or deleted there): archive here.
        for ext, lid in refs.items():
            if ext in seen or _link_local(kind, connector, lid):
                continue
            if await h.get(lid) is not None:
                await _apply(h, lid, None)
                _save_link(kind, connector, lid, ext)
                n["in"] += 1
        # Open items the service doesn't have yet go out with the push below.
        for lid in h.ids():
            if not _link_local(kind, connector, str(lid)):
                _log(kind, str(lid), "upsert")
    st["cursor"], st["seeded"] = pulled.cursor, True
    _save_state(kind, connector, st)

    # 2. push
    rows = db.query("SELECT * FROM sync_log WHERE kind = ? AND seq > ? ORDER BY seq", (kind, st.get("pushed", 0)))
    for i, row in enumerate(rows):
        try:
            done = await _push_one(connector, spec, h, row, rows[i + 1:], n)
        except (ConnectorError, httpx.TransportError) as e:
            log.warning("sync %s/%s: push stopped at %s: %s", connector, kind, row["seq"], e)
            n["errors"] += 1
            done = False
        if not done:
            break  # a passing outage: try again from here next time
        st["pushed"] = row["seq"]
        _save_state(kind, connector, st)
    _prune(kind)

    st["last"] = {k: v for k, v in n.items() if v}
    _save_state(kind, connector, st)
    parts = [f"{n['in']} in from {spec.name}", f"{n['out']} out"]
    if n["conflicts"]:
        parts.append(f"{n['conflicts']} conflict{'s' if n['conflicts'] > 1 else ''} (see the Memory tab)")
    if n["errors"]:
        parts.append(f"{n['errors']} errors")
    return ", ".join(parts)


async def _pull_one(connector: str, kind: str, h: SyncHome, r, st: dict, refs: dict, n: dict,
                    strict: bool = True) -> None:
    item = _ids_in(kind, connector, h, r.item, strict)  # first: it may wait for its parent
    link = _link_ext(kind, connector, r.external_id)
    if link and r.updated and _ts(link["remote_updated"]) and _ts(r.updated) <= _ts(link["remote_updated"]):
        n["unchanged"] += 1  # our own push coming back, or nothing new
        return
    lid = link["local_id"] if link else None
    if lid is None and r.external_id in refs and not _link_local(kind, connector, refs[r.external_id]):
        lid = refs[r.external_id]
        mine = await h.get(lid)
        mine_at, remote_at = _ts((mine or {}).get("updated")), _ts(r.updated)
        if mine and item is not None and mine_at and remote_at and mine_at > remote_at:
            # Copied in before and changed here since: Noggin's version goes out.
            _save_link(kind, connector, lid, r.external_id, remote_updated=r.updated)
            _log(kind, lid, "upsert")
            return
    if lid is not None and await h.get(lid) is None:
        if link:
            return  # deleted in Noggin: the delete goes out with the push
        lid = None
    if lid is None:
        if item is None:
            return  # deleted or finished there, never seen here
        lid = await _apply(h, None, item)
        _save_link(kind, connector, lid, r.external_id, remote_updated=r.updated)
        n["in"] += 1
        return
    after = max(st.get("pushed", 0), (link or {}).get("skip_through") or 0)
    pending = _pending(kind, lid, after)
    if not pending:
        await _apply(h, lid, item)
        _save_link(kind, connector, lid, r.external_id, remote_updated=r.updated)
        n["in"] += 1
        return
    # Both sides changed it since the last sync: the newer one wins. A delete or finish there always wins.
    mine = await h.get(lid)
    local_at, remote_at = _ts(pending[-1]["at"]), _ts(r.updated)
    if item is None or (remote_at and local_at and remote_at > local_at):
        await _apply(h, lid, item)
        _save_link(kind, connector, lid, r.external_id, remote_updated=r.updated, skip_through=pending[-1]["seq"])
        _conflict(kind, connector, lid, r.external_id, "remote", item, mine,
                  "Finished or deleted there" if item is None else "")
        n["in"] += 1
    else:
        _save_link(kind, connector, lid, r.external_id, remote_updated=r.updated)
        _conflict(kind, connector, lid, r.external_id, "local", mine, item)
    n["conflicts"] += 1


async def _push_one(connector: str, spec: Sync, h: SyncHome, row: dict, later: list[dict], n: dict) -> bool:
    """Sends one logged change. False: stop here and try again next run."""
    kind, lid, op = spec.kind, row["local_id"], row["op"]
    link = _link_local(kind, connector, lid)
    if link and row["seq"] <= (link["skip_through"] or 0):
        return True  # lost to a newer change from the service
    if op == "upsert" and any(x["local_id"] == lid and x["op"] == "upsert" for x in later):
        return True  # a later change sends the item as it is then
    item = None if op == "delete" else await h.get(lid)
    if op != "delete" and item is None:
        return True  # deleted since
    ext = link["external_id"] if link else None
    if ext is None and h.refs and op != "delete":
        # Copied in from the service after the first sync: pair it rather than send a double.
        ext = next((e for e, l in h.refs(connector).items() if l == lid and not _link_ext(kind, connector, e)), None)
        if ext:
            _save_link(kind, connector, lid, ext)
    if ext is None:
        if op == "delete":
            return True  # never sent
        op = "upsert"  # finished or reopened before it was ever sent: create it as it is
    out = _ids_out(kind, connector, h, item)
    try:
        res = await spec.push(op, ext, out)
    except ConnectorError as e:
        if e.status in TRANSIENT or e.status is None:
            raise
        if e.status in (404, 410) and op == "delete":
            res = Pushed(None)
        elif e.status in (404, 410) and ext:
            _drop_link(kind, connector, lid)  # deleted there meanwhile: make it again
            res = await spec.push("upsert", None, out)
        else:
            _conflict(kind, connector, lid, ext, "failed", None, item, f"{spec.name} refused it: {e}")
            n["conflicts"] += 1
            return True
    if op == "delete":
        _drop_link(kind, connector, lid)
    elif res.external_id or ext:
        _save_link(kind, connector, lid, res.external_id or ext, remote_updated=res.updated, local_updated=row["at"])
    n["out"] += 1
    return True


def _prune(kind: str) -> None:
    """Forget local changes every connector of this kind has sent."""
    conns = connectors(kind)
    if not conns:
        return
    sent = min(state(kind, c).get("pushed", 0) for c, _ in conns)
    db.execute("DELETE FROM sync_log WHERE kind = ? AND seq <= ?", (kind, sent))


# ---------------------------------------------------------------- for the dashboard

def overview() -> dict:
    """Each connection with its state, and the conflicts not yet looked at."""
    from . import scheduler

    out = []
    for p in active_plugins().values():
        for s in p.sync:
            found = home(s.kind)
            job = next((j for j in p.jobs if j.id == f"{p.id}-{s.kind}-sync"), None)
            try:
                enabled = s.enabled()
            except Exception:
                enabled = False
            why = ("" if found and enabled and found[1].accepts(p.id) else
                   "Turned off in its settings" if not enabled else
                   f"No built-in keeps {s.kind}" if not found else
                   f"{s.kind.capitalize()} aren't kept in Noggin")
            st = state(s.kind, p.id)
            out.append({
                "connector": p.id, "name": s.name, "kind": s.kind, "job": job.id if job else None,
                "on": not why, "why": why, "every_minutes": s.every_minutes,
                "linked": db.query("SELECT count(*) AS n FROM sync_links WHERE kind = ? AND connector = ?",
                                   (s.kind, p.id))[0]["n"],
                "waiting": db.query("SELECT count(DISTINCT local_id) AS n FROM sync_log WHERE kind = ? AND seq > ?",
                                    (s.kind, st.get("pushed", 0)))[0]["n"] if st.get("seeded") else 0,
                "last_run": scheduler.last_run(job) if job else None,
            })
    return {"connections": out, "conflicts": conflicts()}


def conflicts(limit: int = 50) -> list[dict]:
    rows = db.query("SELECT * FROM sync_conflicts WHERE resolved_at IS NULL ORDER BY id DESC LIMIT ?", (limit,))
    for r in rows:
        r["kept"], r["lost"] = (json.loads(r[k]) if r[k] else None for k in ("kept", "lost"))
    return rows


def _conflict_row(conflict_id: int) -> dict:
    rows = db.query("SELECT * FROM sync_conflicts WHERE id = ? AND resolved_at IS NULL", (conflict_id,))
    if not rows:
        raise ConnectorError("That conflict was already dealt with", status=404)
    return rows[0]


async def undo(conflict_id: int) -> dict:
    """Puts the losing version back (or, for a change the service refused, tries it again).
    The result goes out to the service with the next sync."""
    row = _conflict_row(conflict_id)
    found = home(row["kind"])
    if not found:
        raise ConnectorError(f"Nothing keeps {row['kind']} in Noggin now", status=409)
    _, h = found
    lid = row["local_id"]
    if row["winner"] != "failed":
        lost = json.loads(row["lost"]) if row["lost"] else None
        lid = await _apply(h, lid, lost)
    _log(row["kind"], lid, "upsert")
    db.execute("UPDATE sync_conflicts SET resolved_at = ?, resolution = 'undone' WHERE id = ?", (db.now_iso(), conflict_id))
    db.log_activity("sync", "undo", f"Put back the other version of '{row['title']}'", {"conflict": conflict_id})
    return {"ok": True, "local_id": lid}


def dismiss(conflict_id: int) -> dict:
    _conflict_row(conflict_id)
    db.execute("UPDATE sync_conflicts SET resolved_at = ?, resolution = 'dismissed' WHERE id = ?",
               (db.now_iso(), conflict_id))
    return {"ok": True}
