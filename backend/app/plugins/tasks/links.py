"""Tasks in Noggin's list for the [[ link picker (Todoist's own tasks come from the Todoist plugin)."""

from . import store


async def link_search(q: str, limit: int) -> list[dict]:
    if store.which() != "local":
        return []
    words = " ".join(q.split())
    tasks = await store.LocalStore().tasks(f"search: {words}" if words else "today | overdue", most=limit)
    return [{"title": t["content"], "url": t["url"],
             "subtitle": " · ".join(x for x in (t["project"], t["due_string"]) if x)} for t in tasks]


async def live_item(ref: str) -> dict | None:
    """The task as Noggin's list has it now, or None once it's completed or deleted (for the brain's find)."""
    try:
        t = await store.LocalStore().get(ref)
    except Exception:
        return None
    return None if t["completed"] else {**t, "title": t["content"]}
