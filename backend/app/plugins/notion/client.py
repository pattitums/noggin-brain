"""Notion API (Notion-Version 2026-12-01): databases hold data sources; pages are
created inside a data source and queried through it."""

import httpx

from ...core import http
from ...core.errors import ConnectorError, raise_for
from .settings import settings

BASE = "https://api.notion.com/v1"
_ds_cache: dict[str, dict] = {}


def _client() -> httpx.AsyncClient:
    s = settings()
    if not s.token:
        raise ConnectorError("Notion is not configured: set NOTION_TOKEN", status=503)
    return http.client(
        base_url=BASE,
        headers={"Authorization": f"Bearer {s.token}", "Notion-Version": s.version},
    )


def resolve_database(name_or_id: str) -> str:
    """Accept a label from NOTION_DATABASES or a raw database id."""
    return settings().db_map.get(name_or_id, name_or_id)


async def data_source(database: str) -> dict:
    """The database's first data source, with its property schema. Cached."""
    db_id = resolve_database(database)
    if db_id in _ds_cache:
        return _ds_cache[db_id]
    async with _client() as c:
        r = await c.get(f"/databases/{db_id}")
        raise_for(r, "Notion")
        sources = r.json().get("data_sources", [])
        if not sources:
            raise ConnectorError(f"Notion database {db_id} has no data sources", status=404)
        r = await c.get(f"/data_sources/{sources[0]['id']}")
        raise_for(r, "Notion")
    ds = r.json()
    _ds_cache[db_id] = ds
    return ds


def schema(ds: dict) -> dict[str, dict]:
    """{property name: {"id", "type", "options"?}} for the dashboard's add form."""
    out = {}
    for name, prop in ds.get("properties", {}).items():
        entry = {"id": prop.get("id"), "type": prop.get("type")}
        typed = prop.get(prop.get("type"), {}) or {}
        if "options" in typed:
            entry["options"] = [o["name"] for o in typed["options"]]
        out[name] = entry
    return out


def _plain(prop: dict) -> object:
    """Flatten a Notion property value to something readable."""
    t = prop.get("type")
    v = prop.get(t)
    if t in ("title", "rich_text"):
        return "".join(x.get("plain_text", "") for x in v or [])
    if t in ("select", "status"):
        return v and v.get("name")
    if t == "multi_select":
        return [o["name"] for o in v or []]
    if t == "date":
        if not v:
            return None
        return f"{v['start']} → {v['end']}" if v.get("end") else v.get("start")
    if t == "formula":
        return v and v.get(v.get("type"))
    if t == "rollup":
        if not v:
            return None
        if v.get("type") == "array":
            return [_plain(x) for x in v.get("array", [])]
        return v.get(v.get("type"))
    if t == "relation":
        return len(v or [])
    if t == "files":
        return [f.get("name") for f in v or []]
    if t in ("number", "checkbox", "url", "email", "phone_number", "created_time", "last_edited_time"):
        return v
    if t == "people":
        return [p.get("name") for p in v or []]
    return None


async def query(database: str, limit: int = 25, filter: dict | None = None,
                sorts: list[dict] | None = None) -> list[dict]:
    """Rows as {id, url, last_edited, properties: {name: plain value}}. Pages through
    results until `limit` rows (Notion returns at most 100 per call)."""
    ds = await data_source(database)
    # Since 2026-12-01, query returns only the title unless properties are named.
    params = [("filter_properties", p["id"]) for p in ds.get("properties", {}).values()]
    body: dict = {"sorts": sorts or [{"timestamp": "last_edited_time", "direction": "descending"}]}
    if filter:
        body["filter"] = filter
    rows: list[dict] = []
    async with _client() as c:
        while len(rows) < limit:
            body["page_size"] = min(100, limit - len(rows))
            r = await c.post(f"/data_sources/{ds['id']}/query", params=params, json=body)
            raise_for(r, "Notion")
            data = r.json()
            for page in data.get("results", []):
                props = {k: _plain(v) for k, v in page.get("properties", {}).items()}
                rows.append({"id": page["id"], "url": page.get("url"),
                             "last_edited": page.get("last_edited_time"), "properties": props})
            if not data.get("has_more"):
                break
            body["start_cursor"] = data["next_cursor"]
    return rows


def _date_range(value: object) -> tuple[str, str | None]:
    """"2026-12-01", "2026-12-01/2026-12-31" or the "start → end" that query() shows."""
    if isinstance(value, dict):
        return value.get("start"), value.get("end")
    text = str(value)
    start, _, end = text.partition("/") if "/" in text else text.partition("→")
    return start.strip(), end.strip() or None


