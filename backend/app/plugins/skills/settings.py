from pydantic_settings import BaseSettings, SettingsConfigDict

from ...core.spaces import per_space


class SkillsSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="SKILLS_", extra="ignore")

    suggest: bool = True          # SKILLS_SUGGEST: after a chat goes quiet, suggest saving a procedure it worked out
    suggest_idle: float = 10      # minutes without a new message before a chat is read for a skill
    suggest_min_steps: int = 4    # tool calls a chat needs before it can hold a skill worth saving
    tier: str = "local"           # where the suggestion job starts on the model ladder (LLM_ROUTES=skills_suggest=... overrides)
    listed: int = 40              # skills named in the brain's context; the rest are found with skills_list
    lookback: bool = True         # SKILLS_LOOKBACK: now and then, look back over past chats, captures and routines for repeats
    lookback_days: int = 90       # how far back each look goes (the very first one goes back a year)
    lookback_every_days: int = 7  # days between looks
    repeat_min: int = 3           # times something must have happened, on different days, before it counts as a habit


# Per space (core/spaces.py): another space reads its own WORK_SKILLS_... values.
settings = per_space(SkillsSettings)


# Plain-word help for the Settings tab (core/settings_page.py): name, what it does, example, where to get it.
EXPLAIN = {
    "suggest": {
        "label": "Suggest skills to save",
        "what": "After a chat where the brain worked through several steps with you, it offers to save them as a skill, "
                "so next time it does them the same way. Turn off to only save skills when you ask.",
    },
    "suggest_idle": {
        "label": "Wait before suggesting a skill",
        "what": "Minutes a chat must be quiet before the brain reads it for a skill to save.",
        "example": "10",
    },
    "suggest_min_steps": {
        "label": "Steps needed for a skill",
        "what": "How many actions the brain must have taken in a chat before it thinks the chat holds a skill. "
                "Raise it to get fewer, bigger suggestions.",
        "example": "4",
    },
    "tier": {
        "label": "Model for skill suggestions",
        "what": "Which model looks for skills to suggest: local (cheapest), middle, or frontier (the main model).",
        "example": "local",
    },
    "listed": {
        "label": "Skills the brain keeps in mind",
        "what": "How many of your skills the brain sees by name in every chat. It can still look up the rest when needed. "
                "Lower saves a little on each message.",
        "example": "40",
    },
    "lookback": {
        "label": "Look back for skills",
        "what": "Now and then Noggin looks back over your past chats, captures and routines for things you do again and "
                "again, and suggests saving them as skills. The first look covers the past year. Turn off to stop it.",
    },
    "lookback_days": {
        "label": "How far back to look",
        "what": "Days of history each look covers. The first look always covers a year.",
        "example": "90",
    },
    "lookback_every_days": {
        "label": "Days between looks",
        "what": "How often Noggin looks back for repeated work. You can also press Look for skills on the Skills tab.",
        "example": "7",
    },
    "repeat_min": {
        "label": "Repeats before it's a habit",
        "what": "How many times, on different days, you must have done something before Noggin suggests a skill for it.",
        "example": "3",
    },
}
