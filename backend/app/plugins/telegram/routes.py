from fastapi import APIRouter

from ...core import db
from ...core.errors import ConnectorError
from . import bot, client
from .settings import settings

router = APIRouter()


@router.get("/status")
async def status():
    """Whether the bot is set up, its name, and the id of the last chat that wrote but isn't allowed."""
    if not settings().bot_token.strip():
        raise ConnectorError("Telegram is not set up: set TELEGRAM_BOT_TOKEN")
    me = await client.me()
    return {"bot": me.get("username"), "chat_set": bool(bot.allowed()), "mode": settings().mode,
            "waiting_chat": db.kv_get(bot.STRANGER_KEY), "last_error": db.kv_get("telegram:last_error") or None}


@router.post("/test")
async def test():
    """Send a test message to your chat."""
    chats = sorted(bot.allowed())
    if not chats:
        raise ConnectorError("Set TELEGRAM_CHAT_ID first: message your bot and it replies with the number", status=400)
    for chat_id in chats:
        await client.send(chat_id, "Hi, Noggin here. Send me anything and I'll file it, or ask me a question.")
    return {"sent": len(chats)}
