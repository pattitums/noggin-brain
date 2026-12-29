"""Google Calendar via OAuth 2.0 (web server flow). The refresh token is kept in
SQLite, so the dashboard can sign in to a different Google account than the phone."""

import asyncio
import json
import time
from urllib.parse import urlencode

import httpx

from ...core import db, http, spaces
from ...core.config import get_settings
from ...core.errors import ConnectorError, raise_for
from .settings import settings

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
API = "https://www.googleapis.com/calendar/v3"
SCOPES = "https://www.googleapis.com/auth/calendar.events https://www.googleapis.com/auth/calendar.readonly"
KV_KEY = "google_oauth"


def redirect_uri() -> str:
    """The address registered with Google. It keeps the Calendar plugin's path, where the sign-in was
    before this connector had a folder of its own, so OAuth clients made back then keep working; the
    Calendar plugin passes the callback on (calendar/routes.py)."""
    return get_settings().public_base_url.rstrip("/") + "/auth/calendar/callback"


def auth_url(state: str) -> str:
    s = settings()
    if not s.client_id:
        raise ConnectorError("Google is not configured: set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET", status=503)
    return AUTH_URL + "?" + urlencode({
        "client_id": s.client_id,
        "redirect_uri": redirect_uri(),
        "response_type": "code",
        "scope": SCOPES,
        "access_type": "offline",
        "prompt": "consent",
        "state": state,
    })


async def exchange_code(code: str) -> None:
    s = settings()
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.post(TOKEN_URL, data={
            "code": code,
            "client_id": s.client_id,
            "client_secret": s.client_secret,
            "redirect_uri": redirect_uri(),
            "grant_type": "authorization_code",
        })
    raise_for(r, "Google OAuth")
    tok = r.json()
    tok["expires_at"] = time.time() + tok.get("expires_in", 3600) - 60
    db.kv_set(KV_KEY, json.dumps(tok))


def connected() -> bool:
    return db.kv_get(KV_KEY) is not None


async def _access_token() -> str:
    raw = db.kv_get(KV_KEY)
    if not raw:
        raise ConnectorError("Google Calendar is not connected: click Sign in next to Google Calendar in the dashboard", status=401)
    tok = json.loads(raw)
    if tok.get("expires_at", 0) > time.time():
        return tok["access_token"]
    s = settings()
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.post(TOKEN_URL, data={
            "client_id": s.client_id,
            "client_secret": s.client_secret,
            "refresh_token": tok["refresh_token"],
            "grant_type": "refresh_token",
        })
    raise_for(r, "Google OAuth")
    new = r.json()
    tok.update(access_token=new["access_token"], expires_at=time.time() + new.get("expires_in", 3600) - 60)
    db.kv_set(KV_KEY, json.dumps(tok))
    return tok["access_token"]


async def _client() -> httpx.AsyncClient:
    return http.client(base_url=API, headers={"Authorization": f"Bearer {await _access_token()}"})


FALLBACK_COLORS = ["#3b5bdb", "#7048e8", "#1c7ed6", "#2f9e44", "#c2255c", "#e67700"]
_meta = spaces.local(dict)  # calendar id -> {"name", "color"}, from Google's calendar list (per space)
_meta_at = spaces.local(lambda: [0.0])  # when it was read


async def calendar_meta(refresh: bool = False) -> dict[str, dict]:
    """Name and colour for each configured calendar: the .env alias if given, else the
    calendar's own name in Google (the main one is just "Google"); colour from .env or Google."""
    s = settings()
    known = _meta()
    if known and not refresh and time.time() - _meta_at()[0] < 3600 and set(known) == set(s.calendars):
        return known
    google: dict[str, dict] = {}
    try:
        async with await _client() as c:
            r = await c.get("/users/me/calendarList", params={"maxResults": 250})
        if r.status_code == 200:
            for item in r.json().get("items", []):
                google[item["id"]] = item
                if item.get("primary"):
                    google["primary"] = item
    except ConnectorError:
        pass  # not signed in yet: fall back to aliases and ids
    meta = {}
    for i, (cid, alias) in enumerate(s.aliases.items()):
        g = google.get(cid, {})
        name = alias or ("Google" if cid == "primary" or g.get("primary") else g.get("summaryOverride") or g.get("summary") or cid.split("@")[0][:16])
        color = s.colors.get(name) or s.colors.get(cid) or g.get("backgroundColor") or FALLBACK_COLORS[i % len(FALLBACK_COLORS)]
        meta[cid] = {"id": cid, "name": name, "color": color}
    _meta().clear()
    _meta().update(meta)
    _meta_at()[0] = time.time()
    return meta


def names() -> list[str]:
    """What each configured calendar is called, the first (Google's default for new events) first."""
    return [_meta().get(c, {}).get("name") or a or ("Google" if c == "primary" else c) for c, a in settings().aliases.items()]


def resolve_calendar(name_or_id: str | None) -> str:
    """Accept a calendar's name from .env (case-insensitive) or its id; default is the first one."""
    s = settings()
    if not name_or_id:
        return s.calendars[0] if s.calendars else "primary"
    for cid, alias in s.aliases.items():
        if name_or_id.lower() in (alias.lower(), cid.lower()):
            return cid
    for cid, m in _meta().items():
        if m["name"].lower() == name_or_id.lower():
            return cid
    return name_or_id


