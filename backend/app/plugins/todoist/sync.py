"""Todoist as a two-way connector for Noggin's task list (core/twoway.py, kind "tasks").

While tasks are kept in Noggin (TASKS_STORE local) and TODOIST_TWO_WAY is on, the core runs this
every few minutes: pull reads what changed in Todoist with the Sync API (a sync token as the
cursor; the first run reads everything), and push sends each change made in Noggin through the
REST API. Tasks finished or deleted in Todoist are finished in Noggin. Subtasks keep their parent,
and comments go both ways, matched by their text. The task shape is described in the tasks plugin's sync.py.
"""

import json
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from ...core.config import get_settings
from ...core.errors import raise_for
from ...core.plugin import Pulled, Pushed, Remote, Sync
from . import cache, client
from .settings import settings

KIND = "tasks"


def _local_due(raw_due: dict | None) -> str | None:
    """Todoist's due date as Noggin keeps it: "YYYY-MM-DD" or "YYYY-MM-DDTHH:MM" in local time."""
    d = (raw_due or {}).get("date") or ""
    if len(d) <= 10:
        return d or None
    if d.endswith("Z"):  # a time fixed to a time zone comes in UTC
        at = datetime.fromisoformat(d.replace("Z", "+00:00")).astimezone(ZoneInfo(get_settings().timezone))
        return at.strftime("%Y-%m-%dT%H:%M")
    return d[:16]


def to_item(raw: dict, names: dict[str, str], comments: list[str] | None) -> dict:
    due = raw.get("due") or {}
    return {
        "title": raw.get("content", ""),
        "description": raw.get("description") or None,
        "due": _local_due(due),
        "repeat": due.get("string") if due.get("is_recurring") else None,
        "priority": 5 - int(raw.get("priority") or 1),
        "project": names.get(raw.get("project_id") or "", None) or "Inbox",
        "labels": raw.get("labels") or [],
        "deadline": (raw.get("deadline") or {}).get("date"),
        "completed": bool(raw.get("checked")),
        "parent": raw.get("parent_id") or None,
        "comments": comments,  # None: not read this time, leave Noggin's as they are
    }


def _later(*stamps: str | None) -> str | None:
    got = [s for s in stamps if s]
    return max(got, key=lambda s: datetime.fromisoformat(s.replace("Z", "+00:00"))) if got else None


async def pull(cursor: str | None) -> Pulled:
    async with client._client() as c:
        r = await c.post("/sync", data={"sync_token": cursor or "*",
                                        "resource_types": json.dumps(["projects", "items", "notes"])})
        raise_for(r, "Todoist")
        data = r.json()
        names = await client.projects()
        for p in data.get("projects", []):
            if p.get("is_deleted"):
                names.pop(p["id"], None)
            else:
                names[p["id"]] = p.get("name", "")
        full = bool(data.get("full_sync", cursor is None))
        items = {i["id"]: i for i in data.get("items", [])}
        notes: dict[str, list[dict]] = {}
        for n in data.get("notes", []):
            notes.setdefault(n.get("item_id") or n.get("task_id") or "", []).append(n)
        for item_id in notes:
            if item_id and item_id not in items:  # only a comment changed: read the task too
                got = await c.get(f"/tasks/{client.seg(item_id)}")
                if got.status_code == 404:
                    continue
                raise_for(got, "Todoist")
                items[item_id] = got.json()
    out = []
    for raw in items.values():
        changed_notes = notes.get(raw["id"], [])
        updated = _later(raw.get("updated_at"), raw.get("completed_at"), *(n.get("posted_at") for n in changed_notes))
        if raw.get("is_deleted") or raw.get("checked"):
            out.append(Remote(raw["id"], None, updated))
            continue
        if full:
            texts = [n.get("content", "") for n in sorted(changed_notes, key=lambda n: n.get("posted_at") or "")
                     if not n.get("is_deleted")]
        elif changed_notes:
            texts = [x["text"] for x in await client.comments(raw["id"])]
        else:
            texts = None
        out.append(Remote(raw["id"], to_item(raw, names, texts), updated))
    return Pulled(out, data.get("sync_token"), full)