def build_properties(schema_: dict[str, dict], values: dict[str, object], clear: bool = False) -> dict:
    """Turn simple values ({"Name": "Buy milk", "Tags": ["home"]}) into Notion property JSON.

    Empty values (None, "", []) are skipped, or with `clear=True` (updates) they empty the
    property. A title is never cleared, and a status always keeps an option."""
    out = {}
    for name, value in values.items():
        if name not in schema_:
            continue
        t = schema_[name]["type"]
        if value is None or value == "" or value == []:
            if not clear or t in ("title", "status"):
                continue
            empty = {"rich_text": [], "multi_select": [], "checkbox": False}
            if t in empty:
                out[name] = {t: empty[t]}
            elif t in ("select", "date", "number", "url", "email", "phone_number"):
                out[name] = {t: None}
            continue
        if t == "title":
            out[name] = {"title": [{"text": {"content": str(value)}}]}
        elif t == "rich_text":
            out[name] = {"rich_text": [{"text": {"content": str(value)}}]}
        elif t == "select":
            out[name] = {"select": {"name": str(value)}}
        elif t == "status":
            out[name] = {"status": {"name": str(value)}}
        elif t == "multi_select":
            items = value if isinstance(value, list) else [s.strip() for s in str(value).split(",")]
            out[name] = {"multi_select": [{"name": i} for i in items if i]}
        elif t == "date":
            start, end = _date_range(value)
            out[name] = {"date": {"start": start, **({"end": end} if end else {})}}
        elif t == "number":
            out[name] = {"number": float(value)}
        elif t == "checkbox":
            out[name] = {"checkbox": value in (True, "true", "1", "yes", "on")}
        elif t in ("url", "email", "phone_number"):
            out[name] = {t: str(value)}
    return out


def match_names(schema_: dict[str, dict], values: dict[str, object]) -> dict[str, object]:
    """Values keyed by the database's own property names, matching names case-insensitively.
    A name the database doesn't have raises, unless its value is empty, so a value is never
    dropped without a word."""
    by_lower = {n.lower(): n for n in schema_}
    out, unknown = {}, []
    for name, value in values.items():
        real = name if name in schema_ else by_lower.get(str(name).strip().lower())
        if real:
            out[real] = value
        elif not (value is None or value == "" or value == []):
            unknown.append(name)
    if unknown:
        raise ConnectorError(f"This Notion database has no property {', '.join(map(repr, unknown))}. "
                             f"Its properties: {', '.join(schema_)}", status=400)
    return out


async def create_page(database: str, values: dict[str, object], body_markdown: str | None = None) -> dict:
    ds = await data_source(database)
    sch = schema(ds)
    payload: dict = {
        "parent": {"type": "data_source_id", "data_source_id": ds["id"]},
        "properties": build_properties(sch, match_names(sch, values)),
    }
    if body_markdown:
        payload["markdown"] = body_markdown
    async with _client() as c:
        r = await c.post("/pages", json=payload)
    raise_for(r, "Notion")
    page = r.json()
    return {"id": page["id"], "url": page.get("url")}


async def update_page(database: str, page_id: str, values: dict[str, object]) -> dict:
    """Change some properties of an existing row, e.g. tick a month checkbox or set a status.
    Empty values clear the property."""
    ds = await data_source(database)
    sch = schema(ds)
    properties = build_properties(sch, match_names(sch, values), clear=True)
    if not properties:
        raise ConnectorError("Nothing to change: name properties this database has", status=400)
    async with _client() as c:
        r = await c.patch(f"/pages/{page_id}", json={"properties": properties})
    raise_for(r, "Notion")
    page = r.json()
    return {"id": page["id"], "url": page.get("url")}


async def trash_page(page_id: str) -> dict:
    """Move a page or row to Notion's trash (it can be restored from there for 30 days)."""
    async with _client() as c:
        r = await c.patch(f"/pages/{page_id}", json={"in_trash": True})
    raise_for(r, "Notion")
    page = r.json()
    return {"id": page["id"], "url": page.get("url"), "title": _title_text(page.get("properties", {}))}


async def restore_page(page_id: str) -> dict:
    """Take a page or row back out of Notion's trash."""
    async with _client() as c:
        r = await c.patch(f"/pages/{page_id}", json={"in_trash": False})
    raise_for(r, "Notion")
    page = r.json()
    return {"id": page["id"], "url": page.get("url"), "title": _title_text(page.get("properties", {}))}


