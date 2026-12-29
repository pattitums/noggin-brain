"""The brain's task tools. They work on whichever list TASKS_STORE picks (Noggin's own or Todoist)."""

from ...core import db
from ...core.errors import ConnectorError
from ...core.plugin import ToolSpec, obj_schema, plugin_ready
from . import store

S = {"type": "string"}
PRIORITY = {"type": "integer", "description": "1 (urgent, p1) to 4 (none, p4)"}
LABELS = {"type": "array", "items": S}


async def _list(a):
    if a.get("saved"):
        saved = store.find_filter(a["saved"])
        if not saved:
            names = ", ".join(x["name"] for x in store.filters()) or "none yet"
            raise ConnectorError(f"No saved filter named '{a['saved']}'. Saved filters: {names}")
        a = {**a, "filter": saved["query"]}
    f = (a.get("filter") or "today | overdue").strip()
    return await store.current().tasks(None if f.lower() == "all" else f, most=int(a.get("limit") or 50))


async def _upcoming(a):
    return await store.current().upcoming(int(a.get("days") or 7))


async def _add(a):
    t = await store.current().add(a["content"], a.get("due"), a.get("description"), a.get("priority"),
                                  a.get("project"), a.get("labels"), a.get("deadline"), parent_id=a.get("parent_id"))
    when = f" (due {t['due_string'] or t['due']})" if t["due"] else ""
    db.log_activity("tasks", "add", f"Task '{t['content']}'{when}", t)
    return t


async def _add_to_list(a):
    name = store.find_list(a["list"])
    if not name:
        raise ConnectorError(f"No list named '{a['list']}'. Lists: {', '.join(store.list_names()) or 'none'}. For any "
                             "other project use tasks_add.", status=400)
    items = [x.strip() for x in a["items"] if str(x).strip()]
    if not items:
        raise ConnectorError("Nothing to add: pass items", status=400)
    s, added = store.current(), []
    out = {"list": name, "title": f"{name}: {', '.join(items)}", "store": s.name, "added": added}
    for i, item in enumerate(items):
        try:
            t = await s.add(item, a.get("due"), project=name)
        except Exception as e:
            if not added:
                raise
            out |= {"not_added": items[i:], "error": str(e)}  # keep what went in, so it can be undone
            out["title"] = f"{name}: {', '.join(x['content'] for x in added)}"
            break
        added.append({k: t[k] for k in ("id", "content", "due")})
    db.log_activity("tasks", "add", f"Added to {out['title']}", out)
    return out


async def _undo_add_to_list(c):
    s, added = _same_store(c), c["result"]["added"]
    for t in added:
        try:
            await s.delete(t["id"])
        except ConnectorError as e:
            if e.status != 404:  # already deleted: nothing left to undo
                raise
    return f"Took {len(added)} off {c['result']['list']} again."


async def _shared_list(a) -> str | None:
    return await _shared({"project": store.find_list(a.get("list"))})


async def _shared(a) -> str | None:
    """Why a change must wait for the owner's OK: it lands in a Todoist project shared with other
    people, who would see what the brain wrote (and may have written what it just read)."""
    if not plugin_ready("todoist"):
        return None
    from ..todoist import client as todoist, sync as todoist_sync
    if store.which() != "todoist" and not todoist_sync.enabled():
        return None  # Noggin's own list, not kept in step with Todoist
    shared = await todoist.shared_projects()
    if not shared:
        return None
    projects = {str(a.get("project") or "").lstrip("#").lower()}
    for key in ("task_id", "parent_id"):
        if a.get(key) and str(a[key]).lower() != "none":
            try:
                projects.add(str((await store.current().get(a[key])).get("project") or "").lower())
            except Exception:
                pass
    hit = sorted(p for p in projects if p and p in shared)
    return f"It changes the Todoist project {hit[0]}, which is shared with other people." if hit else None


async def _name(task_id: str) -> str:
    try:
        return (await store.current().get(task_id))["content"]
    except Exception:
        return task_id


async def _complete(a):
    name = await _name(a["task_id"])
    after = await store.current().close(a["task_id"])
    nxt = f"; next: {after['due_string'] or after['due']}" if after.get("recurring") and not after.get("completed") else ""
    db.log_activity("tasks", "complete", f"Completed task '{name}'{nxt}", {"id": a["task_id"]})
    return {"completed": a["task_id"], "content": name, **({"next_due": after["due"]} if nxt else {})}


async def _update(a):
    t = await store.current().update(a["task_id"], a.get("content"), a.get("due"), a.get("description"),
                                     a.get("priority"), a.get("labels"), a.get("project"), a.get("deadline"),
                                     parent_id=a.get("parent_id"))
    changed = ", ".join(k for k in ("content", "due", "deadline", "description", "priority", "labels", "project",
                                    "parent_id")
                        if a.get(k) is not None)
    db.log_activity("tasks", "update", f"Updated task '{t['content']}' ({changed})", t)
    return t


async def _delete(a):
    name = await _name(a["task_id"])
    await store.current().delete(a["task_id"])
    db.log_activity("tasks", "delete", f"Deleted task '{name}'", {"id": a["task_id"]})
    return {"deleted": a["task_id"], "content": name}


