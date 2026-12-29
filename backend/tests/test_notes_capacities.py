"""Capacities objects in the Notes tab, beside the notes folders, each marked with where it's from."""

import asyncio
from types import SimpleNamespace

import pytest

from app.core import db
from app.core.errors import ConnectorError
from app.plugins.capacities import client, links
from app.plugins.notes import elsewhere, routes, vault
from app.plugins.notes import settings as notes_settings


@pytest.fixture
def both(tmp_path, monkeypatch):
    (tmp_path / "Journal").mkdir()
    (tmp_path / "Journal" / "Ferry ideas.md").write_text("Ferry routes for the trip.\n")
    monkeypatch.setenv("NOTES_ROOT", str(tmp_path))
    monkeypatch.setattr(links, "settings", lambda: SimpleNamespace(space_id="space-1"))
    notes_settings.settings.cache_clear()
    monkeypatch.setattr(elsewhere, "plugin_ready", lambda pid: pid == "capacities")
    db.execute("DELETE FROM documents WHERE source = 'capacities'")
    db.upsert_document("capacities", "obj-1", "Ferry schedule", "Type: Page\n\n# Ferry schedule\n\nBoats at 6.",
                       None, "2026-12-01T02:00:00+00:00")
    vault.sync(force=True)
    yield tmp_path
    db.execute("DELETE FROM documents WHERE source = 'capacities'")
    notes_settings.settings.cache_clear()


def test_sources_list_each_kind_of_note(both):
    out = asyncio.run(routes.sources())
    assert [(k["kind"], k["label"], k["notes"]) for k in out["kinds"]] == [("noggin", "Noggin", 1),
                                                                         ("capacities", "Capacities", 1)]


def test_search_mixes_folders_and_capacities_and_filters_by_kind(both):
    hits = asyncio.run(routes.search(q="ferry"))
    assert [(h["kind"], h["title"]) for h in hits] == [("noggin", "Ferry ideas"), ("capacities", "Ferry schedule")]
    cap = hits[1]
    assert cap["path"] == "capacities:obj-1" and cap["folder"] == "Page" and cap["read_only"]
    assert cap["url"] == "https://app.capacities.io/space-1/obj-1"
    assert [h["kind"] for h in asyncio.run(routes.search(q="ferry", kind="capacities"))] == ["capacities"]
    assert [h["kind"] for h in asyncio.run(routes.search(q="ferry", kind="noggin"))] == ["noggin"]
    assert [h["kind"] for h in asyncio.run(routes.search(q="ferry", source="Journal"))] == ["noggin"]


def test_capacities_off_shows_only_folders(both, monkeypatch):
    monkeypatch.setattr(elsewhere, "plugin_ready", lambda pid: False)
    assert [h["kind"] for h in asyncio.run(routes.search(q="ferry"))] == ["noggin"]
    assert [k["kind"] for k in asyncio.run(routes.sources())["kinds"]] == ["noggin"]
    with pytest.raises(ConnectorError):
        asyncio.run(routes.read("capacities:obj-1"))


def test_open_a_capacities_note_read_only_with_offline_fallback(both, monkeypatch):
    async def live(ref):
        return "# Ferry schedule\n\nBoats at 7 now."
    monkeypatch.setattr(client, "get_markdown", live)
    n = asyncio.run(routes.read("capacities:obj-1"))
    assert n["kind"] == "capacities" and n["read_only"] and not n["offline"]
    assert n["title"] == "Ferry schedule" and "Boats at 7" in n["body"]

    async def down(ref):
        raise ConnectorError("Capacities is down", status=502)
    monkeypatch.setattr(client, "get_markdown", down)
    n = asyncio.run(routes.read("capacities:obj-1"))
    assert n["offline"] and n["body"].startswith("# Ferry schedule") and "Boats at 6" in n["body"]


def test_capacities_daily_note_stops_being_the_default_when_noggin_keeps_notes(monkeypatch):
    from app.plugins import capacities
    from app.plugins.notes import vault
    monkeypatch.setattr(capacities, "plugin_ready", lambda pid: pid == "notes")
    monkeypatch.setattr(vault, "writable_default", lambda: "Personal")
    assert "(the default)" not in capacities.daily_rule()
    monkeypatch.setattr(vault, "writable_default", lambda: None)
    assert "(the default)" in capacities.daily_rule()
