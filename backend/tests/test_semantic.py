"""Semantic search (core/semantic.py) with a fake embedding model: concepts instead of words."""

import asyncio
import functools
import json

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.core import db, semantic
from app.core.config import get_settings
from app.main import app

# Words that mean the same thing share a dimension, so "accountant" finds "taxes".
CONCEPTS = [
    {"accountant", "taxes", "bir", "bookkeeper"},
    {"remittance", "padala", "sending", "transfer"},
    {"dentist", "teeth", "cleaning"},
    {"garden", "plants", "seeds"},
]


def fake_vector(text: str) -> list[float]:
    words = {w.strip(".,?!:").lower() for w in text.split()}
    v = [float(len(words & c)) for c in CONCEPTS]
    return v + [0.01]  # never all zero


@pytest.fixture
def fake_model(monkeypatch):
    calls = []

    async def fake_http(texts):
        calls.append(list(texts))
        return [fake_vector(t) for t in texts]

    monkeypatch.setattr(get_settings(), "embed_model", "fake-embed")
    monkeypatch.setattr(semantic, "_embed_http", fake_http)
    semantic._state.update(down_until=0.0, last_error=None)
    yield calls
    semantic._state.update(down_until=0.0, last_error=None)


def sync(fn):
    """Runs an async test (the suite has no async plugin)."""
    @functools.wraps(fn)
    def run(*args, **kwargs):
        return asyncio.run(fn(*args, **kwargs))
    return run


def clear():
    for t in ("memories", "activity", "documents", "embeddings"):
        db.execute(f"DELETE FROM {t}")


@sync
async def test_finds_memories_by_meaning_and_by_words(fake_model):
    clear()
    db.add_memory("Ana does my taxes every April", "person")
    db.add_memory("Plant tomato seeds in the garden in March")
    r = await semantic.search("an accountant")
    assert r["mode"] == "semantic"
    assert [m["text"] for m in r["memories"]] == ["Ana does my taxes every April"]
    assert r["memories"][0]["match"] == "meaning"
    r = await semantic.search("Ana taxes")
    assert r["memories"][0]["match"] == "both"


@sync
async def test_documents_snippet_and_reindex_on_change(fake_model):
    clear()
    long_text = "Groceries list.\n\n" + ("filler words here. " * 80) + "\n\nPadala fees went up at the counter."
    doc_id = db.upsert_document("capacities", "obj-1", "Money notes", long_text, url="https://example.com/1")
    db.upsert_document("notion", "page-9", "Dentist", "Teeth cleaning on Friday")
    r = await semantic.search("remittance costs", kinds=("document",))
    hit = r["documents"][0]
    assert hit["id"] == doc_id and hit["match"] == "meaning"
    assert "Padala" in hit["snippet"] and not hit["snippet"].startswith("Money notes")
    assert (await semantic.search("remittance", kinds=("document",), source="notion"))["documents"] == []

    calls = len(fake_model)
    db.upsert_document("capacities", "obj-1", "Money notes", long_text, url="https://example.com/1")
    assert await semantic.index_pending() == 0 and len(fake_model) == calls  # unchanged: no new embedding
    db.upsert_document("capacities", "obj-1", "Money notes", "Now about the garden")
    assert await semantic.index_pending() == 1
    assert (await semantic.search("plants", kinds=("document",)))["documents"][0]["id"] == doc_id


@sync
async def test_falls_back_to_keywords_when_model_fails(fake_model, monkeypatch):
    clear()
    db.add_memory("Ana does my taxes")

    async def broken(texts):
        raise httpx.ConnectError("connection refused")

    monkeypatch.setattr(semantic, "_embed_http", broken)
    r = await semantic.search("taxes")
    assert r["mode"] == "keyword" and r["memories"][0]["match"] == "words"
    assert "refused" in semantic.status()["error"]
    # While it's down, search doesn't wait on the model again.
    assert not semantic.available()
    assert (await semantic.search("accountant"))["memories"] == []


@sync
async def test_off_without_model():
    clear()
    db.add_memory("Ana does my taxes")
    assert not semantic.enabled()
    assert await semantic.index_pending() == 0
    r = await semantic.search("taxes")
    assert r["mode"] == "keyword" and r["memories"]