async def _reopen(a):
    await store.current().uncomplete(a["task_id"])
    name = await _name(a["task_id"])
    db.log_activity("tasks", "reopen", f"Reopened task '{name}'", {"id": a["task_id"]})
    return {"reopened": a["task_id"], "content": name}


async def _done(a):
    return await store.current().done(int(a.get("days") or 7))


async def _comments(a):
    return await store.current().comments(a["task_id"])


async def _add_comment(a):
    got = await store.current().add_comment(a["task_id"], a["text"])
    db.log_activity("tasks", "comment", f"Comment on '{await _name(a['task_id'])}'", {"id": a["task_id"], **got})
    return {**got, "task_id": a["task_id"]}


async def _undo_comment(c):
    await store.current().delete_comment(c["result"]["id"])
    return "Deleted the comment again."


async def _subtasks(a):
    return await store.current().subtasks(a["task_id"])


async def _filters(a):
    return store.filters()


async def _save_filter(a):
    f = store.save_filter(a["name"], a["filter"])
    db.log_activity("tasks", "filter", f"Saved the task filter '{f['name']}' ({f['query']})", f)
    return f


async def _undo_save_filter(c):
    store.delete_filter(c["result"]["id"])
    return "Removed the saved filter."


async def _projects(a):
    return await store.current().projects()


# --- before and undo (core/changes.py) ---

async def _task_before(a):
    s = store.current()
    t = await s.get(a["task_id"])
    if isinstance(s, store.LocalStore):
        t["_row"] = s.raw(a["task_id"])  # exact dates and repeat, to put a completed repeating task back
    return {**t, "title": t["content"]}


def _was(c) -> dict:
    if not c.get("before"):
        raise ConnectorError("There's no copy of the task from before the change, so it can't be put back")
    return c["before"]


def _same_store(c):
    """Undo only reaches the list the change was made in."""
    s = store.current()
    made_in = (c.get("before") or c.get("result") or {}).get("store")
    if made_in and made_in != s.name:
        raise ConnectorError(f"That change was made in the {made_in} list, and tasks now live in {s.name}")
    return s


async def _undo_add(c):
    await _same_store(c).delete(c["result"]["id"])
    return "Deleted the task again."


async def _undo_complete(c):
    s, b = _same_store(c), c.get("before") or {}
    if b.get("recurring"):
        if isinstance(s, store.LocalStore) and b.get("_row"):
            await s.put_back(c["input"]["task_id"], b["_row"])
            return "Put the repeating task back on its old date."
        raise ConnectorError("A repeating task moved to its next date when it was completed; set the date back "
                             "in Todoist")
    await s.reopen(c["input"]["task_id"])
    return "Reopened the task."


async def _undo_update(c):
    s, b, a = _same_store(c), _was(c), c["input"]
    row = b.get("_row")
    fields = {
        "content": b["content"] if a.get("content") is not None else None,
        "description": (b.get("description") or "") if a.get("description") is not None else None,
        "priority": b.get("priority") if a.get("priority") is not None else None,
        "labels": (b.get("labels") or []) if a.get("labels") is not None else None,
        "project": (b.get("project") or "Inbox") if a.get("project") is not None else None,
        "deadline": (b.get("deadline") or "none") if a.get("deadline") is not None else None,
        "parent_id": (b.get("parent_id") or "none") if a.get("parent_id") is not None else None,
    }
    due = None
    if a.get("due") is not None and not row:
        due = b.get("due_string") or b.get("due") or "no date"
    if due or any(v is not None for v in fields.values()):
        await s.update(a["task_id"], due=due, **fields)
    if a.get("due") is not None and row:
        await s.restore_due(a["task_id"], row)  # Noggin's list: exact date, time and repeat
    return "Put the task back as it was."


async def _undo_delete(c):
    b, s = _was(c), store.current()
    row = b.get("_row")
    t = await s.add(b["content"], None if row else (b.get("due_string") or b.get("due")), b.get("description"),
                    b.get("priority"), b.get("project"), b.get("labels"), b.get("deadline"))
    if row:
        await s.restore_due(t["id"], row)
    return f"Added the task back as a new task: {t['content']}"


async def _undo_reopen(c):
    await store.current().close(c["input"]["task_id"])
    return "Completed the task again."


FILTER_HELP = ("filter: \"today | overdue\" (the default), \"tomorrow\", \"7 days\", \"overdue\", \"no date\", "
               "\"#Project\" (\"#Inbox\"), \"@label\", \"p1\" (priority 1, the most urgent) to \"p4\", \"deadline\", \"subtask\", "
               "\"deadline 7 days\", \"search: words\", or \"all\" for every open task. Join terms with & (and) and "
               "| (or), and ! for not: \"p1 | p2\", \"#Work & p1\", \"search: dentist & !#Work\". To find a task by "
               "name use \"search: words\" (the default only shows today and overdue).")

