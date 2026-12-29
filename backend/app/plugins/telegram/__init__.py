"""Telegram: capture to and ask the brain from a Telegram chat on your phone. The bot polls
Telegram (no public address or tunnel needed) and only answers the chat in TELEGRAM_CHAT_ID."""

from ...core import db
from ...core.plugin import Plugin, SetupGuide, Status
from . import bot
from .routes import router
from .settings import settings


def status() -> Status:
    if not settings().bot_token.strip():
        return Status("needs_setup", "Set TELEGRAM_BOT_TOKEN (from @BotFather)")
    if not bot.allowed():
        waiting = db.kv_get(bot.STRANGER_KEY)
        hint = f"; your chat id looks like {waiting}" if waiting else ""
        return Status("needs_setup", f"Message your bot, then set TELEGRAM_CHAT_ID to the id it replies with{hint}")
    error = db.kv_get("telegram:last_error")
    if error:
        return Status("error", f"Can't reach Telegram: {error}")
    mode = "files messages" if settings().mode.strip().lower() == "capture" else "answers and files messages"
    return Status("ready", f"The bot {mode} from your chat")


def setup_guide() -> SetupGuide:
    return SetupGuide(
        steps=[
            "In Telegram, open a chat with [@BotFather](https://t.me/BotFather), send **/newbot**, pick a name and a "
            "username ending in bot, and copy the token it gives you.",
            "Paste it into TELEGRAM_BOT_TOKEN below and save.",
            "Open your new bot in Telegram and send it any message. It replies with your chat id.",
            "Put that number in TELEGRAM_CHAT_ID and save. From then on the bot answers only you.",
        ],
        fields=["TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"],
    )


plugin = Plugin(
    id="telegram",
    name="Telegram",
    description="Capture to and ask the brain from a Telegram chat.",
    router=router,              # mounted at /api/telegram/
    background=[bot.loop],
    setup=setup_guide,
    status=status,
)
