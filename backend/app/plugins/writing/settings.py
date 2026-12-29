"""Settings for the Writing plugin, read from WRITING_* in .env (WORK_WRITING_* in a Work space)."""

from pydantic_settings import BaseSettings, SettingsConfigDict

from ...core.spaces import per_space


class WritingSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="WRITING_", extra="ignore")

    # How many notes, documents and memories a writing step reads on its topic.
    context_limit: int = 12
    # How much of each source's text a writing step sees, in characters.
    excerpt_chars: int = 1500
    # A folder with your own writing-step prompts (mine.md, interview.md, shape.md, draft.md,
    # sharpen.md, ship.md) to use in place of the built-in ones. Empty uses the built-in ones.
    prompts_dir: str = ""


settings = per_space(WritingSettings)  # each space (Personal, Work...) has its own copy


# Plain-word help for the Settings tab (core/settings_page.py): name, what it does, example, where to get it.
EXPLAIN = {
    "context_limit": {
        "label": "Sources per writing step",
        "what": "How many of your notes, documents and memories a writing step reads on your topic. "
                "More gives richer drafts but costs more.",
        "example": "12",
    },
    "excerpt_chars": {
        "label": "How much of each source",
        "what": "How many characters of each note a writing step reads.",
        "example": "1500",
    },
    "prompts_dir": {
        "label": "Your own writing prompts",
        "what": "A folder with your own instructions for each writing step, to use instead of the built-in ones. "
                "Leave it empty to use the built-in ones.",
        "example": "/notes/Writing/prompts",
    },
}
