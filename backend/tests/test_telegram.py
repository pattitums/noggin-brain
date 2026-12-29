import asyncio
import json
import logging
from types import SimpleNamespace

import httpx
from fastapi.testclient import TestClient

from app.core import db
from app.main import app
from app.plugins.telegram import bot, client, routes  # noqa: F401  (this file is skipped if the plugin is removed)
from app.plugins import telegram as telegram_plugin

TOKEN = "123456:TEST-token_abc"
OWNER = 111
STRANGER = 999


class FakeTelegram:
    """Stands in for api.telegram.org: records the methods called and answers like the Bot API."""

    def __init__(self, updates=None):
        self.calls = []
        self.updates = updates or []

    def sent(self):
        return [c[1] for c in self.calls if c[0] == "sendMessage"]

    def __call__(self, req: httpx.Request) -> httpx.Response:
        if req.url.path.startswith("/file/"):
            return httpx.Response(200, content=b"\xff\xd8fakejpeg")
        method = req.url.path.rsplit("/", 1)[-1]
        body = json.loads(req.content or b"{}")
        self.calls.append((method, body))
        if method == "getUpdates":
            out = [u for u in self.updates if u["update_id"] >= (body.get("offset") or 0)]
            return httpx.Response(200, json={"ok": True, "result": out})
        if method == "getFile":
            return httpx.Response(200, json={"ok": True, "result": {"file_path": "photos/a.jpg", "file_size": 10}})
        if method == "getMe":
            return httpx.Response(200, json={"ok": True, "result": {"username": "my_kms_bot"}})
        if method == "sendMessage":
            return httpx.Response(200, json={"ok": True, "result": {"message_id": 1000 + len(self.calls)}})
        return httpx.Response(200, json={"ok": True, "result": True})


def _setup(monkeypatch, chat_id=str(OWNER), mode="chat", notifications=True, updates=None):
    fake = FakeTelegram(updates)
    s = SimpleNamespace(bot_token=TOKEN, chat_id=chat_id, mode=mode, notifications=notifications)
    for mod in (bot, client, routes):
        monkeypatch.setattr(mod, "settings", lambda: s)
    monkeypatch.setattr(telegram_plugin, "settings", lambda: s)
    monkeypatch.setattr(client, "_client", lambda timeout=20: httpx.AsyncClient(
        base_url=client.BASE, transport=httpx.MockTransport(fake)))
    brain_calls = []

    async def fake_chat(message, conversation_id=None, images=None, instructions=None, persist=True, **kw):
        brain_calls.append({"message": message, "conversation_id": conversation_id, "images": images or [],
                            "instructions": instructions, "persist": persist, **kw})
        return {"conversation_id": conversation_id or "conv-1", "reply": "Filed it.",
                "tool_calls": [{"name": "todoist_add", "input": {}, "ok": True}],
                "failed": [], "model": "test-model"}

    monkeypatch.setattr(bot.brain, "chat", fake_chat)
    db.kv_set(bot.CHAT_KEY, "")
    return fake, brain_calls


def _msg(text=None, chat=OWNER, **extra):
    m = {"message_id": 5, "chat": {"id": chat, "type": "private"}, **extra}
    if text is not None:
        m["text"] = text
    return {"update_id": 1, "message": m}


def test_telegram_is_listed():
    with TestClient(app) as c:
        assert "telegram" in {p["id"] for p in c.get("/api/plugins").json()}


def test_tells_a_new_owner_their_chat_id(monkeypatch):
    fake, brain_calls = _setup(monkeypatch, chat_id="")
    asyncio.run(bot.handle(_msg("hi", chat=STRANGER)))
    assert brain_calls == []
    assert "999" in fake.sent()[0]["text"]
    assert db.kv_get(bot.STRANGER_KEY) == "999"
    assert "999" in telegram_plugin.status().detail


def test_ignores_other_chats_once_set(monkeypatch):
    fake, brain_calls = _setup(monkeypatch)
    asyncio.run(bot.handle(_msg("what's my balance?", chat=STRANGER)))
    assert brain_calls == [] and fake.sent() == []


