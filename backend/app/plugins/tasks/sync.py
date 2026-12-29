"""Noggin's task list as a home for two-way sync (core/twoway.py): connectors such as Todoist keep
it in step with their service while tasks are kept in Noggin (TASKS_STORE local, or auto without
Todoist as the store).

A task crosses in this shape:
  {title, description, due ("YYYY-MM-DD" or "YYYY-MM-DDTHH:MM", local time, or None),
   repeat (plain words without the date or time: "every other week on fri", "every 3 days after done",
   or None), priority (1 urgent .. 4 none), project, labels, deadline ("YYYY-MM-DD" or None),
   parent (the local id of the task it is a subtask of, or None; the core swaps it for the service's id),
   completed (bool), comments (their texts, oldest first), updated (when it was last changed in Noggin after it was
   made, UTC ISO, or None)}
Comments are matched by their text: a service adds the ones it lacks and removes the ones Noggin lacks.
Archiving (a task finished or deleted in the service) completes it here.
"""

import json
from datetime import date

from ...core import db
from ...core.config import local_today
from ...core.plugin import SyncHome
from ...core import plain_dates as dates
from . import store

KIND = "tasks"


def _row(local_id: str | None) -> dict | None:
    if not local_id:
        return None
    try:
        rows = store._db().query("SELECT * FROM tasks_items WHERE id = ?", (int(local_id),))
    except ValueError:
        return None
    return rows[0] if rows else None


def _comments(task_id) -> list[str]:
    return [c["text"] for c in store._db().query("SELECT text FROM tasks_comments WHERE task_id = ? ORDER BY id",
                                                 (int(task_id),))]


def _set_comments(task_id: int, texts: list[str]) -> None:
    """Makes the task's comments these texts: adds missing ones, removes ones not there."""
    have = store._db().query("SELECT id, text FROM tasks_comments WHERE task_id = ? ORDER BY id", (task_id,))
    want = [t.strip() for t in texts if (t or "").strip()]
    left = list(want)
    for c in have:
        if c["text"] in left:
            left.remove(c["text"])
        else:
            store._db().execute("DELETE FROM tasks_comments WHERE id = ?", (c["id"],))
    for text in left:
        store._db().execute("INSERT INTO tasks_comments(task_id, text, created_at) VALUES (?,?,?)",
                            (task_id, text, db.now_iso()))


def to_item(r: dict) -> dict:
    due = r["due_date"]
    if due and r["due_time"]:
        due = f"{due}T{r['due_time']}"
    repeat = None
    if r["every"] and r["due_date"]:
        repeat = dates.describe(dates.Due(date.fromisoformat(r["due_date"]), None, r["every"], bool(r["after_done"])))
    return {
        "title": r["content"], "description": r["description"] or None, "due": due, "repeat": repeat or None,
        "priority": int(r["priority"] or 4), "project": r["project"] or "Inbox",
        "labels": json.loads(r["labels"] or "[]"), "deadline": r["deadline"] or None,
        "completed": bool(r["completed_at"]),
        "parent": str(r["parent_id"]) if r.get("parent_id") else None,
        "comments": _comments(r["id"]),
        "updated": max((x for x in (r["updated_at"], r["completed_at"]) if x), default=None),
    }


async def get(local_id: str) -> dict | None:
    r = _row(local_id)
    return to_item(r) if r else None


def _due_columns(item: dict) -> dict:
    """due_date, due_time, every and after_done from an item's due and repeat."""
    due = item.get("due") or ""
    day, time = (due[:10] or None), (due[11:16] or None)
    every, after_done = None, False
    if item.get("repeat") and day:
        try:
            rule = dates.parse(item["repeat"], local_today())
            every, after_done = rule.every, rule.after_done
            time = time or rule.time
        except ValueError:
            pass  # a repeat Noggin can't read: kept as a one-off on its next date
    return {"due_date": day, "due_time": time, "every": every, "after_done": int(after_done)}


async def apply(local_id: str | None, item: dict | None) -> str:
    """A change from a service: create (local_id None), change, or archive (item None) a task."""
    now = db.now_iso()
    r = _row(local_id)
    if item is None:
        if r and not r["completed_at"]:
            store._db().execute("INSERT INTO tasks_done(task_id, content, due_date, done_at) VALUES (?,?,?,?)",
                                (r["id"], r["content"], r["due_date"], now))
            store._db().execute("UPDATE tasks_items SET completed_at = ? WHERE id = ?", (now, r["id"]))
            db.delete_document(store.SOURCE, str(r["id"]))
        return str(local_id)
    cols = {
        "content": (item.get("title") or "").strip() or "(untitled)",
        "description": item.get("description") or None,
        "project": item.get("project") or "Inbox",
        "labels": json.dumps(store._clean_labels(item.get("labels"))),
        "priority": max(1, min(4, int(item.get("priority") or 4))),
        "deadline": item.get("deadline") or None,
        **_due_columns(item),
    }
    if "parent" in item:
        parent = _row(item["parent"]) if item.get("parent") else None
        cols["parent_id"] = parent["id"] if parent and str(parent["id"]) != str(local_id) else None
    done = bool(item.get("completed"))
    if r is None:
        cols |= {"created_at": now, "completed_at": now if done else None}
        cur = store._db().execute(f"INSERT INTO tasks_items({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                                  tuple(cols.values()))
        local_id = str(cur.lastrowid)
    else:
        if done and not r["completed_at"]:
            cols["completed_at"] = now
        elif not done and r["completed_at"]:
            cols["completed_at"] = None
        cols["updated_at"] = now
        store._db().execute(f"UPDATE tasks_items SET {', '.join(f'{k} = ?' for k in cols)} WHERE id = ?",
                            (*cols.values(), r["id"]))
        local_id = str(r["id"])
    if item.get("comments") is not None:
        _set_comments(int(local_id), item["comments"])
    t = await store.LocalStore().get(local_id)
    if t["completed"]:
        db.delete_document(store.SOURCE, local_id)
    else:
        store._remember(t)
    return local_id


def ids() -> list[str]:
    """Open tasks, parents before their subtasks, so a subtask goes out after its parent."""
    rows = store._db().query("SELECT id, parent_id FROM tasks_items WHERE completed_at IS NULL ORDER BY id")
    out, done, left = [], set(), rows
    while left:
        ready = [r for r in left if not r["parent_id"] or r["parent_id"] in done
                 or r["parent_id"] not in {x["id"] for x in left}]
        ready = ready or left  # a loop of parents: send them anyway
        out += [str(r["id"]) for r in ready]
        done |= {r["id"] for r in ready}
        left = [r for r in left if r["id"] not in done]
    return out


def accepts(connector: str) -> bool:
    return store.which() == "local"


def refs(connector: str) -> dict[str, str]:
    """Tasks copied in with Copy into Noggin keep their Todoist id, so the first sync pairs them."""
    if connector != "todoist":
        return {}
    return {r["ref"]: str(r["id"]) for r in store._db().query("SELECT id, ref FROM tasks_items WHERE ref IS NOT NULL")}


HOME = SyncHome(kind=KIND, get=get, apply=apply, ids=ids, accepts=accepts, refs=refs, id_fields=["parent"])
