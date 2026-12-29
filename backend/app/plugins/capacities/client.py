"""Capacities API v1 (https://developers.capacities.io/api/overview).

A token is bound to one space, so no spaceId is passed. Rate limits are per
endpoint, about 30 requests/minute for object and search calls.
"""

import re
from datetime import date, datetime, time, timedelta, timezone

import httpx

from ...core import http
from ...core.errors import ConnectorError, raise_for
from .settings import settings

BASE = "https://api.capacities.io"


def _client() -> httpx.AsyncClient:
    token = settings().token
    if not token:
        raise ConnectorError("Capacities is not configured: set CAPACITIES_TOKEN", status=503)
    return http.client(
        base_url=BASE,
        headers={"Authorization": f"Bearer {token}", "X-Capacities-Api-Version": "1.0.0"},
    )


async def structures() -> dict:
    """Object types in the space (with property definitions and collections)."""
    async with _client() as c:
        r = await c.get("/space/structures")
    raise_for(r, "Capacities")
    return r.json()


async def space_id() -> str | None:
    """The id of the space the token belongs to (GET /space), or None if the answer has none."""
    async with _client() as c:
        r = await c.get("/space")
    raise_for(r, "Capacities")
    data = r.json() if r.content else {}
    if isinstance(data, dict):
        data = data.get("space", data)
        return data.get("id") or data.get("spaceId")
    return None


async def search(query: str, structure_ids: list[str] | None = None, limit: int = 20) -> list[dict]:
    body: dict = {"query": query, "limit": limit}
    if structure_ids:
        body["structureIds"] = structure_ids
    async with _client() as c:
        r = await c.post("/objects/search", json=body)
    raise_for(r, "Capacities")
    data = r.json()
    return data.get("results", data) if isinstance(data, dict) else data


async def get_markdown(object_id: str) -> str:
    async with _client() as c:
        r = await c.get("/object/markdown", params={"id": object_id})
    raise_for(r, "Capacities")
    try:
        data = r.json()
        return data.get("markdown", "") if isinstance(data, dict) else str(data)
    except ValueError:
        return r.text


async def recent(from_iso: str, to_iso: str, structure_id: str) -> dict:
    """Objects of one type updated in a time range (results are ordered by id)."""
    async with _client() as c:
        r = await c.get(
            "/objects/time",
            params={"mode": "lastUpdated", "range[from]": from_iso, "range[to]": to_iso, "structureId": structure_id},
        )
    raise_for(r, "Capacities")
    return r.json()


async def _pages(path: str, params: dict) -> list[dict]:
    """Every result of a listing endpoint, following nextCursor (100 per page)."""
    out: list[dict] = []
    cursor = None
    async with _client() as c:
        while True:
            q = {**params, "pageSize": 100, **({"cursor": cursor} if cursor else {})}
            r = await c.get(path, params=q)
            raise_for(r, "Capacities")
            data = r.json()
            out += data.get("results", [])
            cursor = data.get("nextCursor")
            if not data.get("hasMore") or not cursor:
                return out


async def list_by_structure(structure_id: str) -> list[dict]:
    """All objects of one type, as {id, structureId, title}."""
    return await _pages("/objects/structure", {"id": structure_id})


async def list_updated(from_iso: str, to_iso: str) -> list[dict]:
    """All objects of any type updated in a time range, as {id, structureId, title}."""
    return await _pages("/objects/time", {"mode": "lastUpdated", "range[from]": from_iso, "range[to]": to_iso})


_HEADING = re.compile(r"^(#{1,6}\s+|[-*+]\s+(?:\[[ xX]\]\s+)?|\d+[.)]\s+)?(.*)$")


def with_source(markdown: str, source: str | None) -> str:
    """Start the first line with "<source>: ", after any heading or list marker:
    "## Monthly review" becomes "## Money: Monthly review", "buy milk" becomes "Note: buy milk"."""
    text = markdown.strip("\n")
    if not source or not text or not settings().daily_note_prefix:
        return markdown
    first, _, rest = text.partition("\n")
    marker, body = _HEADING.match(first).groups()
    if body.lower().startswith(source.lower() + ":"):
        return markdown
    first = f"{marker or ''}{source}: {body}"
    return first + ("\n" + rest if rest else "")