def _due_body(item: dict) -> dict:
    due, repeat = item.get("due") or "", item.get("repeat")
    time = due[11:16]
    if repeat:
        return {"due_string": repeat + (f" at {time}" if time and " at " not in repeat else "")}
    if time:
        local = datetime.fromisoformat(due[:16]).replace(tzinfo=ZoneInfo(get_settings().timezone))
        return {"due_datetime": local.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    if due:
        return {"due_date": due[:10]}
    return {"due_string": "no date"}


def _due_differs(current: dict | None, item: dict) -> bool:
    """Send the date only when it changed, so Todoist keeps its own repeat words while Noggin's next
    date agrees with them."""
    if current is None:
        return bool(item.get("due"))
    was = to_item(current, {}, None)
    if (was["due"] or None) != (item.get("due") or None):
        return True
    # A repeat Noggin couldn't read ("every 3rd friday") comes in as a one-off on its next date: keep
    # Todoist's as long as the date is the same.
    return bool(item.get("repeat")) and not was["repeat"]


async def _project_id(name: str | None) -> str:
    if not name or name.strip().lower() == "inbox":
        return await client.inbox_id()
    return await client.ensure_project(name)


async def _sync_comments(c, task_id: str, texts: list[str]) -> str | None:
    """Makes the task's comments in Todoist these texts. Returns when the last one was added."""
    have = await client.comments(task_id)
    left, stamp = [t for t in texts if t.strip()], None
    for cm in have:
        if cm["text"] in left:
            left.remove(cm["text"])
        else:
            raise_for(await c.delete(f"/comments/{client.seg(cm['id'])}"), "Todoist")
    for text in left:
        r = await c.post("/comments", json={"task_id": task_id, "content": text})
        raise_for(r, "Todoist")
        stamp = _later(stamp, r.json().get("posted_at"))
    return stamp


async def push(op: str, external_id: str | None, item: dict | None) -> Pushed:
    async with client._client() as c:
        if op == "delete":
            raise_for(await c.delete(f"/tasks/{client.seg(external_id)}"), "Todoist")
            cache.forget(external_id)
            return Pushed(None)
        if op in ("complete", "reopen"):
            raise_for(await c.post(f"/tasks/{client.seg(external_id)}/{'close' if op == 'complete' else 'reopen'}"), "Todoist")
            return Pushed(external_id)
        current = None
        if external_id:
            got = await c.get(f"/tasks/{client.seg(external_id)}")
            raise_for(got, "Todoist")  # a 404 makes the core create it again
            current = got.json()
        body: dict = {"content": item["title"], "description": item.get("description") or "",
                      "priority": 5 - max(1, min(4, int(item.get("priority") or 4))), "labels": item.get("labels") or []}
        if item.get("deadline") or current:
            body["deadline_date"] = item.get("deadline") or None
        if _due_differs(current, item):
            body |= _due_body(item)
        pid = await _project_id(item.get("project"))
        parent = item.get("parent")
        if current is None:
            r = await c.post("/tasks", json=body | ({"parent_id": parent} if parent else {"project_id": pid}))
            raise_for(r, "Todoist")
            raw = r.json()
            if item.get("completed"):
                raise_for(await c.post(f"/tasks/{client.seg(raw['id'])}/close"), "Todoist")
        else:
            r = await c.post(f"/tasks/{client.seg(external_id)}", json=body)
            raise_for(r, "Todoist")
            raw = r.json()
            if parent and raw.get("parent_id") != parent:
                raise_for(await c.post(f"/tasks/{client.seg(external_id)}/move", json={"parent_id": parent}), "Todoist")
            elif not parent and (raw.get("project_id") != pid or raw.get("parent_id")):
                raise_for(await c.post(f"/tasks/{client.seg(external_id)}/move", json={"project_id": pid}), "Todoist")
            if item.get("completed") and not current.get("checked"):
                raise_for(await c.post(f"/tasks/{client.seg(external_id)}/close"), "Todoist")
            elif not item.get("completed") and current.get("checked"):
                raise_for(await c.post(f"/tasks/{client.seg(external_id)}/reopen"), "Todoist")
        stamp = None
        if item.get("comments") is not None and (item["comments"] or (current or {}).get("note_count")):
            stamp = await _sync_comments(c, raw["id"], item["comments"])
    return Pushed(raw["id"], _later(raw.get("updated_at"), stamp))


def enabled() -> bool:
    return bool(settings().two_way and settings().token)


SYNC = Sync(kind=KIND, pull=pull, push=push, every_minutes=5, enabled=enabled, name="Todoist")