TOOLS = [
    ToolSpec("tasks_list", "List {owner}'s open tasks. " + FILTER_HELP + " saved: the name of a saved filter "
             "(tasks_filters) instead of filter. A task with parent_id is a subtask of that task.",
             obj_schema({"filter": S, "saved": S, "limit": {"type": "integer"}}), _list),
    ToolSpec("tasks_subtasks", "The open subtasks of one task (task_id from tasks_list).",
             obj_schema({"task_id": S}, ["task_id"]), _subtasks),
    ToolSpec("tasks_filters", "{owner}'s saved task filters: name and query.", obj_schema({}), _filters),
    ToolSpec("tasks_save_filter", "Save a task filter under a name, so it can be listed again with tasks_list "
             "saved=name and picked on the Tasks tab (\"save 'Work urgent' as #Work & p1\"). Saving a name again "
             "replaces it.", obj_schema({"name": S, "filter": S}, ["name", "filter"]), _save_filter,
             effect="write", undo=_undo_save_filter),
    ToolSpec("tasks_upcoming", "Open tasks for the next few days (overdue ones too), sorted by date, for "
             "\"what's coming up\" or planning the week. days defaults to 7.",
             obj_schema({"days": {"type": "integer"}}), _upcoming),
    ToolSpec("tasks_add", "Add a task. due in plain words, with an optional time: \"tomorrow 9am\", \"fri\", "
             "\"dec 20\", \"in 3 days\", or a repeat: \"every monday\", \"every other friday\", \"every month on 15\", "
             "\"every 3 days after done\"; leave it out for no date. deadline is the date it must be done by "
             "(a date only; due is when {owner} plans to do it). priority 1 (urgent) to 4 (none). project: a "
             "project name (default: the Inbox or the configured one). labels without @. parent_id: add it as a "
             "subtask of that task (it goes in the parent's project).",
             obj_schema({"content": S, "due": S, "deadline": S, "description": S, "priority": PRIORITY,
                         "project": S, "labels": LABELS, "parent_id": S}, ["content"]),
             _add, effect="write", undo=_undo_add, confirm_if=_shared),
    ToolSpec("tasks_add_to_list", "Add one or more things to one of {owner}'s lists (Follow up, To buy; the names are "
             "in your context), all in one call. items: one entry per thing (\"milk\", \"eggs\"), with any amount in its "
             "text. due: optional, for all of them, as in tasks_add; for a follow-up it's the day to check back. To "
             "read a list use tasks_list with \"#To buy\"; when something is bought or answered, tasks_complete.",
             obj_schema({"list": S, "items": LABELS, "due": S}, ["list", "items"]),
             _add_to_list, effect="write", undo=_undo_add_to_list, confirm_if=_shared_list),
    ToolSpec("tasks_complete", "Mark a task done (task_id from tasks_list). Find the task first; if more than "
             "one matches, ask which. Completing a repeating task moves it to its next date.",
             obj_schema({"task_id": S}, ["task_id"]), _complete, effect="write", before=_task_before, confirm_if=_shared,
             undo=_undo_complete),
    ToolSpec("tasks_update", "Change an open task (task_id from tasks_list): rename it (content), reschedule it "
             "(due in plain words; \"no date\" removes the date), set or clear the deadline (\"none\" clears it), "
             "change description, priority (1 urgent to 4 none) or labels (the full new list), or move it to "
             "another project, or under another task (parent_id; \"none\" makes it a task of its own). Only what you "
             "pass changes.",
             obj_schema({"task_id": S, "content": S, "due": S, "deadline": S, "description": S,
                         "priority": PRIORITY, "labels": LABELS, "project": S, "parent_id": S}, ["task_id"]),
             _update, effect="write", before=_task_before, undo=_undo_update, confirm_if=_shared),
    ToolSpec("tasks_delete", "Delete a task for good (task_id from tasks_list). Use tasks_complete when it was "
             "done; delete only when the user asks to remove or delete it.",
             obj_schema({"task_id": S}, ["task_id"]), _delete, effect="delete", before=_task_before,
             undo=_undo_delete),
    ToolSpec("tasks_done", "Tasks {owner} ticked off in the last few days (days defaults to 7), newest first, "
             "for \"what did I get done\" or to find one to reopen.",
             obj_schema({"days": {"type": "integer"}}), _done),
    ToolSpec("tasks_comments", "The comments on one task (task_id from tasks_list).",
             obj_schema({"task_id": S}, ["task_id"]), _comments),
    ToolSpec("tasks_add_comment", "Add a comment to a task (task_id from tasks_list): a note, an update or a "
             "link about it. Use the description only when asked to change it.",
             obj_schema({"task_id": S, "text": S}, ["task_id", "text"]), _add_comment, effect="write", confirm_if=_shared,
             undo=_undo_comment),
    ToolSpec("tasks_reopen", "Reopen a task that was completed by mistake (task_id from tasks_done, an earlier "
             "tasks_complete or tasks_list). A repeating task in the KMS list goes back to the date it had.", obj_schema({"task_id": S}, ["task_id"]), _reopen,
             effect="write", undo=_undo_reopen, confirm_if=_shared),
    ToolSpec("tasks_projects", "Names of {owner}'s task projects.", obj_schema({}), _projects),
]
