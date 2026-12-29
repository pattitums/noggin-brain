"""Notion pages and database rows for the [[ link picker: the nightly local copy when
there is one, else Notion's own title search."""

from ...core import db
from . import client


def _where(head: str | None) -> str:
    first = (head or "").split("\n", 1)[0]
    return first.removeprefix("Database: ").strip() if first.startswith("Database: ") else ""


async def link_search(q: str, limit: int) -> list[dict]:
    if db.count_documents().get("notion"):
        return [{"title": r["title"], "url": r["url"], "subtitle": _where(r["head"])}
                for r in db.find_documents("notion", q, limit) if r["url"]]
    return [{"title": p["title"], "url": p["url"]} for p in await client.find_pages(q, limit)]
