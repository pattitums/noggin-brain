"""Todoist API v1 (https://developer.todoist.com/api/v1/).

Uses a personal API token. Lists are paged with `cursor` / `next_cursor`. Task
priority in the API runs the other way from the app: 4 is the app's p1 (urgent),
so this module talks in the app's p1..p4 and converts.
"""

import re

import httpx

from ...core import http, spaces
from ...core.config import local_today
from ...core.errors import ConnectorError, raise_for
from . import cache
from .settings import settings

BASE = "https://api.todoist.com/api/v1"
TASK_URL = "https://app.todoist.com/app/task/"

_projects = spaces.local(dict)      # project id -> name, filled on first use (per space)
_inbox = spaces.local(list)         # the Inbox project's id, once seen
_shared = spaces.local(set)         # names of projects shared with other people


_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")


def seg(value) -> str:
    """A Todoist id for a URL path. Anything else (such as "../projects/1") is refused, so an id
    from the brain or a request can only ever name a task or comment, never another endpoint."""
    text = str(value or "")
    if not _ID.fullmatch(text):
        raise ConnectorError(f"Not a Todoist id: {text[:40]!r}", status=400)
    return text


def _client() -> httpx.AsyncClient:
    token = settings().token
    if not token:
        raise ConnectorError("Todoist is not configured: set TODOIST_TOKEN", status=503)
    return http.client(base_url=BASE, headers={"Authorization": f"Bearer {token}"})


async def _paged(path: str, params: dict | None = None, most: int = 200) -> list[dict]:
    out: list[dict] = []
    params = dict(params or {}, limit=min(most, 200))
    async with _client() as c:
        while True:
            r = await c.get(path, params=params)
            raise_for(r, "Todoist")
            data = r.json()
            out += data.get("results", [])
            cursor = data.get("next_cursor")
            if not cursor or len(out) >= most:
                return out[:most]
            params["cursor"] = cursor


async def projects(refresh: bool = False) -> dict[str, str]:
    """Project id -> name."""
    if refresh or not _projects():
        got = await _paged("/projects")
        _projects().clear()
        _projects().update({p["id"]: p["name"] for p in got})
        _inbox()[:] = [p["id"] for p in got if p.get("inbox_project") or p.get("is_inbox_project")][:1]
        _shared().clear()
        _shared().update(p["name"].lower() for p in got if p.get("is_shared"))
    return dict(_projects())


async def shared_projects() -> set[str]:
    """Lower-case names of the projects shared with other people (they see what's written there)."""
    await projects()
    return set(_shared())


async def inbox_id() -> str:
    """The Inbox project's id. Todoist marks it with inbox_project; fall back to the name."""
    if not _inbox():
        await projects(refresh=True)
    if _inbox():
        return _inbox()[0]
    return await project_id("Inbox")


def project_names() -> list[str]:
    """Names seen so far (no network call), for the brain's context."""
    return list(_projects().values())


async def project_id(name: str) -> str:
    for pid, pname in (await projects()).items():
        if pname.lower() == name.strip().lower():
            return pid
    for pid, pname in (await projects(refresh=True)).items():
        if pname.lower() == name.strip().lower():
            return pid
    raise ConnectorError(f"No Todoist project named '{name}'. Projects: {', '.join(_projects().values())}", status=404)


async def ensure_project(name: str) -> str:
    """The project's id, making the project when Todoist has none of that name."""
    try:
        return await project_id(name)
    except ConnectorError as e:
        if e.status != 404:
            raise
    async with _client() as c:
        r = await c.post("/projects", json={"name": name.strip()})
    raise_for(r, "Todoist")
    await projects(refresh=True)
    return r.json()["id"]


