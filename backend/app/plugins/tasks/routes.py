from fastapi import APIRouter
from pydantic import BaseModel

from ...core import db
from ...core import plain_dates as dates
from . import service, store

router = APIRouter()


class NewTask(BaseModel):
    content: str
    due: str | None = None
    deadline: str | None = None
    description: str | None = None
    priority: int | None = None
    project: str | None = None
    labels: list[str] | None = None
    inbox: bool = False         # true: add to the Inbox, whatever the default project is
    parent_id: str | None = None  # make it a subtask of this task
    quick: bool = True          # read #Project, @label and p1..p4 out of the text, as Todoist's quick add does


class TaskChange(BaseModel):
    parent_id: str | None = None  # "none" makes a subtask a task of its own again
    content: str | None = None
    due: str | None = None
    deadline: str | None = None
    description: str | None = None
    priority: int | None = None
    project: str | None = None
    labels: list[str] | None = None


@router.get("/store")
async def where():
    """Where tasks live (local or todoist), open tasks in Noggin's list, and whether Todoist is set up."""
    return service.where()


@router.get("/today")
async def today():
    """Open tasks due today or overdue."""
    return await store.current().today()


@router.get("/inbox")
async def inbox(limit: int = 100):
    return await store.current().inbox(limit)


@router.get("/lists")
async def lists():
    """The lists from TASKS_LISTS (Follow up, To buy) in order, each with its open tasks."""
    s = store.current()
    return [{"name": n, "tasks": await s.in_project(n)} for n in store.list_names()]


@router.get("/upcoming")
async def upcoming(days: int = 14):
    """Overdue tasks and those due in the next `days` days, by date, for the Upcoming view."""
    return await store.current().upcoming(max(1, min(days, 90)))


@router.get("/tasks")
async def tasks(filter: str | None = None, limit: int = 200):
    """Open tasks; `filter` is like "7 days", "#Work & p1", "@errand", "search: milk" or "p1 | p2"."""
    f = (filter or "").strip()
    return await store.current().tasks(None if f.lower() in ("", "all") else f, most=limit)


@router.post("/tasks")
async def add(t: NewTask):
    content, project, labels, priority = t.content, t.project, t.labels, t.priority
    if t.quick:
        q = dates.quick_add(t.content)
        content = q["content"] or t.content
        project, labels, priority = project or q["project"], labels or q["labels"], priority or q["priority"]
    task = await store.current().add(content, t.due, t.description, priority, project, labels, t.deadline,
                                     to_inbox=t.inbox and not project, parent_id=t.parent_id)
    db.log_activity("tasks", "add", f"Task '{task['content']}'", task)
    return task


@router.patch("/tasks/{task_id}")
async def change(task_id: str, t: TaskChange):
    task = await store.current().update(task_id, t.content, t.due, t.description, t.priority, t.labels, t.project,
                                        t.deadline, parent_id=t.parent_id)
    db.log_activity("tasks", "update", f"Updated task '{task['content']}'", task)
    return task


@router.post("/tasks/{task_id}/close")
async def close(task_id: str):
    after = await store.current().close(task_id)
    db.log_activity("tasks", "complete", f"Completed task {after.get('content') or task_id}", {"id": task_id})
    return {"completed": task_id, "task": after}


@router.post("/tasks/{task_id}/reopen")
async def reopen(task_id: str):
    """Undoes the latest tick: the task is open again, and a repeating one in the KMS list goes
    back to the date it had. (Todoist can't put a repeating task back; it reopens as it is.)"""
    task = await store.current().uncomplete(task_id)
    db.log_activity("tasks", "reopen", f"Reopened task '{task.get('content') or task_id}'", {"id": task_id})
    return {"reopened": task_id, "task": task}


@router.get("/tasks/{task_id}")
async def one(task_id: str):
    return await store.current().get(task_id)


@router.get("/done")
async def done(days: int = 7):
    """Tasks ticked off in the last `days` days, newest first, with can_undo."""
    return await store.current().done(max(1, min(days, 90)))


class NewComment(BaseModel):
    text: str


@router.get("/tasks/{task_id}/comments")
async def comments(task_id: str):
    return await store.current().comments(task_id)


@router.post("/tasks/{task_id}/comments")
async def add_comment(task_id: str, c: NewComment):
    got = await store.current().add_comment(task_id, c.text)
    db.log_activity("tasks", "comment", f"Comment on task {task_id}", {"id": task_id, **got})
    return got


@router.delete("/comments/{comment_id}")
async def delete_comment(comment_id: str):
    await store.current().delete_comment(comment_id)
    return {"deleted": comment_id}


@router.delete("/tasks/{task_id}")
async def delete(task_id: str):
    await store.current().delete(task_id)
    db.log_activity("tasks", "delete", f"Deleted task {task_id}", {"id": task_id})
    return {"deleted": task_id}


@router.get("/projects")
async def projects():
    return await store.current().projects()


@router.post("/import-todoist")
async def import_todoist():
    """Copy every open Todoist task into Noggin's list; tasks copied before are skipped."""
    return await service.import_from_todoist()


@router.get("/tasks/{task_id}/subtasks")
async def subtasks(task_id: str):
    return await store.current().subtasks(task_id)


@router.get("/range")
async def dated(start: str, days: int = 7):
    """Open tasks due from `start` (YYYY-MM-DD) for `days` days, for the calendar."""
    from datetime import date as _date
    try:
        day = _date.fromisoformat(start[:10])
    except ValueError:
        from ...core.errors import ConnectorError
        raise ConnectorError("start must be a date like 2026-12-01", status=400)
    return await store.current().dated(day, max(1, min(days, 62)))


class Filter(BaseModel):
    name: str
    query: str


@router.get("/filters")
async def filters():
    """Saved filters (name and query), for either store."""
    return store.filters()


@router.post("/filters")
async def save_filter(f: Filter):
    return store.save_filter(f.name, f.query)


@router.delete("/filters/{filter_id}")
async def delete_filter(filter_id: str):
    store.delete_filter(filter_id)
    return {"deleted": filter_id}
