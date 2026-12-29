"""Memory suggestions: after a brain chat goes quiet, the brain reads what was said and
suggests lasting facts to remember. The owner keeps or skips each one on the Memory tab.

A chat is read once it has had no new message for MEMORY_SUGGEST_IDLE minutes, and again
only if it continues (then only the new part counts). The job is easy, so it runs on the
local tier when one is set up (task "memory_suggest"; LLM_ROUTES can move it). Nothing is
saved until the owner keeps it; skipped suggestions are remembered so they don't come back."""

import asyncio
import json
import logging
import re
from datetime import datetime, timedelta, timezone

from . import db, spaces
from .config import get_settings, personalize

log = logging.getLogger("kms.automemory")
LOOP_SECONDS = 60
TASK = "memory_suggest"
KINDS = ("fact", "preference", "person", "project", "event")
MAX_PER_CHAT = 5
MAX_CHARS = 12000  # of transcript sent to the model; older turns are cut first

# The last run's outcome, for GET /api/brain/suggestions/status.
last_run: dict | None = None

PROMPT = """Read the chat below between {owner} and you, and suggest facts worth keeping in long-term memory: \
lasting things about {owner}, the people {owner} knows, {owner}'s projects, preferences, routines, places and \
commitments, that will still matter in a few weeks.

Rules:
- Use only what {owner} said or confirmed in the part marked NEW. Earlier turns are there for context.
- Skip one-off tasks and requests, questions, small talk, things a tool already stored elsewhere (a calendar \
event, a task, an expense), anything already under "Things you remember", anything saved with remember in \
this chat, and anything under "Already skipped".
- Write each as one short sentence in the third person that makes sense on its own, such as \
"{owner}'s accountant is Ana."
- kind is one of: fact, preference, person, project, event.
- At most 5. Most chats have nothing worth keeping: then answer [].

Answer with JSON only, no other text: [{"text": "...", "kind": "..."}]"""


def enabled() -> bool:
    return get_settings().memory_suggest


def _scanned_key(chat_id: str) -> str:
    return f"automemory:{chat_id}"


def _since() -> str:
    """Only chats active after the feature first ran are read, so turning it on doesn't sweep old chats."""
    since = db.kv_get("automemory_since")
    if not since:
        since = db.now_iso()
        db.kv_set("automemory_since", since)
    return since


def _line(m: dict) -> str:
    if m.get("role") == "user":
        return f"{{owner}}: {m.get('text', '')}"
    out = f"You: {m.get('text', '')}"
    for t in m.get("tools") or []:
        if t.get("name") == "remember":
            out += f"\n(saved with remember: {(t.get('input') or {}).get('text', '')})"
        elif t.get("name"):
            out += f"\n(used {t['name']})"
    return out


def transcript_text(messages: list[dict], new_from: int) -> str:
    """The chat as plain text, the part not read before marked NEW. Long chats lose their oldest turns."""
    old = "\n\n".join(_line(m) for m in messages[:new_from])
    new = "\n\n".join(_line(m) for m in messages[new_from:])
    if len(new) > MAX_CHARS:
        new = "…" + new[-MAX_CHARS:]
    room = MAX_CHARS - len(new)
    old = ("…" + old[-room:] if len(old) > room else old) if room > 200 else ""
    text = (f"EARLIER (already read):\n{old}\n\n" if old.strip() else "") + f"NEW:\n{new}"
    return personalize(text)


def parse(reply: str) -> list[dict]:
    """The model's JSON list, tolerant of code fences, thinking tags and stray text around it."""
    reply = re.sub(r"<think>.*?</think>", "", reply or "", flags=re.S)
    start, end = reply.find("["), reply.rfind("]")
    if start < 0 or end <= start:
        return []
    try:
        items = json.loads(reply[start:end + 1])
    except ValueError:
        return []
    out = []
    for it in items if isinstance(items, list) else []:
        if isinstance(it, str):
            it = {"text": it}
        if not isinstance(it, dict):
            continue
        text = " ".join(str(it.get("text") or "").split())
        kind = str(it.get("kind") or "fact").strip().lower()
        if text and len(text) <= 500:
            out.append({"text": text, "kind": kind if kind in KINDS else "fact"})
    return out[:MAX_PER_CHAT]


def _norm(text: str) -> str:
    return re.sub(r"[^\w]+", " ", text.lower()).strip()