DAILY_NOTE = "RootDailyNote"  # structure id of daily notes; their title is the date, e.g. 2026-12-06T00:00:00.000Z


def _results(data) -> list[dict]:
    if isinstance(data, dict):
        data = data.get("results", data.get("objects", []))
    return data if isinstance(data, list) else []


async def find_daily_note(day: date) -> dict | None:
    """The daily note for `day` ({id, title}), or None if it doesn't exist yet.
    Looks among daily notes updated since the day before (cheap, one call), then by search."""
    want = day.isoformat()
    t0 = datetime.combine(day - timedelta(days=1), time.min, timezone.utc)
    t1 = datetime.now(timezone.utc) + timedelta(days=1)
    try:  # daily notes updated since yesterday: one cheap call that finds today's once anything is in it
        found = _results(await recent(t0.isoformat().replace("+00:00", "Z"),
                                      t1.isoformat().replace("+00:00", "Z"), DAILY_NOTE))
    except ConnectorError as e:
        if e.status == 503:  # not configured
            raise
        found = []
    if not any(str(o.get("title", "")).startswith(want) for o in found):
        found = _results(await search(want, [DAILY_NOTE], limit=10))
    for o in found:
        if str(o.get("title", "")).startswith(want):
            return {"id": o["id"], "title": o.get("title")}
    return None


async def daily_note(day: date) -> dict:
    """{date, id, markdown} for the day's daily note; id and markdown are None when there's no note yet."""
    note = await find_daily_note(day)
    if not note:
        return {"date": day.isoformat(), "id": None, "markdown": None}
    return {"date": day.isoformat(), "id": note["id"], "markdown": await get_markdown(note["id"])}


async def append_daily_note(markdown: str, source: str | None = None) -> None:
    """Append to today's daily note. `source` (e.g. "Money", "Brief", "Note") becomes the prefix of the first line."""
    markdown = with_source(markdown, source)
    async with _client() as c:
        r = await c.post("/blocks/daily-note/append", json={"markdown": markdown})
    raise_for(r, "Capacities")


async def save_weblink(url: str, markdown: str | None = None) -> dict:
    body: dict = {"url": url}
    if markdown:
        body["markdown"] = markdown
    async with _client() as c:
        r = await c.post("/object/url", json=body)
    raise_for(r, "Capacities")
    return r.json()


# Writing to objects other than the daily note. The paths come from the API's object and block
# guides; the field names (structureId, objectId, title, markdown) follow the rest of the API.
# If Capacities rejects one, its error message reaches the brain and the chat as it is.

async def structure_id(name: str) -> str:
    """The id of an object type, by its name ("Page", "Person") or plural name, or an id as given."""
    raw = await structures()
    items = raw.get("structures", []) if isinstance(raw, dict) else raw or []
    want = name.strip().lower()
    for s in items:
        if not isinstance(s, dict) or "id" not in s:
            continue
        if want in (str(s["id"]).lower(), str(s.get("title") or "").lower(), str(s.get("pluralName") or "").lower()):
            return s["id"]
    names = ", ".join(str(s.get("title")) for s in items if isinstance(s, dict) and s.get("title"))
    raise ConnectorError(f"No Capacities object type called '{name}'. Types: {names}", status=404)


async def create_object(type_name: str, title: str, markdown: str = "") -> dict:
    """A new object of one type, with a title and a Markdown body."""
    body = {"structureId": await structure_id(type_name), "title": title, "markdown": markdown or ""}
    async with _client() as c:
        r = await c.post("/object/markdown", json=body)
    raise_for(r, "Capacities")
    return r.json() if r.content else {"title": title}


async def append_to_object(object_id: str, markdown: str) -> None:
    """Add Markdown to the end of an object's main content."""
    async with _client() as c:
        r = await c.post("/blocks/markdown/append", json={"objectId": object_id, "markdown": markdown})
    raise_for(r, "Capacities")
