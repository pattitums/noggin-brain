"""Skill suggestions: after a chat in which the brain worked through a procedure goes quiet,
the brain reads it and may suggest saving that procedure as a skill. Nothing is saved until
the owner keeps the suggestion on the Skills tab (or tells the brain to save it).

Only chats with at least SKILLS_SUGGEST_MIN_STEPS tool calls in their unread part are read, so
most chats cost nothing. A chat is read once it has had no new message for SKILLS_SUGGEST_IDLE
minutes, and again only if it continues. The job is task "skills_suggest" on the model ladder,
starting at SKILLS_TIER."""

import json
import logging
import re
from datetime import datetime, timedelta, timezone

from ...core import db
from ...core.config import personalize
from . import store
from .settings import settings

log = logging.getLogger("kms.skills")
TASK = "skills_suggest"
MAX_CHARS = 12000
OWN_TOOLS = {"skills_list", "skills_use", "skills_save", "skills_delete"}

PROMPT = """Read the chat below between {owner} and you. Decide whether, in the part marked NEW, you worked \
through a procedure that {owner} is likely to ask for again and would want done the same way: a weekly review, \
a month-end check of spending, planning the week, preparing for a kind of meeting. One-off lookups, single \
changes, chit-chat and anything already listed under "Skills that exist" don't count.

If there is one, write it as a skill:
- name: two to four words, such as "Weekly review".
- when: one line on the requests it is for.
- steps: a Markdown numbered list of what to do, in order, naming the tools to call and their inputs where it \
helps, and ending with what to write up. Include how {owner} corrected or steered you. No one-off dates, amounts \
or names that change each time: say "this week", "last month".

Answer with JSON only, no other text: {"name": "...", "when": "...", "steps": "..."}, or null when there is \
nothing worth saving (most chats)."""


def _scanned_key(chat_id: str) -> str:
    return f"skills_suggest:{chat_id}"


def since() -> str:
    """Only chats active after the feature first ran are read, so turning it on doesn't sweep old chats."""
    value = db.kv_get("skills_suggest_since")
    if not value:
        value = db.now_iso()
        db.kv_set("skills_suggest_since", value)
    return value


def _tool_line(t: dict) -> str:
    args = json.dumps(t.get("input") or {}, ensure_ascii=False)
    args = args if len(args) <= 200 else args[:197] + "…"
    return f"(called {t.get('name')} {args}{' - failed' if t.get('ok') is False else ''})"


def _line(m: dict) -> str:
    if m.get("role") == "user":
        return f"{{owner}}: {m.get('text', '')}"
    return "\n".join([f"You: {m.get('text', '')}"] + [_tool_line(t) for t in m.get("tools") or [] if t.get("name")])


def transcript_text(messages: list[dict], new_from: int) -> str:
    """The chat as text, with each tool call and its input; the unread part marked NEW. Oldest turns go first."""
    old = "\n\n".join(_line(m) for m in messages[:new_from])
    new = "\n\n".join(_line(m) for m in messages[new_from:])
    if len(new) > MAX_CHARS:
        new = "…" + new[-MAX_CHARS:]
    room = MAX_CHARS - len(new)
    old = ("…" + old[-room:] if len(old) > room else old) if room > 200 else ""
    return personalize((f"EARLIER (already read):\n{old}\n\n" if old.strip() else "") + f"NEW:\n{new}")


def parse(reply: str) -> dict | None:
    """The model's JSON object, tolerant of code fences, thinking tags and stray text."""
    reply = re.sub(r"<think>.*?</think>", "", reply or "", flags=re.S)
    start, end = reply.find("{"), reply.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        item = json.loads(reply[start:end + 1])
    except ValueError:
        return None
    if not isinstance(item, dict):
        return None
    name = " ".join(str(item.get("name") or "").split())[:80]
    steps = item.get("steps")
    if isinstance(steps, list):
        steps = "\n".join(f"{i}. {s}" for i, s in enumerate(steps, 1))
    steps = str(steps or "").strip()
    if not name or not steps:
        return None
    return {"name": name, "when": " ".join(str(item.get("when") or "").split())[:300], "steps": steps[:8000]}


