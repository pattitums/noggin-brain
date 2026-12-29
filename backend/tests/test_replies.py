"""Editing memories (undoable) and replying to a memory or a log entry so the brain fixes it (core/replies.py)."""

import asyncio
import json

from fastapi.testclient import TestClient

from app.core import changes, db, replies
from app.core.brain import brain
from app.core.brain.providers.base import TurnResult
from app.core.config import get_settings
from app.main import app


def test_edit_memory_keeps_search_in_sync_and_can_be_undone():
    m = db.add_memory("Zorabel is my accountant", "person")
    db.execute("INSERT INTO embeddings(kind, item_id, chunk, model, text, vector) VALUES ('memory', ?, 0, 'm', 't', x'00')",
               (m["id"],))
    with TestClient(app) as client:
        out = client.patch(f"/api/brain/memories/{m['id']}", json={"text": "Quintessa is my accountant"}).json()
        assert out["text"] == "Quintessa is my accountant" and out["kind"] == "person"
        # Words search finds the new text, not the old; the old vectors are gone so it is re-embedded.
        assert m["id"] in [r["id"] for r in db.search_memories("Quintessa")]
        assert m["id"] not in [r["id"] for r in db.search_memories("Zorabel")]
        assert not db.query("SELECT 1 FROM embeddings WHERE kind = 'memory' AND item_id = ?", (m["id"],))
        [c] = [c for c in client.get("/api/brain/changes").json() if c["tool"] == "memory_update"][:1]
        assert c["via"] == "Dashboard" and c["can_undo"] and c["summary"] == "memory update: Quintessa is my accountant"
        undone = client.post("/api/brain/changes/undo", json={"ids": [c["id"]]}).json()
        assert undone[0]["status"] == "undone"
        assert db.get_memory(m["id"])["text"] == "Zorabel is my accountant"
        assert client.patch(f"/api/brain/memories/{m['id']}", json={"text": "  "}).status_code == 400
        assert client.patch("/api/brain/memories/999999", json={"text": "x"}).status_code == 404


def test_forget_from_the_dashboard_can_be_undone_with_the_same_id():
    m = db.add_memory("Gym on Tuesdays", "event")
    with TestClient(app) as client:
        assert client.delete(f"/api/brain/memories/{m['id']}").json() == {"ok": True}
        assert db.get_memory(m["id"]) is None
        c = next(c for c in client.get("/api/brain/changes").json() if c["tool"] == "memory_forget")
        assert c["status"] == "done"  # the dashboard asks no one: it isn't held
        client.post("/api/brain/changes/undo", json={"ids": [c["id"]]})
        back = db.get_memory(m["id"])
        assert back["text"] == "Gym on Tuesdays" and back["kind"] == "event"


def test_brain_context_lists_memory_ids():
    m = db.add_memory("Prefers window seats", "preference")
    assert f"#{m['id']} [preference] Prefers window seats" in brain.build_context()


class Model:
    """A fake model that makes scripted tool calls and records the system note it got."""

    def __init__(self, calls, seen):
        self.name, self.model, self.calls, self.seen = "fake", "claude-opus-5-5", calls, seen

    def user_message(self, text, images=None):
        return {"role": "user", "content": text}

    async def run(self, system, context, messages, tool_defs, execute, max_steps=12, emit=None):
        self.seen.append(system)
        made = []
        for name, args in self.calls:
            out = await execute(name, args)
            made.append({"name": name, "input": args, "result": out, "ok": True})
        return TurnResult(text="Fixed it.", messages=messages, tool_calls=made)


def test_reply_to_a_memory_updates_it_and_is_a_chat(monkeypatch):
    m = db.add_memory("Mia lives in Manila", "person")
    seen = []
    monkeypatch.setattr(brain, "get_provider",
                        lambda: Model([("memory_update", {"id": m["id"], "text": "Mia lives in Cebu"})], seen))
    with TestClient(app) as client:
        r = client.post("/api/brain/reply", json={"kind": "memory", "id": m["id"],
                                                    "message": "she moved to Cebu"}).json()
    assert r["reply"] == "Fixed it." and db.get_memory(m["id"])["text"] == "Mia lives in Cebu"
    assert "REPLY TO A SAVED ITEM" in seen[0] and "Mia lives in Manila" in seen[0] and "{owner}" not in seen[0]
    assert r["changes"][0]["status"] == "done" and r["changes"][0]["can_undo"]
    chat = db.get_chat(r["conversation_id"])
    assert chat["title"].startswith("Reply: Mia lives in Manila")


