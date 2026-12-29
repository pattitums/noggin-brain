"""The Telegram bot: reads the owner's messages by long polling (no public address needed),
hands them to the brain and replies in the same chat. Only the chat in TELEGRAM_CHAT_ID is
answered; anyone else gets nothing. Also forwards new dashboard notifications to that chat."""

import asyncio
import base64
import logging
import re
import time

from ...core import changes, chips, db, images as kept, replies
from ...core.brain import brain
from ...core.brain.providers.base import Image
from ...core.config import personalize
from ...core.errors import ConnectorError
from ...core.plugin import active_plugins
from . import client
from .settings import settings

log = logging.getLogger("kms.telegram")

IDLE_SECONDS = 20          # how often to look again while the bot isn't set up
MAX_PHOTO_BYTES = 5 * 1024 * 1024
OFFSET_KEY = "telegram:offset"
CHAT_KEY = "telegram:conversation"
NOTIFIED_KEY = "telegram:notified"
STRANGER_KEY = "telegram:last_stranger"
# My answer to a capture -> that capture's log entry, so a Telegram reply to the answer fixes the capture.
CAPTURE_MSG_KEY = "telegram:capture_msg:{}"
REPLY_CHAT_KEY = "telegram:capture_chat:{}"  # the reply thread's conversation, per capture

CAPTURE = """CAPTURE MODE. {owner} sent this from Telegram to file it. File it now, without asking questions,
following "Where things go" above. One message can need several actions. Reply in one or two short lines:
what you filed, where, and the key numbers."""

CHAT = """{owner} is writing from Telegram on their phone. Answer questions, and file anything they want kept
following "Where things go". Keep replies short and in plain text: no tables, no Markdown headings."""

HELP = """Noggin here. Send me anything and I'll answer it or file it where it belongs.

Ask: "what's on today?" or "how much did I spend on food this month?"
Capture: "lunch 250", "dentist Friday 3pm", a link, or a photo of a receipt (add a caption if you like).
Fix a capture: reply to my answer, like "that was 500, not 50". I still have the photo for a while.

/c <text>  file it without a chat (capture)
/ask <text>  ask or chat, even when capture is the default
/new  start a fresh conversation
/id  show this chat's id"""


