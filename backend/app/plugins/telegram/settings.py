"""Settings for the Telegram plugin, read from TELEGRAM_* in .env (WORK_TELEGRAM_* in a Work space)."""

from pydantic_settings import BaseSettings, SettingsConfigDict

from ...core.spaces import per_space


class TelegramSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="TELEGRAM_", extra="ignore")

    bot_token: str = ""     # TELEGRAM_BOT_TOKEN: From @BotFather in Telegram (/newbot), like 123456:ABC...
    chat_id: str = ""       # TELEGRAM_CHAT_ID: Your chat with the bot; message the bot and it replies with this number
    mode: str = "chat"      # TELEGRAM_MODE: What a plain message does: chat (ask and file, kept as a chat) or capture (file it, short reply)
    notifications: bool = True  # TELEGRAM_NOTIFICATIONS: Also send dashboard notifications (bill reminders, morning brief) to the chat


settings = per_space(TelegramSettings)  # each space (Personal, Work...) has its own bot and chat


# Plain-word help for the Settings tab (core/settings_page.py): name, what it does, example, where to get it.
EXPLAIN = {
    "bot_token": {
        "label": "Telegram bot key",
        "what": "Lets Noggin reply to you in Telegram through your own private bot.",
        "example": "123456789:ABCdef…",
        "get": "In Telegram, message @BotFather, send /newbot, pick a name, and copy the token it sends back.",
    },
    "chat_id": {
        "label": "Your Telegram chat number",
        "what": "Tells the bot which chat is yours, so it ignores everyone else.",
        "example": "123456789",
        "get": "Save the bot key, then send your bot any message: it replies with this number.",
    },
    "mode": {
        "label": "What a message does",
        "what": "\"chat\" answers you and files things, like the brain chat. \"capture\" just files what you send and "
                "replies briefly.",
        "example": "chat",
    },
    "notifications": {
        "label": "Send notifications to Telegram",
        "what": "Also sends dashboard notifications, such as bill reminders and the morning brief, to your Telegram chat.",
    },
}
