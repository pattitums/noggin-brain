"""Writing plugin: gathering context, related notes and the writing steps (brain faked)."""

import asyncio

import pytest
from fastapi.testclient import TestClient

from app.core import db, semantic
from app.core.brain import brain
from app.core.errors import ConnectorError
from app.main import app
from app.plugins.writing import context, steps  # this file is skipped if the plugin is removed
from app.plugins.writing import settings as writing_settings


def clear():
    for t in ("memories", "documents", "embeddings"):
        db.execute(f"DELETE FROM {t}")


@pytest.fixture
def words_only(monkeypatch):
    """Search by words only, so tests don't need an embedding model."""
    monkeypatch.setattr(semantic, "ready", lambda: False)
    clear()
    yield
    clear()


def test_writing_is_listed():
    with TestClient(app) as c:
        assert "writing" in {p["id"] for p in c.get("/api/plugins").json()}
        assert [s["id"] for s in c.get("/api/writing/steps").json()] == list(steps.STEPS)


def test_link_for_each_source():
    assert context.link_for("notes", "Blog/Posts/Critical thinking.md", "Critical thinking", None) == "[[Critical thinking]]"
    assert context.link_for("notion", "p1", "Budget", "https://example.com/p1") == "[Notion: Budget](https://example.com/p1)"
    assert context.link_for("capacities", "c1", "Two meanings", None) == "Capacities: Two meanings"


def test_gather_returns_documents_and_memories(words_only):
    db.upsert_document("capacities", "c1", "Questioning why", "Asking why a thing is a thing makes ideas.", None, "2025-03-16")
    db.upsert_document("notion", "n1", "Groceries", "Rice and eggs")
    db.add_memory("Prefers why-to posts over how-to posts")
    r = asyncio.run(context.gather("why"))
    assert r["mode"] == "keyword"
    assert [i["ref"] for i in r["items"] if i["kind"] == "document"] == ["c1"]
    doc = r["items"][0]
    assert doc["link"] == "Capacities: Questioning why" and doc["excerpt"].startswith("Asking why")
    assert any(i["kind"] == "memory" for i in r["items"])
    with pytest.raises(ConnectorError):
        asyncio.run(context.gather("  "))


def test_related_needs_an_indexed_item(words_only):
    with pytest.raises(ConnectorError):
        asyncio.run(context.related("Nowhere.md"))
    db.upsert_document("notes", "Blog/A.md", "A", "text")
    r = asyncio.run(context.related("Blog/A.md"))
    assert r["items"] == [] and "off" in r["note"]


def test_run_builds_material_and_returns_the_section(words_only, monkeypatch):
    db.upsert_document("notes", "Blog/Why.md", "Why", "Questioning why a thing is a thing.")
    seen = {}

    async def fake_compose(instructions, material, task="write", tier=None):
        seen.update(instructions=instructions, material=material, task=task)
        return {"text": "## Thinking map\n- a claim — [[Why]]", "model": "fake", "model_label": "Fake"}

    monkeypatch.setattr(brain, "compose", fake_compose)
    with TestClient(app) as c:
        r = c.post("/api/writing/run", json={"step": "mine", "title": "Questioning", "text": "seed", "topic": "why"}).json()
    assert r["section"] == "Thinking map" and r["markdown"].startswith("## Thinking map")
    assert r["sources"][0]["link"] == "[[Why]]" and r["model"] == "Fake"
    assert seen["task"] == "writing_mine"
    assert "you do not supply the substance" in seen["instructions"]
    assert "{owner}" not in seen["instructions"] and "{owner}" not in seen["material"]
    assert "cite as: [[Why]]" in seen["material"] and "# The piece: Questioning" in seen["material"]

    seen.clear()
    asyncio.run(steps.run("sharpen", "Questioning", "## Draft\ntext"))
    assert "Sources on" not in seen["material"]  # review steps read only the piece


def test_unknown_step_and_own_prompts(words_only, monkeypatch, tmp_path):
    with pytest.raises(ConnectorError):
        asyncio.run(steps.run("publish", "t", "x"))
    (tmp_path / "ship.md").write_text("My own ship prompt for {owner}.")
    monkeypatch.setenv("WRITING_PROMPTS_DIR", str(tmp_path))
    writing_settings.settings.cache_clear()
    try:
        p = steps.prompt("ship")
        assert "My own ship prompt" in p and "you do not supply the substance" in p  # built-in rule kept
        assert "Thinking map" in steps.prompt("mine")  # no own file: built-in
    finally:
        writing_settings.settings.cache_clear()
