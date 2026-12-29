"""Todoist tasks for the [[ link picker: open tasks whose name contains the words typed,
or today's tasks before anything is typed."""

import re

from . import client
from .settings import settings


def _filter(q: str) -> str:
    # Todoist filter syntax treats & | ! ( ) , as operators; keep only plain words.
    words = re.sub(r"[&|!(),\\:]", " ", q).split()
    return " & ".join(f"search: {w}" for w in words)


async def link_search(q: str, limit: int) -> list[dict]:
    query = _filter(q) or settings().today_filter
    tasks = await client.tasks(query, most=limit)
    return [{"title": t["content"], "url": t["url"],
             "subtitle": " · ".join(x for x in (t["project"], t["due_string"] or t["due"]) if x)} for t in tasks]
