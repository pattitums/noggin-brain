"""The writing steps: one LLM call each, built from the piece and what the owner already wrote.

The prompts live in prompts/ (WRITING_PROMPTS_DIR can point at your own). Each step returns the
Markdown for one section; the caller (the Obsidian plugin) puts it into the note."""

from pathlib import Path

from ...core.config import personalize
from ...core.errors import ConnectorError
from . import context
from .settings import settings

BUILT_IN = Path(__file__).parent / "prompts"
NOTE_CHARS = 24000

# id: (label, section it writes, reads sources on the topic)
STEPS = {
    "mine": ("Mine my notes", "Thinking map", True),
    "interview": ("Interview me", "Interview", False),
    "shape": ("Shape a brief and outline", "Brief", True),
    "draft": ("Stitch a rough draft", "Draft", True),
    "sharpen": ("Review the draft", "Review", False),
    "ship": ("Ship kit", "Ship kit", False),
}


def steps() -> list[dict]:
    return [{"id": k, "label": v[0], "section": v[1], "uses_sources": v[2]} for k, v in STEPS.items()]


def prompt(step: str) -> str:
    own = settings().prompts_dir.strip()
    for folder in ([Path(own)] if own else []) + [BUILT_IN]:
        rule, body = folder / "_rule.md", folder / f"{step}.md"
        if body.is_file():
            head = rule.read_text(encoding="utf-8") if rule.is_file() else (BUILT_IN / "_rule.md").read_text(encoding="utf-8")
            return personalize(head.strip() + "\n\n" + body.read_text(encoding="utf-8").strip())
    raise ConnectorError(f"No prompt for the {step} step", status=500)


def _sources_block(items: list[dict]) -> str:
    if not items:
        return "(No sources found on this topic.)"
    parts = []
    for i, it in enumerate(items, 1):
        when = f", {it['updated_at'][:10]}" if it.get("updated_at") else ""
        parts.append(f"[{i}] {it['title']} ({it['source']}{when}) cite as: {it['link']}\n{it['excerpt']}")
    return "\n\n".join(parts)


async def run(step: str, title: str, text: str, topic: str | None = None) -> dict:
    if step not in STEPS:
        raise ConnectorError(f"Unknown step {step}; steps: {', '.join(STEPS)}", status=400)
    label, section, uses_sources = STEPS[step]
    title = (title or "").strip() or "Untitled"
    text = text or ""
    if len(text) > NOTE_CHARS:
        text = text[:NOTE_CHARS] + "\n\n[… the rest of the note was cut for length]"
    found = await context.gather(topic or title) if uses_sources else {"mode": None, "items": []}
    material = f"# The piece: {title}\n\n{text.strip() or '(empty)'}"
    if uses_sources:
        material += f"\n\n# Sources on \"{found['topic']}\" from {{owner}}'s notes\n\n{_sources_block(found['items'])}"
    from ...core.brain import brain  # imported here, as other plugins do, to keep startup order simple
    out = await brain.compose(prompt(step), personalize(material), task=f"writing_{step}")
    return {"step": step, "section": section, "markdown": out["text"], "model": out.get("model_label") or out.get("model"),
            "search_mode": found["mode"],
            "sources": [{k: it[k] for k in ("title", "source", "ref", "url", "link", "score")} for it in found["items"]]}
