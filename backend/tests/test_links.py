"""Core link search: the [[ picker asks every plugin that offers link targets."""

import asyncio

from fastapi.testclient import TestClient

from app.core import db, links
from app.core import plugin as plugin_mod
from app.core.plugin import Plugin, Status
from app.main import app


def _fake(pid, items=None, fail=None, state="ready", slow=False):
    async def search(q, limit):
        if slow:
            await asyncio.sleep(1)
        if fail:
            raise RuntimeError(fail)
        return [i for i in items if q.lower() in i["title"].lower()][:limit]
    return Plugin(id=pid, name=pid.title(), description="", status=lambda: Status(state), link_search=search)


def test_results_from_every_source_take_turns(monkeypatch):
    birds = _fake("birds", [{"title": f"Heron {i}", "url": f"https://birds.example/{i}"} for i in range(4)])
    trees = _fake("trees", [{"title": "Heron tree", "url": "https://trees.example/1", "wikilink": "Heron tree",
                             "scope": "Garden", "kind": "garden", "label": "Garden notes"}, {"title": "No link at all"}])
    off = _fake("off", [{"title": "Heron", "url": "https://off.example"}], state="needs_setup")
    broken = _fake("broken", fail="upstream down")
    monkeypatch.setattr(plugin_mod, "_loaded", {p.id: p for p in (birds, trees, off, broken)})

    out = asyncio.run(links.search("heron", limit=4))
    assert [r["title"] for r in out["results"]] == ["Heron 0", "Heron tree", "Heron 1", "Heron 2"]
    # A plugin holding several kinds of item names the kind; its label stands in for the plugin's name.
    assert out["results"][1] == {"source": "trees", "source_name": "Garden notes", "kind": "garden", "title": "Heron tree",
                                 "subtitle": "", "url": "https://trees.example/1", "wikilink": "Heron tree",
                                 "scope": "Garden"}
    assert out["results"][0]["source_name"] == "Birds" and out["results"][0]["kind"] is None
    assert [s["id"] for s in out["sources"]] == ["birds", "trees", "broken"]  # not set up: not asked
    assert out["errors"] == ["Broken: upstream down"]


def test_slow_source_is_left_out(monkeypatch):
    slow = _fake("slow", [{"title": "Heron", "url": "https://slow.example"}], slow=True)
    monkeypatch.setattr(plugin_mod, "_loaded", {"slow": slow})
    monkeypatch.setattr(links, "TIMEOUT", 0.05)
    out = asyncio.run(links.search("heron"))
    assert out["results"] == [] and out["errors"] == ["Slow took too long"]


def test_links_route(monkeypatch):
    birds = _fake("birds", [{"title": "Kingfisher", "url": "https://birds.example/k"}])
    monkeypatch.setattr(plugin_mod, "_loaded", {"birds": birds})
    r = TestClient(app).get("/api/links", params={"q": "king"})
    assert r.status_code == 200
    assert r.json()["results"][0]["url"] == "https://birds.example/k"


def test_find_documents_prefers_titles_then_word_prefixes():
    db.upsert_document("picker", "a", "Garden plans", "Beds and compost")
    db.upsert_document("picker", "b", "Plans for the garden shed", "Wood")
    db.upsert_document("picker", "c", "Shopping", "Seeds for the gardening season")
    db.upsert_document("other", "d", "Garden", "Not this source")
    assert [r["ref"] for r in db.find_documents("picker", "garden")] == ["a", "b", "c"]
    assert [r["ref"] for r in db.find_documents("picker", "compo")] == ["a"]
    assert db.find_documents("picker", "garden", limit=1)[0]["head"] == "Beds and compost"
    assert {r["ref"] for r in db.find_documents("picker", "")} == {"a", "b", "c"}
    assert db.find_documents("picker", '100% "odd_" chars') == []
    db.delete_documents("picker")
    db.delete_documents("other")
