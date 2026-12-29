from fastapi.testclient import TestClient

from app.core import automemory, db
from app.core.brain import brain
from app.core.brain.providers.base import TurnResult
from app.main import app


class Provider:
    """Answers chats with "Sure." and memory-suggestion requests with `suggest`."""
    name = "fake"

    def __init__(self, suggest="[]"):
        self.suggest, self.seen = suggest, []

    def user_message(self, text, images=None):
        return {"role": "user", "content": text}

    async def run(self, system, context, messages, tools, execute, max_steps=12):
        if max_steps == 1:  # brain.write: the suggestion request
            self.seen.append(messages[-1]["content"])
            return TurnResult(text=self.suggest, messages=messages, tool_calls=[])
        messages.append({"role": "assistant", "content": "Sure."})
        return TurnResult(text="Sure.", messages=messages, tool_calls=[])


def test_parse_is_tolerant():
    reply = '<think>hmm</think>Here you go:\n```json\n[{"text": "  Sam\'s  dentist is Dr. Cruz. ", "kind": "person"},' \
            ' {"text": "Likes tea", "kind": "weird"}, "Runs on Sundays", 3]\n```'
    assert automemory.parse(reply) == [
        {"text": "Sam's dentist is Dr. Cruz.", "kind": "person"},
        {"text": "Likes tea", "kind": "fact"},
        {"text": "Runs on Sundays", "kind": "fact"},
    ]
    assert automemory.parse("Nothing worth keeping.") == []
    assert automemory.parse("[not json]") == []


def test_transcript_marks_new_part_and_shows_remember():
    msgs = [{"role": "user", "text": "hi"}, {"role": "brain", "text": "Hello", "tools": []},
            {"role": "user", "text": "My sister is Bea"},
            {"role": "brain", "text": "Noted.", "tools": [{"name": "remember", "input": {"text": "Sister: Bea"}}]}]
    text = automemory.transcript_text(msgs, 2)
    assert text.index("EARLIER") < text.index("hi") < text.index("NEW:") < text.index("My sister is Bea")
    assert "(saved with remember: Sister: Bea)" in text


def test_quiet_chat_gets_suggestions_once_and_keep_or_skip(monkeypatch):
    fake = Provider('[{"text": "Ana is the owner\'s accountant.", "kind": "person"},'
                    ' {"text": "Prefers morning meetings.", "kind": "preference"}]')
    monkeypatch.setattr(brain, "get_provider", lambda: fake)
    with TestClient(app) as c:
        automemory._since()  # the feature "started" before this chat
        chat = c.post("/api/brain/chat", json={"message": "Ana does my taxes, and I like meetings early"}).json()
        cid = chat["conversation_id"]

        # Not quiet yet: nothing is read.
        assert c.post("/api/brain/suggestions/run", params={"idle_minutes": 60}).json()["chats"] == 0
        r = c.post("/api/brain/suggestions/run").json()
        assert r["suggested"] == 2 and "NEW:" in fake.seen[-1] and "Ana does my taxes" in fake.seen[-1]
        pending = c.get("/api/brain/suggestions").json()
        assert {p["text"] for p in pending} >= {"Ana is the owner's accountant.", "Prefers morning meetings."}
        assert all(p["chat_id"] == cid and p["chat_title"] for p in pending if p["chat_id"] == cid)
        assert any(n["source"] == "memory" for n in db.list_notifications(unread_only=True))

        # Read once: running again without new turns asks nothing.
        calls = len(fake.seen)
        assert c.post("/api/brain/suggestions/run").json()["chats"] == 0
        assert len(fake.seen) == calls

        ana = next(p for p in pending if p["text"].startswith("Ana"))
        early = next(p for p in pending if p["text"].startswith("Prefers"))
        kept = c.post(f"/api/brain/suggestions/{ana['id']}/keep", json={"text": "Ana is my accountant (taxes)."}).json()
        assert kept["text"] == "Ana is my accountant (taxes)." and kept["source"] == "suggested"
        assert any(m["id"] == kept["id"] for m in c.get("/api/brain/memories").json())
        assert c.post(f"/api/brain/suggestions/{early['id']}/skip").json()["ok"]
        assert c.post(f"/api/brain/suggestions/{early['id']}/skip").status_code == 404
        assert not any(p["chat_id"] == cid for p in c.get("/api/brain/suggestions").json())

        # The chat goes on: only the new part is read, skipped ones are listed and not suggested again.
        c.post("/api/brain/chat", json={"message": "Also, I moved to Cebu", "conversation_id": cid})
        fake.suggest = '[{"text": "Prefers morning meetings.", "kind": "preference"}, {"text": "Lives in Cebu.", "kind": "fact"}]'
        r = c.post("/api/brain/suggestions/run").json()
        assert [s["text"] for s in r["suggestions"]] == ["Lives in Cebu."]
        assert "Already skipped:\n- Prefers morning meetings." in fake.seen[-1]
        assert fake.seen[-1].index("EARLIER") < fake.seen[-1].index("NEW:") < fake.seen[-1].index("Cebu")


def test_failures_dont_retry_every_minute(monkeypatch):
    class Broken(Provider):
        async def run(self, system, context, messages, tools, execute, max_steps=12):
            if max_steps == 1:
                raise RuntimeError("no key")
            return await super().run(system, context, messages, tools, execute, max_steps)

    monkeypatch.setattr(brain, "get_provider", lambda: Broken())
    with TestClient(app) as c:
        automemory._since()
        c.post("/api/brain/chat", json={"message": "I have a dog named Max"})
        r = c.post("/api/brain/suggestions/run").json()
        assert r["error"] == "no key"
        assert c.post("/api/brain/suggestions/run").json()["chats"] == 0
        assert c.get("/api/brain/suggestions/status").json()["last_run"]["chats"] == 0
