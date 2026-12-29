"""The brain's find tool: the local copy answers, then each match is checked live (core only)."""

import asyncio

from app.core import db, find
from app.core.errors import ConnectorError
from app.core.plugin import Plugin


def _plugins(monkeypatch, live):
    p = Plugin(id="fakesrc", name="Fake", description="", live_item=live)
    monkeypatch.setattr(find, "active_plugins", lambda space=None: {"fakesrc": p})


def _seed():
    db.delete_documents("fakesrc")
    db.upsert_document("fakesrc", "a1", "Renew passport", "Renew passport\nDue: Friday", "https://x/a1", "2026-12-09")
    db.upsert_document("fakesrc", "a2", "Passport photos", "old", "https://x/a2", "2026-12-09")
    db.upsert_document("fakesrc", "a3", "Passport form", "old", "https://x/a3", "2026-12-09")


def test_local_first_then_live(monkeypatch):
    _seed()

    async def live(ref):
        if ref == "a2":
            return None                                  # completed upstream
        if ref == "a3":
            raise ConnectorError("Fake 503: down", status=503)
        return {"title": "Renew passport (new)", "url": "https://x/a1", "due": "Monday"}

    _plugins(monkeypatch, live)
    out = asyncio.run(find.find("passport"))
    by_id = {r["id"]: r for r in out["results"]}
    assert set(by_id) == {"a1", "a3"} and out["removed_as_gone"] == ["Passport photos"]
    assert by_id["a1"]["status"] == "live" and by_id["a1"]["current"]["due"] == "Monday"
    assert by_id["a1"]["title"] == "Renew passport (new)"
    assert by_id["a3"]["status"].startswith("unchecked") and "preview" in by_id["a3"]
    assert "a2" not in db.document_stamps("fakesrc")     # gone items leave the local copy


def test_404_counts_as_gone_and_check_can_be_skipped(monkeypatch):
    _seed()
    calls = []

    async def live(ref):
        calls.append(ref)
        raise ConnectorError("Fake 404", status=404)

    _plugins(monkeypatch, live)
    out = asyncio.run(find.find("passport", check_live=False))
    assert len(out["results"]) == 3 and not calls and out["results"][0]["status"] == "not checked"
    out = asyncio.run(find.find("passport form"))
    assert out["results"] == [] and out["removed_as_gone"] == ["Passport form"]


def test_nothing_local_says_to_search_the_source(monkeypatch):
    _seed()
    _plugins(monkeypatch, None)
    out = asyncio.run(find.find("zzz nothing"))
    assert out["results"] == [] and "own tool" in out["note"]
