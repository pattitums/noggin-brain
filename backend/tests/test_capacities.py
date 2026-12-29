from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.main import app
from app.plugins.capacities import client  # noqa: F401  (this file is skipped if the plugin is removed)


def test_unconfigured_connector_returns_503():
    with TestClient(app) as c:
        r = c.post("/api/capacities/daily-note", json={"markdown": "hi"})
        assert r.status_code == 503


def test_daily_note_lines_start_with_their_source(monkeypatch):
    from app.plugins.capacities import client

    monkeypatch.setattr(client, "settings", lambda: SimpleNamespace(daily_note_prefix=True))
    assert client.with_source("buy milk", "Note") == "Note: buy milk"
    assert client.with_source("## Monthly review for 2026-11\n\nSpent more.", "Money") == \
        "## Money: Monthly review for 2026-11\n\nSpent more."
    assert client.with_source("- [ ] call the bank\n- pay rent", "Capture") == "- [ ] Capture: call the bank\n- pay rent"
    assert client.with_source("Note: already labelled", "Note") == "Note: already labelled"
    assert client.with_source("anything", None) == "anything"
    monkeypatch.setattr(client, "settings", lambda: SimpleNamespace(daily_note_prefix=False))
    assert client.with_source("buy milk", "Note") == "buy milk"


def test_daily_note_tool_labels_with_who_asked(monkeypatch):
    import asyncio

    from app.core.brain import brain
    from app.plugins.capacities import client, tools

    sent = []

    async def fake_append(markdown, source=None):
        sent.append(source)

    monkeypatch.setattr(client, "append_daily_note", fake_append)
    daily = next(t for t in tools.TOOLS if t.name == "capacities_daily_note")
    asyncio.run(daily.handler({"markdown": "idea"}))
    token = brain._origin.set("Capture")
    try:
        asyncio.run(daily.handler({"markdown": "idea"}))
    finally:
        brain._origin.reset(token)
    assert sent == ["Brain", "Capture"]


def _fake_capacities(monkeypatch, recent_results, search_results):
    import httpx

    calls = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(req.url.path)
        if req.url.path == "/objects/time":
            return httpx.Response(200, json={"results": recent_results})
        if req.url.path == "/objects/search":
            return httpx.Response(200, json={"results": search_results})
        if req.url.path == "/object/markdown":
            return httpx.Response(200, json={"markdown": "- Note: call the bank"})
        return httpx.Response(404)

    monkeypatch.setattr(client, "_client", lambda: httpx.AsyncClient(base_url=client.BASE,
                                                                     transport=httpx.MockTransport(handler)))
    return calls


def test_reads_todays_daily_note(monkeypatch):
    import asyncio
    from datetime import date

    calls = _fake_capacities(monkeypatch, [
        {"id": "y", "structureId": "RootDailyNote", "title": "2026-12-05T00:00:00.000Z"},
        {"id": "t", "structureId": "RootDailyNote", "title": "2026-12-06T00:00:00.000Z"},
    ], [])
    note = asyncio.run(client.daily_note(date(2026, 12, 6)))
    assert note == {"date": "2026-12-06", "id": "t", "markdown": "- Note: call the bank"}
    assert "/objects/search" not in calls


def test_daily_note_falls_back_to_search_then_none(monkeypatch):
    import asyncio
    from datetime import date

    _fake_capacities(monkeypatch, [], [{"id": "s", "title": "2026-12-06T00:00:00.000Z"}])
    assert asyncio.run(client.daily_note(date(2026, 12, 6)))["id"] == "s"
    _fake_capacities(monkeypatch, [], [])
    assert asyncio.run(client.daily_note(date(2026, 12, 6))) == {"date": "2026-12-06", "id": None, "markdown": None}


def test_link_search_uses_the_local_copy_and_space_id(monkeypatch):
    import asyncio

    from app.core import db
    from app.plugins.capacities import links

    monkeypatch.setattr(links, "settings", lambda: SimpleNamespace(space_id="space-1"))
    db.upsert_document("capacities", "obj-1", "Reading list", "Type: Page\n\nBooks to read")
    try:
        out = asyncio.run(links.link_search("read", 5))
        assert out == [{"title": "Reading list", "url": "https://app.capacities.io/space-1/obj-1", "subtitle": "Page",
                       "kind": "capacities"}]
    finally:
        db.delete_documents("capacities")


def test_link_search_without_a_space_id_says_what_to_set(monkeypatch):
    import asyncio

    import pytest

    from app.core.errors import ConnectorError
    from app.plugins.capacities import links

    async def no_space():
        raise ConnectorError("Capacities is not configured", status=503)
    monkeypatch.setattr(links, "settings", lambda: SimpleNamespace(space_id=""))
    monkeypatch.setattr(links.client, "space_id", no_space)
    links._space.clear()
    with pytest.raises(ConnectorError, match="CAPACITIES_SPACE_ID"):
        asyncio.run(links.link_search("read", 5))
