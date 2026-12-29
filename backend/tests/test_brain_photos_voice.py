"""Photos and voice in the brain chat: photos go to the model and into the chat history, old photos
leave the stored conversation, and the mic's speech-to-text server route (core/voice.py)."""

import base64

import httpx
from fastapi.testclient import TestClient

from app.core import db, images, voice
from app.core.brain import brain
from app.core.brain.providers.base import TurnResult
from app.core.config import get_settings
from app.main import app

PNG = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"1" * 50).decode()
PHOTO = f"data:image/png;base64,{PNG}"


class SeeingProvider:
    """Answers with how many photos are still in the conversation it was given."""
    name = "fake"
    seen: list[int] = []

    def user_message(self, text, imgs=None):
        blocks = [{"type": "image", "source": {"type": "base64", "media_type": i.media_type, "data": i.data}} for i in imgs or []]
        return {"role": "user", "content": blocks + [{"type": "text", "text": text or "(see image)"}]} if imgs else {"role": "user", "content": text}

    async def run(self, system, context, messages, tools, execute, max_steps=12, **_):
        n = sum(1 for m in messages if isinstance(m.get("content"), list)
                for b in m["content"] if b.get("type") == "image")
        self.seen.append(n)
        messages.append({"role": "assistant", "content": "Got it."})
        return TurnResult(text="Got it.", messages=messages, tool_calls=[])


def test_chat_with_photos_keeps_them_in_history_and_drops_old_ones(monkeypatch):
    SeeingProvider.seen = []
    monkeypatch.setattr(brain, "get_provider", lambda: SeeingProvider())
    with TestClient(app) as c:
        r = c.post("/api/brain/chat", json={"images": [PHOTO]}).json()
        assert r["reply"] == "Got it." and len(r["images"]) == 1
        assert images.file(r["images"][0])
        chat = c.get(f"/api/brain/chats/{r['conversation_id']}").json()
        assert chat["title"] == "Photo"
        assert chat["messages"][0] == {"role": "user", "text": "Photo", "images": r["images"]}
        conv = r["conversation_id"]
        c.post("/api/brain/chat", json={"message": "and this one", "images": [PHOTO, PHOTO], "conversation_id": conv})
        c.post("/api/brain/chat", json={"message": "thanks", "conversation_id": conv})
    # Each turn sees only the newest message's photos: 1, then 2 (the first photo was taken out), then 2 again.
    assert SeeingProvider.seen == [1, 2, 2]
    stored = db.load_conversation(f"fake:{conv}")
    assert images.GONE in str(stored[0]["content"])


def test_chat_photo_checks():
    with TestClient(app) as c:
        assert c.post("/api/brain/chat", json={"message": " "}).status_code == 400
        assert c.post("/api/brain/chat", json={"images": [PHOTO] * 5}).status_code == 400
        assert c.post("/api/brain/chat", json={"images": [f"data:application/pdf;base64,{PNG}"]}).status_code == 400
        assert c.post("/api/brain/chat/stream", json={"images": ["not a photo"]}).status_code == 400


def test_strip_old_handles_every_provider_shape():
    msgs = [
        {"role": "user", "content": "hi", "images": [PNG]},                                         # Ollama
        {"role": "user", "content": [{"type": "text", "text": "x"},
                                     {"type": "image_url", "image_url": {"url": PHOTO}}]},          # OpenAI
        {"role": "assistant", "content": "ok"},
        {"role": "user", "content": [{"type": "image", "source": {"data": PNG}}, {"type": "text", "text": "y"}]},
    ]
    out = images.strip_old(msgs)
    assert "images" not in out[0] and images.GONE in out[0]["content"]
    assert out[1]["content"][1] == {"type": "text", "text": images.GONE}
    assert out[3] == msgs[3]  # the newest photo stays
    assert "images" in msgs[0]  # the input isn't changed


def test_transcribe_through_own_server(monkeypatch):
    seen = {}

    def handler(request: httpx.Request):
        seen["url"], seen["body"] = str(request.url), request.content
        return httpx.Response(200, json={"text": " Lunch was 350 "})

    real = httpx.AsyncClient
    monkeypatch.setattr(voice.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    with TestClient(app) as c:
        assert c.get("/health").json()["prefs"]["voice"] == "browser"
        assert c.post("/api/brain/transcribe", content=b"abc", headers={"Content-Type": "audio/webm"}).status_code == 400
        monkeypatch.setattr(get_settings(), "voice_url", "http://whisper.local/v1/")
        assert c.get("/health").json()["prefs"]["voice"] == "server"
        r = c.post("/api/brain/transcribe?lang=en-PH", content=b"abc", headers={"Content-Type": "audio/webm;codecs=opus"})
        assert r.json() == {"text": "Lunch was 350"}
        assert seen["url"] == "http://whisper.local/v1/audio/transcriptions"
        assert b'name="language"\r\n\r\nen' in seen["body"] and b"speech.webm" in seen["body"]
        assert c.post("/api/brain/transcribe", content=b"abc", headers={"Content-Type": "text/plain"}).status_code == 400
