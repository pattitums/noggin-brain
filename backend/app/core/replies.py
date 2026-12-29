"""Replying to something Noggin saved: a memory, or an entry in the activity log such as a capture.

The owner writes a reply ("actually that was 500", "move this to Work", "she moved to Cebu") and the
brain acts on it in a normal chat turn, with its normal tools, so the usual rules apply: deletes and
big batches wait for an OK, and every change can be undone. The item, and what was filed for it, go
in as a system note, so the brain knows exactly what the reply is about.

Each reply thread is a saved chat (titled after the item), so a follow-up ("yes, delete it") works
the same as in the brain chat, and the thread is in Past chats."""

import json
from typing import Any

from . import changes, db, images
from .config import personalize
from .errors import ConnectorError

KINDS = ("memory", "activity")

NOTE = """REPLY TO A SAVED ITEM. {owner} is replying to something Noggin saved earlier, shown below. Their
message is about that item: act on it now with your tools, the same way you would in chat.
- A correction ("actually it was 500", "wrong date", "that's Ana, not Anna"): change the filed item in place
  with the tool that edits it, using the ids below. Don't add a second copy, and don't save a memory about it.
- A move ("move this to Work", "put it in Notion instead"): add it in the new place, then remove the old one
  (the removal may wait for {owner}'s OK; say so). For another space, use other_space.
- "Undo this" or "that was wrong, drop it": undo the changes below with changes_undo.
- A question about it: answer from what is below, and look things up if needed.
If what was filed isn't listed (older items), find it first. Reply in one or two short lines: what you changed,
where, and anything still waiting for {owner}'s OK.

{item}"""


def _short(value: Any, limit: int = 600) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _memory(item_id: int) -> tuple[str, str]:
    m = db.get_memory(item_id)
    if not m:
        raise ConnectorError("That memory isn't there any more.", status=404)
    note = (f"The memory, #{m['id']} ({m['kind']}, saved {m['created_at'][:10]}"
            f"{', from ' + m['source'] if m.get('source') else ''}):\n{m['text']}\n\n"
            "Change it with memory_update (id " + str(m["id"]) + "), or memory_forget if it should go. "
            "If the reply is about the thing the memory describes (a task, an event...), change that too.")
    return note, f"Reply: {m['text']}"


def _activity(item_id: int) -> tuple[str, str]:
    rows = db.query("SELECT * FROM activity WHERE id = ?", (int(item_id),))
    if not rows:
        raise ConnectorError("That entry isn't in the log any more.", status=404)
    a = rows[0]
    try:
        payload = json.loads(a["payload"]) if a.get("payload") else {}
    except ValueError:
        payload = {}
    lines = [f"The log entry ({a['source']}/{a['action']}, {a['created_at']}):", a["summary"]]
    made = changes.details(payload.get("changes") or []) if isinstance(payload, dict) else []
    if made:
        lines.append("\nWhat was filed for it (change id, tool, status, input, result):")
        for c in made:
            lines.append(f"- change {c['id']}: {c['tool']} ({c['status']}) input={_short(c['input'])} "
                         f"result={_short(c['result'])}")
    elif isinstance(payload, dict) and payload.get("tools"):
        lines.append(f"\nTools it used: {', '.join(payload['tools'])} (the exact items weren't recorded).")
    refs = payload.get("images") if isinstance(payload, dict) else None
    if refs:
        if images.load(refs[:1]):
            lines.append(f"\nThe photo{'s' if len(refs) > 1 else ''} from this capture {'are' if len(refs) > 1 else 'is'} "
                         "attached to {owner}'s message: read it again to check what was filed.")
        else:
            lines.append("\nThis capture had a photo, but it's no longer kept; ask {owner} for the details you need.")
    return "\n".join(lines), f"Reply: {a['summary'].split(' → ')[0]}"


def photos(kind: str, item_id: int) -> list:
    """The kept photos of a capture, to show the brain with a reply ([] for anything else)."""
    if kind != "activity":
        return []
    rows = db.query("SELECT payload FROM activity WHERE id = ?", (int(item_id),))
    try:
        payload = json.loads(rows[0]["payload"] or "{}") if rows else {}
    except ValueError:
        payload = {}
    return images.load(payload.get("images") if isinstance(payload, dict) else None)


def context(kind: str, item_id: int) -> tuple[str, str]:
    """The system note for a reply to this item, and a title for its chat."""
    if kind not in KINDS:
        raise ConnectorError(f"Replies work on {', '.join(KINDS)}", status=400)
    item, title = (_memory if kind == "memory" else _activity)(item_id)
    return personalize(NOTE.replace("{item}", item)), title


async def reply(kind: str, item_id: int, message: str, conversation_id: str | None = None) -> dict:
    """Runs one brain turn about the item and saves it as a chat. Returns what /api/brain/chat returns."""
    from .brain import brain  # here: the brain imports modules that import this one
    if not message.strip():
        raise ConnectorError("Write a reply first", status=400)
    note, title = context(kind, item_id)
    r = await brain.chat(message.strip(), conversation_id, images=photos(kind, item_id) or None,
                         instructions=note, origin="Brain")
    new = not db.query("SELECT 1 FROM chats WHERE id = ?", (r["conversation_id"],))
    db.add_chat_turn(r["conversation_id"], message.strip(), r["reply"], r.get("tool_calls"), r.get("changes"))
    if new:
        db.rename_chat(r["conversation_id"], title)
    return r