def test_chunks_split_long_text():
    parts = semantic.chunks("Title", "a" * 3000 + "\n\nshort end")
    assert len(parts) == 3 and parts[-1].endswith("short end") and all(p.startswith("Title\n") for p in parts)
    assert semantic.chunks("", "") == []


@sync
async def test_ollama_and_openai_requests(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "embed_model", "embeddinggemma")
    seen = []

    def handler(request: httpx.Request):
        body = json.loads(request.content)
        seen.append((str(request.url), body))
        if request.url.path.endswith("/api/embed"):
            return httpx.Response(200, json={"embeddings": [[3, 4] for _ in body["input"]]})
        return httpx.Response(200, json={"data": [{"index": i, "embedding": [0, 2]} for i in range(len(body["input"]))]})

    monkeypatch.setattr(semantic, "transport", httpx.MockTransport(handler))
    semantic._state.update(down_until=0.0, last_error=None)
    v = await semantic.embed(["hi"])
    assert seen[-1][0] == "http://host.docker.internal:11434/api/embed"
    assert seen[-1][1]["model"] == "embeddinggemma" and abs(float(v[0][0]) - 0.6) < 1e-6

    monkeypatch.setattr(s, "embed_provider", "openai_compat")
    monkeypatch.setattr(s, "embed_url", "https://embed.example.com/v1")
    v = await semantic.embed(["a", "b"])
    assert seen[-1][0] == "https://embed.example.com/v1/embeddings" and v.shape == (2, 2)


def test_routes(fake_model):
    clear()
    with TestClient(app) as c:
        c.post("/api/brain/memories", json={"text": "My bookkeeper is Ana", "kind": "person"})
        assert c.get("/api/brain/memories", params={"q": "taxes"}).json()[0]["text"] == "My bookkeeper is Ana"
        r = c.get("/api/brain/search", params={"q": "taxes", "kinds": "memory"}).json()
        assert r["mode"] == "semantic" and "activity" not in r
        st = c.get("/api/brain/index").json()
        assert st["model"] == "fake-embed" and st["items"]["memory"] == {"indexed": 1, "total": 1}
        assert c.post("/api/brain/index/run").json()["indexed"] == 0


# --- the built-in model ---

class FakeLocal:
    """Stands in for a fastembed TextEmbedding: same embed() shape, concept vectors."""
    def __init__(self):
        self.seen = []

    def embed(self, texts, batch_size=256):
        self.seen.extend(texts)
        return iter([np.asarray(fake_vector(t), dtype=np.float32) for t in texts])


@pytest.fixture
def builtin_model(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "embed_builtin", True)
    monkeypatch.setattr(s, "embed_model", "")
    fake, loads = FakeLocal(), []

    def load(name, threads):
        loads.append((name, threads))
        return fake

    monkeypatch.setattr(semantic, "_load_local", load)
    semantic._local.update(key=None, model=None, task=None)
    semantic._state.update(down_until=0.0, last_error=None)
    yield fake, loads
    semantic._local.update(key=None, model=None, task=None)
    semantic._state.update(down_until=0.0, last_error=None)
    semantic._seen_model.clear()


@sync
async def test_builtin_model_works_without_setup(builtin_model):
    fake, loads = builtin_model
    clear()
    db.add_memory("Ana does my taxes every April", "person")
    assert semantic.enabled() and semantic.builtin()
    assert semantic.model() == "builtin:intfloat/multilingual-e5-small"
    assert semantic.status()["loading"] and semantic.status()["provider"] == "builtin"
    # The first search doesn't wait for the model to download: it matches words and starts loading.
    r = await semantic.search("an accountant")
    assert r["mode"] == "keyword" and r["memories"] == []
    await asyncio.gather(*semantic._background)
    assert loads == [("intfloat/multilingual-e5-small", 2)]
    r = await semantic.search("an accountant")
    assert r["mode"] == "semantic" and r["memories"][0]["text"] == "Ana does my taxes every April"
    # e5 wants "passage: " on documents and "query: " on questions.
    assert "passage: Ana does my taxes every April" in fake.seen and "query: an accountant" in fake.seen
    st = semantic.status()
    assert st["model"] == "intfloat/multilingual-e5-small" and not st["loading"] and st["mode"] == "semantic"