def test_reply_to_a_capture_sees_what_was_filed(monkeypatch):
    # A capture that filed something through a tool: the change is recorded and kept in the log entry.
    m = db.add_memory("placeholder", "fact")
    seen = []
    monkeypatch.setattr(brain, "get_provider",
                        lambda: Model([("memory_update", {"id": m["id"], "text": "Lunch was 500"})], seen))
    out = asyncio.run(brain.chat("lunch 350", "cap1", persist=False, origin="Capture"))
    made = [{"space": c["space"], "id": c["id"]} for c in out["changes"]]
    db.log_activity("capture", "dashboard", "lunch 350 → Logged 350 lunch", {"tools": ["memory_update"], "changes": made})
    entry = db.query("SELECT id FROM activity WHERE source = 'capture' ORDER BY id DESC LIMIT 1")[0]

    note, title = replies.context("activity", entry["id"])
    assert "lunch 350 → Logged 350 lunch" in note and f"change {made[0]['id']}: memory_update" in note
    assert '"text": "Lunch was 500"' in note and title == "Reply: lunch 350"

    monkeypatch.setattr(brain, "get_provider", lambda: Model([], seen))
    with TestClient(app) as client:
        r = client.post("/api/brain/reply", json={"kind": "activity", "id": entry["id"], "message": "actually 500"})
        assert r.status_code == 200
        assert client.post("/api/brain/reply", json={"kind": "activity", "id": 999999, "message": "x"}).status_code == 404
        assert client.post("/api/brain/reply", json={"kind": "chat", "id": 1, "message": "x"}).status_code == 400
        assert client.post("/api/brain/reply", json={"kind": "memory", "id": m["id"], "message": " "}).status_code == 400


def test_a_forget_asked_for_in_a_reply_waits_for_ok(monkeypatch):
    monkeypatch.setattr(get_settings(), "brain_confirm_deletes", True)
    m = db.add_memory("Old phone number 0917", "fact")
    seen = []
    monkeypatch.setattr(brain, "get_provider", lambda: Model([("memory_forget", {"id": m["id"]})], seen))
    r = asyncio.run(replies.reply("memory", m["id"], "forget this"))
    assert r["changes"][0]["status"] == "pending" and db.get_memory(m["id"])
    done = asyncio.run(changes.confirm([r["changes"][0]["id"]]))
    assert done[0]["status"] == "done" and db.get_memory(m["id"]) is None
    assert json.loads(json.dumps(done))  # plain data for the dashboard


def test_reply_to_a_capture_shows_its_kept_photo(monkeypatch):
    from app.core import images
    from app.core.brain.providers.base import Image
    seen = {}

    async def fake_chat(message, conversation_id=None, images=None, instructions=None, **kw):
        seen.update(images=images, instructions=instructions)
        return {"conversation_id": "r1", "reply": "Fixed it.", "tool_calls": [], "changes": []}

    monkeypatch.setattr(brain, "chat", fake_chat)
    refs = images.keep([Image("image/jpeg", "aGVsbG8=")])
    db.log_activity("capture", "dashboard", "1 image(s) → Logged 50 lunch", {"tools": [], "images": refs})
    entry = db.query("SELECT id FROM activity WHERE source = 'capture' ORDER BY id DESC LIMIT 1")[0]
    asyncio.run(replies.reply("activity", entry["id"], "that was 500"))
    assert seen["images"][0].data == "aGVsbG8=" and "photo from this capture is attached" in seen["instructions"]
    # Once the photo is gone, the brain is told so instead.
    (images.folder() / refs[0]).unlink()
    asyncio.run(replies.reply("activity", entry["id"], "that was 500"))
    assert seen["images"] is None and "no longer kept" in seen["instructions"]
