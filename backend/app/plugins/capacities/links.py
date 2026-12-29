"""Capacities objects for the [[ link picker. Uses the nightly local copy when there is
one (no rate limit, works offline), else Capacities search.

An object opens at https://app.capacities.io/<space id>/<object id>. The space id is
CAPACITIES_SPACE_ID, or read once from the API when that isn't set."""

import logging

from ...core import db
from ...core import spaces
from ...core.errors import ConnectorError
from . import client
from .settings import settings

log = logging.getLogger("kms.capacities")
WEB = "https://app.capacities.io"
_space: dict[str, str | None] = {}  # Noggin space -> Capacities space id, read from the API once


async def space_id() -> str | None:
    if settings().space_id:
        return settings().space_id
    key = spaces.current()
    if key not in _space:
        try:
            _space[key] = await client.space_id()
        except ConnectorError as e:
            log.info("couldn't read the Capacities space id: %s", e)
            return None  # ask again next time
    return _space[key]


def object_url(space: str | None, object_id: str) -> str | None:
    return f"{WEB}/{space}/{object_id}" if space and object_id else None


def object_type(head: str | None) -> str:
    """The object type from the start of the nightly copy ("Type: Book"), or ""."""
    first = (head or "").split("\n", 1)[0]
    return first.removeprefix("Type: ").strip() if first.startswith("Type: ") else ""


async def link_search(q: str, limit: int) -> list[dict]:
    space = await space_id()
    if not space:
        raise ConnectorError("set CAPACITIES_SPACE_ID to link to Capacities objects", status=503)
    if db.count_documents().get("capacities"):
        rows = db.find_documents("capacities", q, limit)
        return [{"title": r["title"], "url": object_url(space, r["ref"]), "subtitle": object_type(r["head"]), "kind": "capacities"} for r in rows]
    if len(q.strip()) < 2:
        return []  # live search is rate limited: wait for a couple of letters
    return [{"title": o.get("title") or "", "url": object_url(space, o.get("id", "")), "kind": "capacities"}
            for o in await client.search(q.strip(), limit=limit)]


async def live_item(object_id: str) -> dict | None:
    """The object as Capacities has it now, for the brain's find tool. A deleted object is a 404."""
    md = await client.get_markdown(object_id)
    first = md.strip().split("\n", 1)[0].lstrip("# ").strip()
    return {"title": first, "url": object_url(await space_id(), object_id), "markdown": md[:1500]}
