"""A small client for the Telegram Bot API (https://core.telegram.org/bots/api)."""

import httpx

from ...core.errors import ConnectorError
from .settings import settings

BASE = "https://api.telegram.org"
LIMIT = 4096        # characters in one Telegram message
POLL_SECONDS = 30   # long polling: getUpdates waits this long for a message


def _client(timeout: float = 20) -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url=BASE, timeout=timeout)


def _token() -> str:
    token = settings().bot_token.strip()
    if not token:
        raise ConnectorError("Telegram is not set up: set TELEGRAM_BOT_TOKEN")
    return token


async def call(method: str, wait: float = 20, **params) -> dict | list | bool:
    """One Bot API method. Returns `result`, or raises ConnectorError with Telegram's description."""
    async with _client(wait) as c:
        try:
            r = await c.post(f"/bot{_token()}/{method}", json={k: v for k, v in params.items() if v is not None})
        except httpx.HTTPError as e:
            raise ConnectorError(f"Telegram is unreachable: {e.__class__.__name__}", status=502) from e
    try:
        body = r.json()
    except ValueError:
        body = {}
    if not body.get("ok"):
        raise ConnectorError(f"Telegram said: {body.get('description') or r.status_code}", status=502)
    return body["result"]


async def me() -> dict:
    return await call("getMe")


async def updates(offset: int | None) -> list[dict]:
    return await call("getUpdates", wait=POLL_SECONDS + 15, offset=offset, timeout=POLL_SECONDS,
                      allowed_updates=["message", "callback_query"])


def split(text: str, limit: int = LIMIT) -> list[str]:
    """Pieces of at most `limit` characters, cut at a line break or space where possible."""
    text = text.strip() or "(empty reply)"
    out = []
    while len(text) > limit:
        cut = text.rfind("\n", 0, limit)
        if cut < limit // 2:
            cut = text.rfind(" ", 0, limit)
        if cut < limit // 2:
            cut = limit
        out.append(text[:cut].rstrip())
        text = text[cut:].lstrip()
    out.append(text)
    return out


async def send(chat_id: int | str, text: str, reply_to: int | None = None,
               buttons: list[tuple[str, str]] | None = None) -> int | None:
    """Plain text (no Markdown parsing, so the brain's replies never fail on a stray character).
    `buttons` are (label, callback data) pairs shown in one row under the last piece.
    Returns the id of the first message sent."""
    pieces = split(text)
    first = None
    for i, piece in enumerate(pieces):
        last = i == len(pieces) - 1
        sent = await call("sendMessage", chat_id=chat_id, text=piece,
                          reply_parameters={"message_id": reply_to, "allow_sending_without_reply": True}
                          if reply_to and i == 0 else None,
                          reply_markup={"inline_keyboard": [[{"text": t, "callback_data": d} for t, d in buttons]]}
                          if buttons and last else None)
        if first is None and isinstance(sent, dict):
            first = sent.get("message_id")
    return first


async def answer_button(callback_id: str, text: str = "") -> None:
    try:
        await call("answerCallbackQuery", callback_query_id=callback_id, text=text[:190] or None)
    except ConnectorError:
        pass


async def drop_buttons(chat_id: int | str, message_id: int) -> None:
    try:
        await call("editMessageReplyMarkup", chat_id=chat_id, message_id=message_id,
                   reply_markup={"inline_keyboard": []})
    except ConnectorError:
        pass


async def typing(chat_id: int | str) -> None:
    try:
        await call("sendChatAction", chat_id=chat_id, action="typing")
    except ConnectorError:
        pass


async def download(file_id: str, most: int) -> bytes:
    """The bytes of a file the owner sent (a photo), up to `most` bytes."""
    info = await call("getFile", file_id=file_id)
    if info.get("file_size") and info["file_size"] > most:
        raise ConnectorError("That file is too big", status=413)
    async with _client(60) as c:
        r = await c.get(f"/file/bot{_token()}/{info['file_path']}")
    if r.status_code != 200:
        raise ConnectorError(f"Couldn't download the file from Telegram ({r.status_code})", status=502)
    if len(r.content) > most:
        raise ConnectorError("That file is too big", status=413)
    return r.content