class _HideToken(logging.Filter):
    """httpx logs every request URL, and Bot API URLs carry the token. Mask it."""
    PATTERN = re.compile(r"/(file/)?bot\d+:[\w-]+")

    def _mask(self, value):
        text = str(value)
        return self.PATTERN.sub(r"/\1bot***", text) if "/bot" in text else value

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = self._mask(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(self._mask(a) for a in record.args)
        return True


logging.getLogger("httpx").addFilter(_HideToken())


def allowed() -> set[str]:
    return {c.strip() for c in settings().chat_id.split(",") if c.strip()}


def is_on() -> bool:
    return "telegram" in active_plugins() and bool(settings().bot_token.strip())


# --- handling one message ---

def _command(text: str) -> tuple[str | None, str]:
    """("/c", "rest") for "/c rest" or "/c@MyBot rest"; (None, text) for plain text."""
    m = re.match(r"^/(\w+)(?:@\w+)?\s*(.*)$", text.strip(), re.S)
    return (m.group(1).lower(), m.group(2)) if m else (None, text)


async def _photo(message: dict) -> list[Image]:
    """The photo (largest size that fits) or an image sent as a file."""
    doc = message.get("document") or {}
    if doc.get("mime_type", "") in ("image/jpeg", "image/png", "image/webp", "image/gif"):
        data = await client.download(doc["file_id"], MAX_PHOTO_BYTES)
        return [Image(doc["mime_type"], base64.b64encode(data).decode())]
    sizes = [p for p in message.get("photo") or [] if (p.get("file_size") or 0) <= MAX_PHOTO_BYTES]
    if not sizes:
        return []
    best = max(sizes, key=lambda p: p.get("width", 0) * p.get("height", 0))
    data = await client.download(best["file_id"], MAX_PHOTO_BYTES)
    return [Image("image/jpeg", base64.b64encode(data).decode())]


async def _keep_typing(chat_id) -> None:
    while True:
        await client.typing(chat_id)
        await asyncio.sleep(4.5)  # Telegram shows "typing" for about 5 seconds


def _failed_note(out: dict) -> str:
    failed = out.get("failed") or []
    if not failed:
        return ""
    lines = [f"- {f['name']}: {f['error'][:200] or 'failed'}" for f in failed]
    return "\n\nDidn't go through:\n" + "\n".join(lines)


def _waiting(out: dict) -> tuple[str, list[tuple[str, str]] | None]:
    """A note and Confirm/Cancel buttons for changes the brain held for the owner's OK."""
    held = [c for c in out.get("changes") or [] if c.get("status") == "pending"]
    if not held:
        return "", None
    ids = ",".join(str(c["id"]) for c in held)
    lines = "\n".join(f"- {c['summary']}" for c in held)
    return f"\n\nWaiting for your OK:\n{lines}", [("Confirm", f"ok:{ids}"), ("Cancel", f"no:{ids}")]


async def answer(text: str, images: list[Image], mode: str) -> tuple[str, list[tuple[str, str]] | None, int | None]:
    """Run the brain on one message. Returns the reply text, any Confirm/Cancel buttons, and for a
    capture its log entry id."""
    if mode == "capture":
        out = await brain.chat(f"Captured from Telegram:\n{text.strip() or '(no text, see the image)'}",
                               images=images, instructions=personalize(CAPTURE), persist=False,
                               origin="Telegram", task="capture", tier="local")
        summary = (text.strip()[:120] or f"{len(images)} image(s)") + f" → {out['reply'][:200]}"
        payload = {"tools": [c["name"] for c in out["tool_calls"]], "model": out.get("model"),
                   "changes": [{"space": c["space"], "id": c["id"]} for c in out.get("changes") or []]}
        if refs := kept.keep(images):
            payload["images"] = refs
        activity_id = db.log_activity("capture", "telegram", summary, payload)
        note, buttons = _waiting(out)
        return out["reply"] + _failed_note(out) + note, buttons, activity_id
    note = personalize(CHAT)
    steer = chips.steer(text)
    out = await brain.chat(text, db.kv_get(CHAT_KEY), images=images,
                           instructions=note + ("\n\n" + steer if steer else ""), origin="Telegram")
    db.kv_set(CHAT_KEY, out["conversation_id"])
    db.add_chat_turn(out["conversation_id"], text or "(photo)", out["reply"], out.get("tool_calls"))
    note, buttons = _waiting(out)
    return out["reply"] + _failed_note(out) + note, buttons, None


def _replied_capture(message: dict) -> int | None:
    """The capture this message replies to (a reply to my answer to it), if any."""
    to = (message.get("reply_to_message") or {}).get("message_id")
    raw = db.kv_get(CAPTURE_MSG_KEY.format(to)) if to else None
    return int(raw) if raw and str(raw).isdigit() else None


async def fix_capture(activity_id: int, text: str) -> tuple[str, list[tuple[str, str]] | None]:
    """A reply to a capture: the brain fixes what it filed, seeing the kept photo again."""
    key = REPLY_CHAT_KEY.format(activity_id)
    out = await replies.reply("activity", activity_id, text, db.kv_get(key) or None)
    db.kv_set(key, out["conversation_id"])
    note, buttons = _waiting(out)
    return out["reply"] + _failed_note(out) + note, buttons


async def press(query: dict) -> None:
    """The owner tapped Confirm or Cancel under a reply: run or drop the held changes."""
    message = query.get("message") or {}
    chat_id = (message.get("chat") or {}).get("id")
    if str(chat_id) not in allowed():
        await client.answer_button(query.get("id", ""))
        return
    action, _, raw = (query.get("data") or "").partition(":")
    ids = [int(i) for i in raw.split(",") if i.strip().isdigit()]
    if action not in ("ok", "no") or not ids:
        await client.answer_button(query.get("id", ""))
        return
    results = await changes.confirm(ids) if action == "ok" else changes.cancel(ids)
    word = {"done": "Done", "failed": "Failed", "cancelled": "Cancelled", "expired": "Expired"}
    lines = [f"{word.get(r['status'], r['status'].capitalize())}: {r['summary']}"
             + (f" ({r['error'][:200]})" if r.get("error") and r["status"] == "failed" else "") for r in results]
    await client.answer_button(query.get("id", ""), "Done" if action == "ok" else "Cancelled")
    if message.get("message_id"):
        await client.drop_buttons(chat_id, message["message_id"])
    await client.send(chat_id, "\n".join(lines) or "Nothing was waiting any more.", reply_to=message.get("message_id"))


async def handle(update: dict) -> None:
    if update.get("callback_query"):
        await press(update["callback_query"])
        return
    message = update.get("message") or {}
    chat = message.get("chat") or {}
    chat_id = chat.get("id")
    if chat_id is None:
        return
    text = message.get("text") or message.get("caption") or ""
    cmd, rest = _command(text)
    ok = allowed()

    if str(chat_id) not in ok:
        # Strangers get nothing once a chat is set. Before that, the owner needs to learn their id.
        db.kv_set(STRANGER_KEY, str(chat_id))
        if not ok:
            await client.send(chat_id, f"Your chat id is {chat_id}. Put it in TELEGRAM_CHAT_ID (dashboard: Settings, "
                                       "Telegram), then message me again.")
        else:
            log.info("ignored a message from a chat that isn't TELEGRAM_CHAT_ID")
        return

    if cmd in ("start", "help"):
        await client.send(chat_id, HELP)
        return
    if cmd == "id":
        await client.send(chat_id, f"This chat's id is {chat_id}.")
        return
    if cmd == "new":
        db.kv_set(CHAT_KEY, "")
        await client.send(chat_id, "Started a fresh conversation.")
        return

    mode = settings().mode.strip().lower()
    mode = "capture" if mode == "capture" else "chat"
    if cmd in ("c", "capture"):
        mode, text = "capture", rest
    elif cmd == "ask":
        mode, text = "chat", rest
    elif cmd:
        await client.send(chat_id, f"I don't know /{cmd}. Send /help for what I can do.")
        return

    if message.get("voice") or message.get("audio") or message.get("video_note"):
        await client.send(chat_id, "I can't listen to voice notes yet. Type it, or use your keyboard's dictation.",
                          reply_to=message.get("message_id"))
        return

    typing = asyncio.create_task(_keep_typing(chat_id))
    buttons = None
    capture_id = None
    try:
        images = await _photo(message)
        fixing = None if cmd else _replied_capture(message)
        if fixing and text.strip():
            reply, buttons = await fix_capture(fixing, text)
            capture_id = fixing  # a reply to this answer keeps fixing the same capture
        elif not text.strip() and not images:
            reply = "Send me some text or a photo."
        else:
            reply, buttons, capture_id = await answer(text, images, mode)
    except ConnectorError as e:
        reply = f"That didn't work: {e}"
    except Exception as e:  # the brain's provider failed (auth, rate limit, network)
        log.exception("telegram message failed")
        reply = f"Something went wrong on my side: {e.__class__.__name__}. Try again in a minute."
    finally:
        typing.cancel()
    sent = await client.send(chat_id, reply, reply_to=message.get("message_id"), buttons=buttons)
    if sent and capture_id:
        db.kv_set(CAPTURE_MSG_KEY.format(sent), str(capture_id))


# --- notifications ---

async def forward_notifications() -> int:
    """Send notifications posted since the last look to the owner's chat. Returns how many."""
    chats = sorted(allowed())
    if not settings().notifications or not chats:
        return 0
    last = db.kv_get(NOTIFIED_KEY)
    if last is None:  # first run: start from now, don't replay old notifications
        top = db.query("SELECT COALESCE(MAX(id), 0) AS id FROM notifications")[0]["id"]
        db.kv_set(NOTIFIED_KEY, str(top))
        return 0
    rows = db.query("SELECT id, title, body FROM notifications WHERE id > ? ORDER BY id LIMIT 20", (int(last),))
    for r in rows:
        text = r["title"] + (f"\n\n{r['body']}" if r["body"] else "")
        for chat_id in chats:
            await client.send(chat_id, text)
        db.kv_set(NOTIFIED_KEY, str(r["id"]))
    return len(rows)


# --- the loop ---

_polling: dict[str, int] = {}  # bot token -> id(task) polling it, so two spaces never share one bot


async def poll_once() -> int:
    """Fetch and handle new messages once. Returns how many updates came in."""
    raw = db.kv_get(OFFSET_KEY)
    batch = await client.updates(int(raw) if raw else None)
    for update in batch:
        db.kv_set(OFFSET_KEY, str(update["update_id"] + 1))  # first, so a crash never repeats a message
        try:
            await handle(update)
        except Exception:
            log.exception("telegram update failed")
    return len(batch)


async def loop() -> None:
    """Runs for as long as the backend does, in each space (core starts it). Waits quietly while the
    plugin is off in this space or has no token, so settings saved in the dashboard apply without a restart."""
    me = id(asyncio.current_task())
    backoff = 5
    while True:
        token = settings().bot_token.strip() if "telegram" in active_plugins() else ""
        if not token or _polling.setdefault(token, me) != me:
            for t, owner in list(_polling.items()):
                if owner == me and t != token:
                    del _polling[t]
            await asyncio.sleep(IDLE_SECONDS)
            continue
        try:
            await forward_notifications()
            await poll_once()
            db.kv_set("telegram:last_error", "")
            backoff = 5
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.warning("telegram polling failed: %s", e)
            db.kv_set("telegram:last_error", f"{time.strftime('%Y-%m-%d %H:%M')} {e}")
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 300)