def simplify(t: dict, names: dict[str, str]) -> dict:
    due = t.get("due") or {}
    day = (due.get("date") or "")[:10]
    return {
        "id": t["id"],
        "content": t.get("content", ""),
        "description": t.get("description") or None,
        "due": due.get("date"),
        "due_string": due.get("string"),
        "recurring": bool(due.get("is_recurring")),
        "overdue": bool(day) and day < local_today().isoformat(),
        "priority": 5 - int(t.get("priority") or 1),     # 1 = urgent (p1) .. 4 = none (p4)
        "project": names.get(t.get("project_id", ""), None),
        "labels": t.get("labels") or [],
        "deadline": (t.get("deadline") or {}).get("date"),
        "comments": int(t.get("note_count") or 0),
        "parent_id": t.get("parent_id") or None,
        "url": TASK_URL + t["id"],
    }


def _sort_key(t: dict):
    return (t["due"] or "9999", t["priority"], t["content"].lower())


async def tasks(query: str | None = None, most: int = 100) -> list[dict]:
    """Open tasks matching a Todoist filter, e.g. "today | overdue", "#Work", "@errand"."""
    raw = await _paged("/tasks/filter", {"query": query}, most) if query else await _paged("/tasks", None, most)
    names = await projects()
    out = sorted((simplify(t, names) for t in raw), key=_sort_key)
    if settings().sync:
        cache.remember(out, all_open=not query and len(raw) < most)
    return out


async def today() -> list[dict]:
    return await tasks(settings().today_filter)


async def inbox(most: int = 100) -> list[dict]:
    """Open tasks in the Inbox project, newest first among those without a date."""
    raw = await _paged("/tasks", {"project_id": await inbox_id()}, most)
    names = await projects()
    out = sorted((simplify(t, names) for t in raw), key=_sort_key)
    if settings().sync:
        cache.remember(out)
    return out


async def in_project(name: str, most: int = 500) -> list[dict]:
    """Open tasks in one project, by name; empty when there's no such project."""
    try:
        pid = await project_id(name)
    except ConnectorError as e:
        if e.status != 404:
            raise
        return []
    raw = await _paged("/tasks", {"project_id": pid}, most)
    names = await projects()
    out = sorted((simplify(t, names) for t in raw), key=_sort_key)
    if settings().sync:
        cache.remember(out)
    return out


async def add(content: str, due: str | None = None, description: str | None = None,
              priority: int | None = None, project: str | None = None, labels: list[str] | None = None,
              to_inbox: bool = False, deadline: str | None = None, parent_id: str | None = None) -> dict:
    body: dict = {"content": content}
    if parent_id:  # a subtask goes in its parent's project
        body["parent_id"] = parent_id
        to_inbox, project = False, None
    if deadline:
        body["deadline_date"] = deadline
    if description:
        body["description"] = description
    if due:
        body["due_string"] = due
    if priority:
        body["priority"] = 5 - max(1, min(4, int(priority)))
    if labels:
        body["labels"] = labels
    project = None if to_inbox or parent_id else project or settings().project
    if to_inbox:
        body["project_id"] = await inbox_id()
    elif project:
        body["project_id"] = await project_id(project)
    async with _client() as c:
        r = await c.post("/tasks", json=body)
    raise_for(r, "Todoist")
    task = simplify(r.json(), await projects())
    if settings().sync:
        cache.remember([task])
    return task


async def close(task_id: str) -> None:
    async with _client() as c:
        r = await c.post(f"/tasks/{seg(task_id)}/close")
    raise_for(r, "Todoist")
    cache.forget(task_id)  # a repeating task comes back with its next date on the next listing


async def reopen(task_id: str) -> None:
    async with _client() as c:
        r = await c.post(f"/tasks/{seg(task_id)}/reopen")
    raise_for(r, "Todoist")


async def get(task_id: str) -> dict:
    async with _client() as c:
        r = await c.get(f"/tasks/{seg(task_id)}")
    raise_for(r, "Todoist")
    return simplify(r.json(), await projects())


