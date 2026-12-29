"""What the routes, tools, Today view and jobs share: the current store, reminders and the
copy from Todoist into Noggin."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from ...core import db, twoway
from ...core.config import get_settings, local_today
from ...core.errors import ConnectorError
from ...core.plugin import plugin_ready
from ...core import plain_dates as dates
from . import store
from .settings import settings


def where() -> dict:
    """Where tasks live now, how many open tasks Noggin's list has, and whether Todoist can be copied."""
    return {"store": store.which(), "local_open": store.LocalStore().count(),
            "todoist_ready": plugin_ready("todoist")}


async def remind() -> str:
    """Notifies tasks in Noggin's list whose time has come (Todoist sends its own reminders)."""
    if store.which() != "local" or not settings().reminders:
        return "off"
    now = datetime.now(ZoneInfo(get_settings().timezone)) + timedelta(minutes=max(0, settings().remind_before))
    until = now.strftime("%Y-%m-%dT%H:%M")
    since = (now - timedelta(hours=12)).strftime("%Y-%m-%dT%H:%M")  # after downtime, don't dig up old ones
    sent = 0
    for t in store.LocalStore().due_reminders(until, since):
        when = t["due"][11:16]
        body = " · ".join(x for x in (f"Due {when}", t["project"] if t["project"] != "Inbox" else "",
                                      f"p{t['priority']}" if t["priority"] < 4 else "") if x)
        if db.notify("tasks", t["content"], body, f"/?tab=tasks&task={t['id']}", key=f"task:{t['id']}:{t['due']}"):
            sent += 1
    return f"{sent} reminders sent"


async def import_from_todoist() -> dict:
    """Copies every open Todoist task into Noggin's list. Tasks copied before (by their Todoist id)
    are skipped, so it can be run again. Todoist itself is left as it is."""
    if not plugin_ready("todoist"):
        raise ConnectorError("Set up the Todoist plugin (TODOIST_TOKEN) to copy your tasks", status=503)
    from ..todoist import client as todoist

    local, today = store.LocalStore(), local_today()
    have = local.refs() | twoway.external_ids("tasks", "todoist")  # copied before, or kept in step by sync
    out = {"copied": 0, "skipped": 0, "repeats_not_read": []}
    new_ids: dict[str, str] = {}
    parents: dict[str, str] = {}  # local id -> Todoist id of its parent
    for t in await todoist.tasks(None, most=10000):
        if t["id"] in have:
            out["skipped"] += 1
            continue
        due = None
        if t["due"]:
            day = t["due"][:10]
            time = t["due"][11:16] if len(t["due"]) > 10 else None
            due = dates.Due(datetime.fromisoformat(day).date(), time)
            if t["recurring"]:
                try:
                    rule = dates.parse(t["due_string"] or "", today)
                    due.every, due.after_done = rule.every, rule.after_done
                    due.time = due.time or rule.time
                except ValueError:
                    rule = None
                if not due.every:
                    out["repeats_not_read"].append(f"{t['content']} ({t['due_string']})")
        made = await local.add(t["content"], description=t.get("description"), priority=t["priority"],
                               project=t["project"] or "Inbox", labels=t["labels"], deadline=t.get("deadline"),
                               ref=t["id"], due_parsed=due or dates.Due(None))
        new_ids[t["id"]] = made["id"]
        if t.get("parent_id"):
            parents[made["id"]] = t["parent_id"]
        out["copied"] += 1
    # Subtasks: point each at its parent's copy (copied in this run or before).
    known = {r["ref"]: str(r["id"]) for r in store._db().query("SELECT id, ref FROM tasks_items WHERE ref IS NOT NULL")}
    for child, parent_ref in parents.items():
        if parent_ref in known:
            await local.update(child, parent_id=known[parent_ref])
    db.log_activity("tasks", "import", f"Copied {out['copied']} open Todoist tasks into Noggin", out)
    out["note"] = ("Todoist is unchanged. Set TASKS_STORE to local on the Settings tab to use the copy; Todoist then "
                   "stays in step with it both ways (TODOIST_TWO_WAY)."
                   + (" These repeats weren't understood and were copied as one-off dates: "
                      + "; ".join(out["repeats_not_read"]) if out["repeats_not_read"] else ""))
    return out
