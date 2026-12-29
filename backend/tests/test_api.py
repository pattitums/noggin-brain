from fastapi.testclient import TestClient

from app.core.brain import brain
from app.core.brain.providers.base import TurnResult
from app.main import app


def test_health_and_memories():
    with TestClient(app) as c:
        assert c.get("/health").json()["ok"]
        c.post("/api/brain/memories", json={"text": "Ana is my accountant", "kind": "person"})
        hits = c.get("/api/brain/memories", params={"q": "accountant"}).json()
        assert hits and hits[0]["kind"] == "person"


def test_brain_chat_runs_tools_and_keeps_history(monkeypatch):
    class FakeProvider:
        name = "fake"

        def user_message(self, text, images=None):
            return {"role": "user", "content": text}

        async def run(self, system, context, messages, tools, execute, max_steps=12):
            out = await execute("remember", {"text": "My sister is Bea", "kind": "person"})
            messages.append({"role": "assistant", "content": "Noted."})
            return TurnResult(text="Noted.", messages=messages, tool_calls=[{"name": "remember", "result": out}])

    monkeypatch.setattr(brain, "get_provider", lambda: FakeProvider())
    with TestClient(app) as c:
        r = c.post("/api/brain/chat", json={"message": "My sister is Bea"}).json()
        assert r["reply"] == "Noted."
        assert "Bea" in brain.build_context()
        r2 = c.post("/api/brain/chat", json={"message": "again", "conversation_id": r["conversation_id"]}).json()
        assert r2["conversation_id"] == r["conversation_id"]


def test_chat_history_list_open_rename_delete(monkeypatch):
    class FakeProvider:
        name = "fake"

        def user_message(self, text, images=None):
            return {"role": "user", "content": text}

        async def run(self, system, context, messages, tools, execute, max_steps=12):
            messages.append({"role": "assistant", "content": "Sure."})
            return TurnResult(text="Sure.", messages=messages, tool_calls=[{"name": "remember", "input": {"text": "x"}, "result": "ok"}])

    monkeypatch.setattr(brain, "get_provider", lambda: FakeProvider())
    with TestClient(app) as c:
        r = c.post("/api/brain/chat", json={"message": "Plan the trip to Baguio"}).json()
        c.post("/api/brain/chat", json={"message": "And the budget?", "conversation_id": r["conversation_id"]})
        listed = c.get("/api/brain/chats").json()
        mine = next(x for x in listed if x["id"] == r["conversation_id"])
        assert mine["title"] == "Plan the trip to Baguio" and mine["messages"] == 4
        assert any(x["id"] == mine["id"] for x in c.get("/api/brain/chats", params={"q": "budget"}).json())
        full = c.get(f"/api/brain/chats/{mine['id']}").json()
        assert [m["role"] for m in full["messages"]] == ["user", "brain", "user", "brain"]
        assert full["messages"][1]["tools"][0]["name"] == "remember"
        assert c.patch(f"/api/brain/chats/{mine['id']}", json={"title": "Baguio"}).json()["title"] == "Baguio"
        c.delete(f"/api/brain/chats/{mine['id']}")
        assert c.get(f"/api/brain/chats/{mine['id']}").status_code == 404


def test_transcript_from_stored_messages():
    from app.core import db
    stored = [
        {"role": "user", "content": [{"type": "text", "text": "<context>\nnow\n</context>"}, {"type": "text", "text": "Hi"}]},
        {"role": "assistant", "content": [{"type": "thinking", "thinking": "..."},
                                          {"type": "tool_use", "id": "t1", "name": "notes_search", "input": {"q": "a"}}]},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "[]"}]},
        {"role": "assistant", "content": [{"type": "text", "text": "Nothing found."}]},
        {"role": "user", "content": "Ok"},
        {"role": "assistant", "content": None, "tool_calls": [{"function": {"name": "x", "arguments": "{\"a\": 1}"}}]},
        {"role": "tool", "content": "done"},
        {"role": "assistant", "content": "Done."},
    ]
    t = db.transcript_from_messages(stored)
    assert t == [{"role": "user", "text": "Hi"},
                 {"role": "brain", "text": "Nothing found.", "tools": [{"name": "notes_search", "input": {"q": "a"}}]},
                 {"role": "user", "text": "Ok"},
                 {"role": "brain", "text": "Done.", "tools": [{"name": "x", "input": {"a": 1}}]}]


def test_old_chats_are_backfilled():
    from app.core import db
    db.save_conversation("anthropic:old123", [{"role": "user", "content": "Old question"},
                                              {"role": "assistant", "content": [{"type": "text", "text": "Old answer"}]}])
    db._backfilled = False
    db.execute("DELETE FROM kv WHERE key = 'chats_backfilled'")
    chat = db.get_chat("old123")
    assert chat["title"] == "Old question" and chat["messages"][1]["text"] == "Old answer"
    assert db.kv_get("chats_backfilled")


def test_health_gives_feedback_url(monkeypatch):
    from app.core.config import get_settings
    with TestClient(app) as c:
        assert c.get("/health").json()["feedback_url"].startswith("https://github.com/")
        monkeypatch.setattr(get_settings(), "feedback_url", "https://github.com/example/kms/")
        assert c.get("/health").json()["feedback_url"] == "https://github.com/example/kms"
        monkeypatch.setattr(get_settings(), "feedback_url", "")
        assert c.get("/health").json()["feedback_url"] == ""
