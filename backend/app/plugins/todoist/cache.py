"""Open Todoist tasks kept in the local copy (documents with source "todoist"), filled as
tasks are listed, added and changed, so the brain's find tool sees them at once and offline.
Completed and deleted tasks leave the copy; a full listing of open tasks prunes the rest."""

from ...core import db
from ...core.config import local_today

SOURCE = "todoist"


def _text(t: dict) -> str:
    parts = [t["content"], t.get("description") or ""]
    facts = [f"Due: {t['due_string'] or t['due']}" if t.get("due") else "",
             f"Project: {t['project']}" if t.get("project") else "",
             f"Priority: p{t['priority']}" if t.get("priority", 4) < 4 else "",
             f"Labels: {', '.join(t['labels'])}" if t.get("labels") else ""]
    return "\n".join(p for p in parts + [" · ".join(f for f in facts if f)] if p)


def remember(tasks: list[dict], all_open: bool = False) -> None:
    """Store these tasks. all_open: they are every open task, so drop any others."""
    stamp = local_today().isoformat()
    for t in tasks:
        db.upsert_document(SOURCE, t["id"], t["content"], _text(t), t.get("url"), stamp)
    if all_open:
        db.delete_documents(SOURCE, keep_refs=[t["id"] for t in tasks])


def forget(task_id: str) -> None:
    db.delete_document(SOURCE, task_id)