async def update(task_id: str, content: str | None = None, due: str | None = None, description: str | None = None,
                 priority: int | None = None, labels: list[str] | None = None, project: str | None = None,
                 deadline: str | None = None, parent_id: str | None = None) -> dict:
    """Change a task. Only what is passed changes; due "no date" (or "none") clears the date.
    project moves the task to another project ("Inbox" works too). deadline "" clears it."""
    body: dict = {}
    if deadline is not None:
        body["deadline_date"] = deadline or None
    if content:
        body["content"] = content
    if description is not None:
        body["description"] = description
    if due:
        body["due_string"] = "no date" if due.strip().lower() in ("none", "no date", "clear") else due
    if priority:
        body["priority"] = 5 - max(1, min(4, int(priority)))
    if labels is not None:
        body["labels"] = labels
    if not body and not project and parent_id is None:
        raise ConnectorError("Nothing to change: pass content, due, deadline, description, priority, labels or project", status=400)
    async with _client() as c:
        if body:
            r = await c.post(f"/tasks/{seg(task_id)}", json=body)
            raise_for(r, "Todoist")
        if parent_id is not None:
            if parent_id.strip().lower() in ("", "none"):  # out from under its parent, into the same project
                cur = (await c.get(f"/tasks/{seg(task_id)}")).json()
                r = await c.post(f"/tasks/{seg(task_id)}/move", json={"project_id": cur.get("project_id")})
            else:
                r = await c.post(f"/tasks/{seg(task_id)}/move", json={"parent_id": parent_id})
            raise_for(r, "Todoist")
        if project:
            pid = await inbox_id() if project.strip().lower() == "inbox" else await project_id(project)
            r = await c.post(f"/tasks/{seg(task_id)}/move", json={"project_id": pid})
            raise_for(r, "Todoist")
    task = await get(task_id)
    if settings().sync:
        cache.remember([task])
    return task


async def live_task(task_id: str) -> dict | None:
    """The task as Todoist has it now, or None once it is completed or deleted (for the brain's find)."""
    async with _client() as c:
        r = await c.get(f"/tasks/{seg(task_id)}")
    raise_for(r, "Todoist")
    raw = r.json()
    if raw.get("checked") or raw.get("is_deleted") or raw.get("completed_at"):
        return None
    task = simplify(raw, await projects())
    if settings().sync:
        cache.remember([task])
    return {**task, "title": task["content"]}


async def delete(task_id: str) -> None:
    async with _client() as c:
        r = await c.delete(f"/tasks/{seg(task_id)}")
    raise_for(r, "Todoist")
    cache.forget(task_id)


async def completed(since: str, until: str, most: int = 200) -> list[dict]:
    """Tasks completed between two times (ISO, UTC), newest first."""
    out: list[dict] = []
    params = {"since": since, "until": until, "limit": min(most, 200)}
    async with _client() as c:
        while True:
            r = await c.get("/tasks/completed/by_completion_date", params=params)
            raise_for(r, "Todoist")
            data = r.json()
            out += data.get("items", [])
            if not data.get("next_cursor") or len(out) >= most:
                break
            params["cursor"] = data["next_cursor"]
    return [{"id": t["id"], "content": t.get("content", ""), "done_at": t.get("completed_at"),
             "recurring": bool((t.get("due") or {}).get("is_recurring")), "url": TASK_URL + t["id"]} for t in out[:most]]


async def comments(task_id: str) -> list[dict]:
    got = await _paged("/comments", {"task_id": task_id}, 200)
    return [{"id": c["id"], "text": c.get("content", ""), "at": c.get("posted_at")} for c in got
            if not c.get("is_deleted")]


async def add_comment(task_id: str, text: str) -> dict:
    async with _client() as c:
        r = await c.post("/comments", json={"task_id": task_id, "content": text})
    raise_for(r, "Todoist")
    got = r.json()
    return {"id": got["id"], "text": got.get("content", text), "at": got.get("posted_at")}


async def delete_comment(comment_id: str) -> None:
    async with _client() as c:
        r = await c.delete(f"/comments/{seg(comment_id)}")
    raise_for(r, "Todoist")


async def subtasks(task_id: str) -> list[dict]:
    raw = await _paged("/tasks", {"parent_id": task_id}, 200)
    names = await projects()
    return [simplify(t, names) for t in raw]
