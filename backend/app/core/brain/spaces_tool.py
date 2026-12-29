"""What the brain knows about spaces (core/spaces.py): which space it works in, and a tool
that runs one of another space's tools. Only used when more than one space is set up."""

from .. import spaces
from ..plugin import ToolSpec, active_plugins, obj_schema

S = {"type": "string"}

NOTE = """Spaces: Noggin keeps separate spaces ({all}), each with its own sources, memory and documents.
You are in the {here} space: what you remember, recall, the synced documents and every tool you have are {here}'s.
- Work in {here} first. When what's needed isn't there, or the request is clearly about another space \
(for example "my personal calendar" while in Work), use other_space to look or act there.
- Say which space an answer or a change came from when it isn't {here}.
- Don't copy items from one space into another unless {owner} asks."""


def prompt_note() -> str:
    """The system prompt's part about spaces; empty with only one space."""
    if not spaces.several():
        return ""
    return NOTE.replace("{all}", ", ".join(s["name"] for s in spaces.info())).replace("{here}", spaces.name())


def context_note() -> str:
    """Which tools each other space offers, for other_space."""
    if not spaces.several():
        return ""
    lines = []
    for sid in spaces.ids():
        if sid == spaces.current():
            continue
        with spaces.use(sid):
            names = ["recall"] + [t.name for p in active_plugins().values() for t in p.tools]
        lines.append(f"- {spaces.name(sid)} (space \"{sid}\"): {', '.join(names)}")
    return "Other spaces and their tools (use with other_space):\n" + "\n".join(lines)


async def _other_space(a: dict):
    from . import tools  # here: tools imports this module
    raw = str(a.get("space") or "")
    sid = spaces.find(raw)
    if sid is None:
        return f"There is no space called {raw!r}. Spaces: {', '.join(spaces.ids())}."
    if sid == spaces.current():
        return f"You are already in {spaces.name(sid)}: call {a.get('tool')} directly."
    name = str(a.get("tool") or "")
    with spaces.use(sid):
        box = tools.toolbox()
        if name not in box or name == OTHER_SPACE.name:
            return f"{spaces.name(sid)} has no tool {name!r}. Its tools: {', '.join(n for n in box if n != OTHER_SPACE.name)}."
        out = await tools.executor(box)(name, a.get("input") or {})
    return f"[From the {spaces.name(sid)} space] {out}"


OTHER_SPACE = ToolSpec(
    "other_space",
    "Run one tool in another space, for example Personal while you're in Work. Look in the current space "
    "first; use this when it doesn't have what's needed or the request is about the other space. `tool` is "
    "the tool's name (such as recall, or one listed for that space in the context) and `input` its arguments, as you'd pass them "
    "to that tool. Tell the user which space the result came from.",
    obj_schema({"space": S, "tool": S, "input": {"type": "object"}}, ["space", "tool"]),
    _other_space,
)