def _simplify(ev: dict, calendar_id: str) -> dict:
    m = _meta().get(calendar_id) or {"name": settings().aliases.get(calendar_id) or calendar_id, "color": None}
    return {
        "id": ev.get("id"),
        "calendar": calendar_id,
        "calendar_name": m["name"],
        "color": m["color"],
        "title": ev.get("summary", "(no title)"),
        "start": ev.get("start", {}).get("dateTime") or ev.get("start", {}).get("date"),
        "end": ev.get("end", {}).get("dateTime") or ev.get("end", {}).get("date"),
        "location": ev.get("location"),
        "description": ev.get("description"),
        "link": ev.get("htmlLink"),
        "recurring": bool(ev.get("recurringEventId")),
    }


_MAX_PAGES = 8


async def list_events(time_min: str, time_max: str, calendar_ids: list[str] | None = None) -> list[dict]:
    await calendar_meta()

    async def one(c: httpx.AsyncClient, cal: str) -> list[dict]:
        events, page = [], None
        for _ in range(_MAX_PAGES):  # a month view of busy calendars can pass one page
            r = await c.get(f"/calendars/{cal}/events", params={
                "timeMin": time_min, "timeMax": time_max, "singleEvents": "true",
                "orderBy": "startTime", "maxResults": 250, **({"pageToken": page} if page else {}),
            })
            raise_for(r, "Google Calendar")
            data = r.json()
            events += [_simplify(e, cal) for e in data.get("items", [])]
            page = data.get("nextPageToken")
            if not page:
                break
        return events

    async with await _client() as c:  # every calendar at once, so many take no longer than the slowest
        got = await asyncio.gather(*(one(c, cal) for cal in calendar_ids or settings().calendars),
                                   return_exceptions=True)
    for g in got:
        if isinstance(g, BaseException):
            raise g
    return sorted((e for g in got for e in g), key=lambda e: e["start"] or "")


def _when(value: str, tz: str) -> dict:
    """Google's start/end object: YYYY-MM-DD is all-day, anything else a local date-time in `tz`."""
    if len(value) == 10:
        return {"date": value}
    if len(value) == 16:  # <input type="datetime-local"> leaves out the seconds, which Google requires
        value += ":00"
    return {"dateTime": value, "timeZone": tz}


async def create_event(title: str, start: str, end: str, description: str | None = None,
                       location: str | None = None, calendar_id: str | None = None) -> dict:
    calendar_id = resolve_calendar(calendar_id)
    await calendar_meta()
    tz = get_settings().timezone
    body = {"summary": title, "start": _when(start, tz), "end": _when(end, tz)}
    if description:
        body["description"] = description
    if location:
        body["location"] = location
    async with await _client() as c:
        r = await c.post(f"/calendars/{calendar_id}/events", json=body)
    raise_for(r, "Google Calendar")
    return _simplify(r.json(), calendar_id)


async def update_event(event_id: str, calendar_id: str | None = None, title: str | None = None,
                       start: str | None = None, end: str | None = None, description: str | None = None,
                       location: str | None = None) -> dict:
    """Change an event. Fields left as None stay as they are; an empty string clears description or location.
    For a repeating event, `event_id` from a listing is one occurrence, so only that occurrence changes."""
    calendar_id = resolve_calendar(calendar_id)
    await calendar_meta()
    tz = get_settings().timezone
    async with await _client() as c:
        r = await c.get(f"/calendars/{calendar_id}/events/{event_id}")
        raise_for(r, "Google Calendar")
        ev = r.json()
        if title is not None:
            ev["summary"] = title
        if start is not None:
            ev["start"] = _when(start, tz)
        if end is not None:
            ev["end"] = _when(end, tz)
        for key, value in (("description", description), ("location", location)):
            if value is not None:
                ev[key] = value
        r = await c.put(f"/calendars/{calendar_id}/events/{event_id}", json=ev)
    raise_for(r, "Google Calendar")
    return _simplify(r.json(), calendar_id)


async def get_event(event_id: str, calendar_id: str | None = None) -> dict:
    calendar_id = resolve_calendar(calendar_id)
    await calendar_meta()
    async with await _client() as c:
        r = await c.get(f"/calendars/{calendar_id}/events/{event_id}")
    raise_for(r, "Google Calendar")
    return _simplify(r.json(), calendar_id)


async def delete_event(event_id: str, calendar_id: str | None = None) -> None:
    calendar_id = resolve_calendar(calendar_id)
    async with await _client() as c:
        r = await c.delete(f"/calendars/{calendar_id}/events/{event_id}")
    if r.status_code != 410:  # 410: already deleted
        raise_for(r, "Google Calendar")


async def quick_add(text: str, calendar_id: str | None = None) -> dict:
    """Google's natural-language add, e.g. "Lunch with Ana Friday 12pm"."""
    calendar_id = resolve_calendar(calendar_id)
    await calendar_meta()
    async with await _client() as c:
        r = await c.post(f"/calendars/{calendar_id}/events/quickAdd", params={"text": text})
    raise_for(r, "Google Calendar")
    return _simplify(r.json(), calendar_id)
