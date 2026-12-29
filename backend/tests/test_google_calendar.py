import asyncio
import json

import httpx

from app.plugins.google_calendar import client


def test_list_events_follows_pages(monkeypatch):
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        token = request.url.params.get("pageToken")
        seen.append(token)
        if token is None:
            items = [{"id": f"a{i}", "summary": "Routine", "start": {"dateTime": f"2026-12-0{i}T08:00:00+08:00"}} for i in range(1, 4)]
            return httpx.Response(200, json={"items": items, "nextPageToken": "p2"})
        return httpx.Response(200, json={"items": [{"id": "b1", "summary": "Later", "start": {"date": "2026-12-20"}}]})

    async def fake_client():
        return httpx.AsyncClient(base_url=client.API, transport=httpx.MockTransport(handler))

    async def no_meta(refresh=False):
        return {}

    monkeypatch.setattr(client, "_client", fake_client)
    monkeypatch.setattr(client, "calendar_meta", no_meta)
    events = asyncio.run(client.list_events("2026-11-29T00:00:00Z", "2027-01-10T00:00:00Z", ["primary"]))
    assert seen == [None, "p2"]
    assert [e["id"] for e in events] == ["a1", "a2", "a3", "b1"]


def _fake(monkeypatch, handler):
    async def fake_client():
        return httpx.AsyncClient(base_url=client.API, transport=httpx.MockTransport(handler))

    async def no_meta(refresh=False):
        return {}

    monkeypatch.setattr(client, "_client", fake_client)
    monkeypatch.setattr(client, "calendar_meta", no_meta)


def test_update_event_keeps_other_fields_and_switches_to_all_day(monkeypatch):
    calls = []
    stored = {"id": "ev1", "summary": "Dentist", "location": "Makati", "attendees": [{"email": "a@example.com"}],
              "start": {"dateTime": "2026-12-04T15:00:00+08:00"}, "end": {"dateTime": "2026-12-04T16:00:00+08:00"}}

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.method)
        if request.method == "GET":
            return httpx.Response(200, json=stored)
        assert request.method == "PUT" and request.url.path.endswith("/calendars/primary/events/ev1")
        return httpx.Response(200, json=json.loads(request.content))

    _fake(monkeypatch, handler)
    out = asyncio.run(client.update_event("ev1", "primary", title="Dentist (moved)", start="2026-12-05", end="2026-12-06"))
    assert calls == ["GET", "PUT"]
    assert out["title"] == "Dentist (moved)" and out["start"] == "2026-12-05" and out["location"] == "Makati"


def test_update_event_adds_seconds_for_google(monkeypatch):
    sent = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json={"id": "ev1", "start": {"date": "2026-12-04"}, "end": {"date": "2026-12-05"}})
        sent.update(json.loads(request.content))
        return httpx.Response(200, json=sent)

    _fake(monkeypatch, handler)
    asyncio.run(client.update_event("ev1", "primary", start="2026-12-04T15:00", end="2026-12-04T16:30"))
    assert sent["start"]["dateTime"] == "2026-12-04T15:00:00" and "date" not in sent["start"]
    assert sent["end"]["timeZone"]


def test_delete_event_ignores_already_deleted(monkeypatch):
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path))
        return httpx.Response(410)

    _fake(monkeypatch, handler)
    asyncio.run(client.delete_event("ev1", "primary"))
    assert seen == [("DELETE", "/calendar/v3/calendars/primary/events/ev1")]


def test_google_sign_in_starts_only_from_the_signed_in_dashboard(monkeypatch):
    from fastapi.testclient import TestClient

    from app.core import tickets
    from app.core.config import get_settings
    from app.main import app

    from app.plugins.google_calendar import client as google

    monkeypatch.setattr(google, "auth_url", lambda state: f"https://accounts.google.com/o/oauth2/auth?state={state}")
    client = TestClient(app)
    monkeypatch.setattr(get_settings(), "api_token", "a-long-password")
    res = client.get("/auth/google_calendar/start", follow_redirects=False)
    assert res.status_code == 403
    res = client.get("/auth/google_calendar/start", params={"ticket": tickets.issue()}, follow_redirects=False)
    assert res.status_code in (302, 307) and "accounts.google.com" in res.headers["location"]
    # A callback without the state this sign-in started with is refused, and a state works once.
    assert client.get("/auth/google_calendar/callback", params={"code": "x", "state": ""}, follow_redirects=False).status_code == 400
    # Google comes back to the address the OAuth client was registered with, which is the Calendar plugin's.
    assert google.redirect_uri().endswith("/auth/calendar/callback")
    res = client.get("/auth/calendar/callback", params={"code": "a b", "state": "personal.x"}, follow_redirects=False)
    assert res.status_code in (302, 307) and res.headers["location"] == "/auth/google_calendar/callback?code=a+b&state=personal.x"


def test_calendars_are_read_at_the_same_time_and_one_failing_is_reported(monkeypatch):
    import pytest
    from app.core.errors import ConnectorError
    waiting, together = set(), []

    async def handler(request: httpx.Request) -> httpx.Response:
        cal = request.url.path.split("/")[-2]
        waiting.add(cal)
        await asyncio.sleep(0.02)
        together.append(len(waiting))
        if cal == "broken":
            return httpx.Response(500, text="no")
        return httpx.Response(200, json={"items": [{"id": cal, "start": {"date": "2026-12-20"}}]})

    _fake(monkeypatch, handler)
    out = asyncio.run(client.list_events("a", "b", ["one", "two", "three"]))
    assert [e["id"] for e in out] == ["one", "two", "three"] and together[0] == 3
    with pytest.raises(ConnectorError):
        asyncio.run(client.list_events("a", "b", ["one", "broken"]))