@sync
async def test_builtin_load_failure_falls_back_to_words(builtin_model, monkeypatch):
    clear()
    db.add_memory("Ana does my taxes")

    def offline(name, threads):
        raise ValueError("Could not load model from any source.")

    monkeypatch.setattr(semantic, "_load_local", offline)
    assert await semantic.index_pending() == 0
    st = semantic.status()
    assert st["mode"] == "keyword" and "Could not load" in st["error"] and not st["loading"]
    assert (await semantic.search("taxes"))["memories"][0]["match"] == "words"


@sync
async def test_configured_model_wins_and_change_reindexes(builtin_model, monkeypatch):
    fake, _ = builtin_model
    clear()
    db.add_memory("Ana does my taxes")
    db.add_memory("Plant seeds in March")
    assert semantic.check_model()
    assert await semantic.index_pending() == 2
    assert {r["model"] for r in db.query("SELECT model FROM embeddings")} == {"builtin:intfloat/multilingual-e5-small"}

    async def fake_http(texts):
        return [fake_vector(t) for t in texts]

    monkeypatch.setattr(semantic, "_embed_http", fake_http)
    monkeypatch.setattr(get_settings(), "embed_model", "fake-embed")
    assert not semantic.builtin() and semantic.prefixes() == ("", "")
    assert semantic.check_model()  # the model changed: old vectors go, everything is embedded again
    assert db.query("SELECT COUNT(*) AS n FROM embeddings")[0]["n"] == 0
    assert await semantic.index_pending() == 2
    assert {r["model"] for r in db.query("SELECT model FROM embeddings")} == {"fake-embed"}
    assert not semantic.check_model()
    r = await semantic.search("accountant")
    assert r["mode"] == "semantic" and r["memories"][0]["text"] == "Ana does my taxes"


def test_builtin_off(monkeypatch):
    monkeypatch.setattr(get_settings(), "embed_builtin", False)
    monkeypatch.setattr(get_settings(), "embed_model", "")
    assert not semantic.enabled() and semantic.model() == ""


@sync
async def test_similar_finds_neighbours_of_a_document(fake_model):
    clear()
    taxes = db.upsert_document("notes", "a.md", "Filing", "My bookkeeper sends the BIR forms")
    near = db.upsert_document("capacities", "obj-2", "Accountant", "Ana handles taxes")
    db.upsert_document("notes", "b.md", "Garden", "Plant seeds in March")
    await semantic.index_pending()
    r = await semantic.similar("document", taxes)
    assert r[0] == {"kind": "document", "id": near, "score": r[0]["score"]}
    assert all(x["id"] != taxes for x in r)
    assert [x["id"] for x in await semantic.similar("document", taxes, source="notes")] == []
    assert await semantic.similar("document", 999999) is None


@sync
async def test_search_goes_ahead_while_new_items_are_being_indexed(fake_model, monkeypatch):
    clear()
    db.add_memory("Ana does my taxes every April", "person")
    await semantic.index_pending()
    real = semantic._embed_http
    release = asyncio.Event()

    async def slow_documents(texts):  # indexing hangs, questions don't
        if texts != ["bookkeeper"]:
            await release.wait()
        return await real(texts)

    monkeypatch.setattr(semantic, "_embed_http", slow_documents)
    monkeypatch.setattr(semantic, "CATCH_UP", 0.02)
    db.upsert_document("notes", "a.md", "A", "Plant seeds")
    for _ in range(2):  # the search that starts the indexing, then one that finds it under way
        r = await asyncio.wait_for(semantic.search("bookkeeper"), 2)
        assert r["mode"] == "semantic" and r["memories"][0]["text"].startswith("Ana")
        assert semantic._index_lock.locked()
    release.set()
    while semantic._index_lock.locked():
        await asyncio.sleep(0.01)
    assert (await semantic.search("garden"))["documents"][0]["ref"] == "a.md"  # nothing was lost