async def search_rows(database: str, text: str, limit: int = 25) -> list[dict]:
    """Rows whose title contains `text`, newest edit first."""
    ds = await data_source(database)
    title = next((n for n, p in schema(ds).items() if p["type"] == "title"), None)
    if not title:
        return await query(database, limit)
    return await query(database, limit, filter={"property": title, "title": {"contains": text}})


def _title_text(properties: dict) -> str:
    for prop in properties.values():
        if isinstance(prop, dict) and prop.get("type") == "title":
            return _plain(prop) or ""
    return ""


async def find_pages(query: str, limit: int = 10) -> list[dict]:
    """Pages whose title matches query (newest edit first when query is empty), as {id, title, url}."""
    body: dict = {"filter": {"property": "object", "value": "page"}, "page_size": min(limit * 2, 100),
                  "sort": {"timestamp": "last_edited_time", "direction": "descending"}}
    if query.strip():
        body["query"] = query.strip()
    async with _client() as c:
        r = await c.post("/search", json=body)
    raise_for(r, "Notion")
    out = [{"id": p["id"], "title": _title_text(p.get("properties", {})), "url": p.get("url")}
           for p in r.json().get("results", [])
           if p.get("object") == "page" and not p.get("in_trash") and not p.get("archived")]
    return [p for p in out if p["title"] and p["url"]][:limit]


async def search_pages() -> tuple[list[dict], bool]:
    """Every page shared with the integration, newest edit first, as {id, title, url,
    last_edited}. The flag is False when Notion stopped early (too many results), so a
    caller knows the list may be missing pages."""
    pages: list[dict] = []
    body: dict = {"filter": {"property": "object", "value": "page"},
                  "sort": {"timestamp": "last_edited_time", "direction": "descending"}, "page_size": 100}
    async with _client() as c:
        while True:
            r = await c.post("/search", json=body)
            raise_for(r, "Notion")
            data = r.json()
            for p in data.get("results", []):
                if p.get("object") != "page" or p.get("in_trash") or p.get("archived"):
                    continue
                pages.append({"id": p["id"], "title": _title_text(p.get("properties", {})),
                              "url": p.get("url"), "last_edited": p.get("last_edited_time")})
            complete = (data.get("request_status") or {}).get("type", "complete") == "complete"
            if not data.get("has_more") or not data.get("next_cursor"):
                return pages, complete
            body["start_cursor"] = data["next_cursor"]


async def page_markdown(page_id: str) -> str:
    """A page's body as Notion-flavoured Markdown."""
    async with _client() as c:
        r = await c.get(f"/pages/{page_id}/markdown")
    raise_for(r, "Notion")
    return r.json().get("markdown", "")


async def live_page(page_id: str) -> dict | None:
    """A page or row as Notion has it now: {title, url, last_edited, properties}, or None when trashed."""
    async with _client() as c:
        r = await c.get(f"/pages/{page_id}")
    raise_for(r, "Notion")
    page = r.json()
    if page.get("in_trash") or page.get("archived"):
        return None
    props = page.get("properties", {})
    return {"title": _title_text(props), "url": page.get("url"), "last_edited": page.get("last_edited_time"),
            "properties": {k: _plain(v) for k, v in props.items()}}


async def shared_databases() -> list[dict]:
    """Databases shared with the integration, for the setup guide's list:
    [{"name", "value": database id, "detail"}], one per database (not per data source)."""
    found: dict[str, dict] = {}
    body: dict = {"filter": {"property": "object", "value": "data_source"}, "page_size": 100}
    async with _client() as c:
        for _ in range(10):  # up to 1,000 data sources
            r = await c.post("/search", json=body)
            raise_for(r, "Notion")
            data = r.json()
            for ds in data.get("results", []):
                if ds.get("in_trash") or ds.get("archived"):
                    continue
                parent = ds.get("parent") or {}
                db_id = parent.get("database_id") or ds.get("database_id") or ds.get("id")
                title = "".join(t.get("plain_text", "") for t in ds.get("title") or []).strip() or "Untitled"
                if db_id and db_id not in found:
                    found[db_id] = {"name": title, "value": db_id.replace("-", ""), "detail": ds.get("url") or ""}
            if not data.get("has_more") or not data.get("next_cursor"):
                break
            body["start_cursor"] = data["next_cursor"]
    return sorted(found.values(), key=lambda d: d["name"].lower())