def _calls(messages: list[dict]) -> list[str]:
    return [t.get("name") for m in messages if m.get("role") == "brain" for t in m.get("tools") or [] if t.get("name")]


async def suggest_for_chat(chat_id: str) -> dict | None:
    """Reads the unread part of one chat; stores and returns a suggested skill, or None."""
    from ...core.brain import brain  # here: the brain imports every plugin's tools

    chat = db.get_chat(chat_id)
    if not chat:
        return None
    messages = chat["messages"]
    done = int(db.kv_get(_scanned_key(chat_id)) or 0)
    if len(messages) <= done:
        return None
    db.kv_set(_scanned_key(chat_id), str(len(messages)))  # first, so a chat the model can't read isn't retried
    calls = _calls(messages[done:])
    if OWN_TOOLS & set(calls) or len(calls) < max(settings().suggest_min_steps, 1):
        return None  # already saved or used as a skill, or too short to be a procedure
    known = [s for status in ("active", "suggested", "skipped") for s in store.all_skills(status)]
    material = transcript_text(messages, done)
    if known:
        material += "\n\nSkills that exist (don't suggest these again):\n" + "\n".join(
            f"- {s['name']}: {s['use_when']}" for s in known)
    item = parse(await brain.write(personalize(PROMPT), material, task=TASK, tier=settings().tier or "local"))
    if not item or any(store.norm(s["name"]) == store.norm(item["name"]) for s in known):
        return None
    return store.create(item["name"], item["when"], item["steps"], status="suggested", source="suggested", chat_id=chat_id)


def _quiet_chats(idle_minutes: float) -> list[str]:
    cutoff = (datetime.now(timezone.utc) - timedelta(minutes=idle_minutes)).isoformat(timespec="seconds")
    rows = db.query("SELECT id, transcript FROM chats WHERE updated_at >= ? AND updated_at <= ? ORDER BY updated_at",
                    (since(), cutoff))
    return [r["id"] for r in rows if len(json.loads(r["transcript"])) > int(db.kv_get(_scanned_key(r["id"])) or 0)]


async def run(idle_minutes: float | None = None) -> dict:
    """Reads every chat that has gone quiet since it was last read."""
    if not settings().suggest:
        return {"chats": 0, "suggested": [], "note": "SKILLS_SUGGEST is off"}
    idle = settings().suggest_idle if idle_minutes is None else idle_minutes
    chats, added, errors = _quiet_chats(idle), [], []
    for chat_id in chats:
        try:
            s = await suggest_for_chat(chat_id)
        except Exception as e:  # LLM not configured, rate limit, network...
            log.warning("skill suggestion for chat %s failed: %s", chat_id, e)
            errors.append(str(e) or type(e).__name__)
            continue
        if s:
            added.append(s)
            db.notify("skills", f"The brain suggests a skill: {s['name']}", "Keep, edit or skip it on the Skills tab.",
                      "/?tab=skills", key=f"skill-suggest:{s['id']}")
    out = {"at": db.now_iso(), "chats": len(chats), "suggested": [s["name"] for s in added],
           "error": errors[-1][:300] if errors else None}
    db.kv_set("skills_suggest:last_run", json.dumps(out))
    return out


def last_run() -> dict | None:
    raw = db.kv_get("skills_suggest:last_run")
    return json.loads(raw) if raw else None


async def job() -> str:
    out = await run()
    if out.get("note"):
        return out["note"]
    msg = f"Read {out['chats']} chat{'s' if out['chats'] != 1 else ''}"
    msg += f", suggested {', '.join(out['suggested'])}" if out["suggested"] else ", nothing to suggest"
    return msg + (f" (error: {out['error']})" if out["error"] else "")
