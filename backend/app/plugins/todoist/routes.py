from fastapi import APIRouter
from pydantic import BaseModel

from ...core import db
from . import client

router = APIRouter()


class NewTask(BaseModel):
    content: str
    due: str | None = None
    description: str | None = None
    priority: int | None = None
    project: str | None = None
    inbox: bool = False             # true: add to the Inbox, whatever TODOIST_PROJECT says


@router.get("/today")
async def today():
    """Open tasks due today or overdue (TODOIST_TODAY_FILTER)."""
    return await client.today()


@router.get("/inbox")
async def inbox(limit: int = 100):
    """Open tasks in the Inbox project."""
    return await client.inbox(most=limit)


@router.get("/tasks")
async def tasks(filter: str | None = None, limit: int = 100):
    """Open tasks; `filter` is a Todoist filter such as "7 days" or "#Work"."""
    return await client.tasks(filter, most=limit)


@router.post("/tasks")
async def add(t: NewTask):
    task = await client.add(t.content, t.due, t.description, t.priority, t.project, to_inbox=t.inbox)
    db.log_activity("todoist", "add", f"Task '{task['content']}'", task)
    return task


@router.post("/tasks/{task_id}/close")
async def close(task_id: str):
    await client.close(task_id)
    db.log_activity("todoist", "complete", f"Completed task {task_id}", {"id": task_id})
    return {"completed": task_id}


@router.post("/tasks/{task_id}/reopen")
async def reopen(task_id: str):
    await client.reopen(task_id)
    db.log_activity("todoist", "reopen", f"Reopened task {task_id}", {"id": task_id})
    return {"reopened": task_id}


@router.get("/projects")
async def projects():
    return sorted((await client.projects(refresh=True)).values())