def test_owner_message_goes_to_the_brain_and_keeps_the_chat(monkeypatch):
    fake, brain_calls = _setup(monkeypatch)
    asyncio.run(bot.handle(_msg("what's on today?")))
    asyncio.run(bot.handle(_msg("and tomorrow?")))
    assert [c["persist"] for c in brain_calls] == [True, True]
    assert brain_calls[1]["conversation_id"] == "conv-1"  # the second message continues the first chat
    assert "Telegram" in brain_calls[0]["instructions"]
    assert fake.sent()[0] == {"chat_id": OWNER, "text": "Filed it.",
                              "reply_parameters": {"message_id": 5, "allow_sending_without_reply": True}}
    assert any(c["id"] == "conv-1" for c in db.list_chats())
    asyncio.run(bot.handle(_msg("/new")))
    asyncio.run(bot.handle(_msg("hello")))
    assert brain_calls[2]["conversation_id"] in (None, "")


def test_capture_command_files_without_a_chat(monkeypatch):
    fake, brain_calls = _setup(monkeypatch)
    asyncio.run(bot.handle(_msg("/c lunch 250")))
    call = brain_calls[0]
    assert call["persist"] is False and call["task"] == "capture" and "lunch 250" in call["message"]
    assert "CAPTURE MODE" in call["instructions"]
    rows = db.query("SELECT action FROM activity WHERE source = 'capture' ORDER BY id DESC LIMIT 1")
    assert rows[0]["action"] == "telegram"


def test_capture_mode_setting(monkeypatch):
    _, brain_calls = _setup(monkeypatch, mode="capture")
    asyncio.run(bot.handle(_msg("dentist friday 3pm")))
    asyncio.run(bot.handle(_msg("/ask what's on friday?")))
    assert [c["persist"] for c in brain_calls] == [False, True]
    assert brain_calls[1]["message"] == "what's on friday?"


def test_photo_is_sent_to_the_brain(monkeypatch):
    fake, brain_calls = _setup(monkeypatch)
    photo = [{"file_id": "small", "width": 90, "height": 90, "file_size": 1000},
             {"file_id": "big", "width": 1280, "height": 960, "file_size": 90000}]
    asyncio.run(bot.handle(_msg(photo=photo, caption="grocery receipt")))
    assert ("getFile", {"file_id": "big"}) in fake.calls
    assert brain_calls[0]["message"] == "grocery receipt"
    assert brain_calls[0]["images"][0].media_type == "image/jpeg"


def test_failed_steps_are_listed(monkeypatch):
    fake, _ = _setup(monkeypatch)

    async def failing(message, conversation_id=None, **kw):
        return {"conversation_id": "c2", "reply": "Tried.", "tool_calls": [],
                "failed": [{"name": "todoist_add", "error": "Todoist 401"}]}

    monkeypatch.setattr(bot.brain, "chat", failing)
    asyncio.run(bot.handle(_msg("todo: call the plumber")))
    assert "Didn't go through" in fake.sent()[0]["text"] and "Todoist 401" in fake.sent()[0]["text"]


def test_unknown_command_and_voice(monkeypatch):
    fake, brain_calls = _setup(monkeypatch)
    asyncio.run(bot.handle(_msg("/frobnicate")))
    asyncio.run(bot.handle(_msg(voice={"file_id": "v"})))
    assert brain_calls == []
    assert "/help" in fake.sent()[0]["text"] and "voice" in fake.sent()[1]["text"]


def test_poll_once_moves_the_offset(monkeypatch):
    fake, brain_calls = _setup(monkeypatch, updates=[{**_msg("one"), "update_id": 41},
                                                     {**_msg("two"), "update_id": 42}])
    db.kv_set(bot.OFFSET_KEY, "")
    assert asyncio.run(bot.poll_once()) == 2
    assert db.kv_get(bot.OFFSET_KEY) == "43"
    assert asyncio.run(bot.poll_once()) == 0  # nothing handled twice
    assert len(brain_calls) == 2


def test_forwards_new_notifications(monkeypatch):
    fake, _ = _setup(monkeypatch)
    db.notify("reminders", "Old reminder", key="tg-old")
    db.execute("DELETE FROM kv WHERE key = ?", (bot.NOTIFIED_KEY,))
    assert asyncio.run(bot.forward_notifications()) == 0  # the first look only sets the starting point
    db.notify("reminders", "Electricity bill due", "Pay by the 15th", key="tg-new")
    assert asyncio.run(bot.forward_notifications()) == 1
    assert fake.sent()[0]["text"] == "Electricity bill due\n\nPay by the 15th"
    assert asyncio.run(bot.forward_notifications()) == 0