def _known() -> set[str]:
    """Normalised text of every memory and every suggestion made before, to drop repeats."""
    rows = db.query("SELECT text FROM memories") + db.query("SELECT text FROM memory_suggestions")
    return {_norm(r["text"]) for r in rows}


def _skipped(limit: int = 20) -> list[str]:
    return [r["text"] for r in db.list_suggestions("skipped", limit)]


async def suggest_for_chat(chat_id: str) -> list[dict]:
    """Reads the unread part of one chat and stores what the model suggests. Returns the new suggestions."""
    from .brain import brain, routing  # here: the brain imports plugins, which may import core modules

    chat = db.get_chat(chat_id)
    if not chat:
        return []
    messages = chat["messages"]
    done = int(db.kv_get(_scanned_key(chat_id)) or 0)
    if len(messages) <= done:
        return []
    # Mark first, so a chat the model can't read isn't retried every minute.
    db.kv_set(_scanned_key(chat_id), str(len(messages)))
    if not any(m.get("role") == "user" and m.get("text", "").strip() for m in messages[done:]):
        return []
    material = transcript_text(messages, done)
    skipped = _skipped()
    if skipped:
        material += "\n\nAlready skipped:\n" + "\n".join(f"- {t}" for t in skipped)
    reply = await brain.write(personalize(PROMPT), material, task=TASK, tier=routing.LOCAL)
    known, added = _known(), []
    for s in parse(reply):
        key = _norm(s["text"])
        if key and key not in known:
            known.add(key)
            added.append(db.add_suggestion(s["text"], s["kind"], chat_id))
    return added


def _quiet_chats(idle_minutes: float) -> list[str]:
    since = _since()
    cutoff = (datetime.now(timezone.utc) - timedelta(minutes=idle_minutes)).isoformat(timespec="seconds")
    rows = db.query("SELECT id, transcript FROM chats WHERE updated_at >= ? AND updated_at <= ? "
                    "ORDER BY updated_at", (since, cutoff))
    return [r["id"] for r in rows if len(json.loads(r["transcript"])) > int(db.kv_get(_scanned_key(r["id"])) or 0)]


async def run(idle_minutes: float | None = None) -> dict:
    """Reads every chat that has gone quiet since it was last read. Returns what it did."""
    global last_run
    idle = get_settings().memory_suggest_idle if idle_minutes is None else idle_minutes
    chats, added, errors = _quiet_chats(idle), [], []
    for chat_id in chats:
        try:
            added += await suggest_for_chat(chat_id)
        except Exception as e:  # LLM not configured, rate limit, network...
            log.warning("memory suggestions for chat %s failed: %s", chat_id, e)
            errors.append(str(e) or type(e).__name__)
    if added:
        _notify()
    last_run = {"at": db.now_iso(), "chats": len(chats), "suggested": len(added),
                "error": errors[-1][:300] if errors else None}
    return {**last_run, "suggestions": added}


def _notify() -> None:
    """One unread notification at a time, however many chats added suggestions."""
    if any(n["source"] == "memory" for n in db.list_notifications(unread_only=True)):
        return
    n = len(db.list_suggestions())
    if n:
        db.notify("memory", f"The brain suggests {n} {'memory' if n == 1 else 'memories'}",
                  "Keep or skip them on the Memory tab.", "/?tab=memory", key=f"memory-suggest:{db.now_iso()}")


def keep(suggestion_id: int, text: str | None = None, kind: str | None = None) -> dict | None:
    """Saves a suggestion as a memory (with the owner's edits, if any)."""
    s = db.get_suggestion(suggestion_id)
    if not s or s["status"] != "pending":
        return None
    text = " ".join((text or s["text"]).split())
    kind = kind if kind in KINDS else s["kind"]
    memory = db.add_memory(text, kind, source="suggested", ref=s["chat_id"])
    db.decide_suggestion(suggestion_id, "kept", memory["id"])
    return memory


def skip(suggestion_id: int) -> bool:
    s = db.get_suggestion(suggestion_id)
    if not s or s["status"] != "pending":
        return False
    db.decide_suggestion(suggestion_id, "skipped")
    return True


async def loop() -> None:
    """Background reader: every minute, suggests memories from chats that have gone quiet."""
    if not enabled():
        return
    for space in spaces.ids():
        with spaces.use(space):
            _since()
    while True:
        for space in spaces.ids():  # each space's chats, with its own memories
            with spaces.use(space):
                try:
                    await run()
                except Exception:
                    log.exception("memory suggestions failed in %s", space)
        await asyncio.sleep(LOOP_SECONDS)