def test_long_replies_are_split():
    parts = client.split("word " * 2000)
    assert len(parts) == 3 and all(len(p) <= client.LIMIT for p in parts)


def test_token_is_masked_in_logs():
    record = logging.LogRecord("httpx", logging.INFO, "", 0, 'HTTP Request: %s %s', ("POST",
                               httpx.URL(f"https://api.telegram.org/bot{TOKEN}/getUpdates")), None)
    for f in logging.getLogger("httpx").filters:
        f.filter(record)
    assert TOKEN not in record.getMessage() and "bot***/getUpdates" in record.getMessage()


def test_status_and_test_routes(monkeypatch):
    fake, _ = _setup(monkeypatch)
    monkeypatch.setattr(telegram_plugin.plugin, "background", [])  # no live polling against the fake
    with TestClient(app) as c:
        assert c.get("/api/telegram/status").json()["bot"] == "my_kms_bot"
        assert c.post("/api/telegram/test").json() == {"sent": 1}
    assert fake.sent()[-1]["chat_id"] == "111"


def test_held_changes_get_confirm_buttons(monkeypatch):
    fake, _ = _setup(monkeypatch)

    async def holding(message, conversation_id=None, **kw):
        return {"conversation_id": "c3", "reply": "Delete it?", "tool_calls": [], "failed": [],
                "changes": [{"id": 7, "status": "pending", "summary": "Delete task Water the plants"}]}

    monkeypatch.setattr(bot.brain, "chat", holding)
    asyncio.run(bot.handle(_msg("delete the plants task")))
    sent = fake.sent()[0]
    assert "Waiting for your OK" in sent["text"]
    assert sent["reply_markup"]["inline_keyboard"][0][0]["callback_data"] == "ok:7"

    seen = []

    async def fake_confirm(ids):
        seen.append(ids)
        return [{"id": 7, "status": "done", "summary": "Delete task Water the plants", "error": None}]

    monkeypatch.setattr(bot.changes, "confirm", fake_confirm)
    press = {"id": "cb1", "data": "ok:7", "from": {"id": OWNER},
             "message": {"message_id": 9, "chat": {"id": OWNER}}}
    asyncio.run(bot.handle({"update_id": 2, "callback_query": press}))
    assert seen == [[7]]
    assert "Done: Delete task Water the plants" in fake.sent()[-1]["text"]
    assert any(c[0] == "editMessageReplyMarkup" for c in fake.calls)
    # a stranger's press does nothing
    asyncio.run(bot.handle({"update_id": 3, "callback_query": {**press, "message": {"message_id": 9,
                                                                                       "chat": {"id": STRANGER}}}}))
    assert seen == [[7]]


def test_reply_to_a_capture_answer_fixes_it_with_the_photo(monkeypatch):
    fake, brain_calls = _setup(monkeypatch)
    photo = [{"file_id": "big", "width": 1280, "height": 960, "file_size": 90000}]
    asyncio.run(bot.handle(_msg(photo=photo, caption="/c receipt")))
    entry = db.query("SELECT id, payload FROM activity WHERE source = 'capture' ORDER BY id DESC LIMIT 1")[0]
    assert len(json.loads(entry["payload"])["images"]) == 1  # the photo is kept for replies
    sent_id = 1000 + len(fake.calls)  # my answer was the last call (FakeTelegram numbers it so)
    # The owner replies to my answer: the brain gets the capture as a note and the photo again.
    reply = {"update_id": 2, "message": {"message_id": 6, "chat": {"id": OWNER, "type": "private"},
                                         "text": "that was 500, not 50", "reply_to_message": {"message_id": sent_id}}}
    asyncio.run(bot.handle(reply))
    fix = brain_calls[-1]
    assert fix["message"] == "that was 500, not 50" and "REPLY TO A SAVED ITEM" in fix["instructions"]
    assert fix["images"][0].media_type == "image/jpeg" and "attached" in fix["instructions"]
    assert fix["persist"] is True  # a saved reply thread, not a capture
    # A plain message that isn't a reply is still a normal chat.
    asyncio.run(bot.handle(_msg("hello")))
    assert "REPLY TO A SAVED ITEM" not in (brain_calls[-1]["instructions"] or "")
