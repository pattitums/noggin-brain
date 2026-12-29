"""Changes the brain makes: risky ones wait for the owner's OK, and every one can be undone.

A tool says what it does with ToolSpec.effect ("read", "write" or "delete"). Every call to a
write or delete tool goes through call() here, which:
  - holds a delete, and every write past BRAIN_CONFIRM_OVER in one chat reply, as a pending
    change instead of running it. The tool answers the model with "waiting_for_ok", the reply
    shows Confirm and Cancel, and the owner can also say yes in their next message
    (changes_confirm refuses changes held in the same reply, so the model can't OK its own);
  - records what ran, with the item as it was before (ToolSpec.before), so the owner or the
    brain can undo it later with the tool's ToolSpec.undo.

Changes live in the database of the space where the tool ran. Changes made by Claude apps (MCP)
and outside a chat are recorded for undo but never held: those apps ask before each tool call."""

import json
import logging
import uuid
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from . import db, spaces
from .config import get_settings, personalize
from .errors import ConnectorError
from .plugin import ToolSpec, obj_schema

log = logging.getLogger("kms.changes")

# A change waiting for an OK longer than this expires: the owner has moved on.
PENDING_FOR = timedelta(hours=24)


class Held(str):
    """A tool result that means "not done, waiting for the owner's OK" (see _reporting in brain.py)."""


@dataclass
class Turn:
    """One chat reply: which conversation, how many changes it made, and the changes it recorded."""
    conversation: str | None
    via: str = "Brain"
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    writes: int = 0
    made: list[dict] = field(default_factory=list)  # {"space", "id"} for each change, in order


_turn: ContextVar[Turn | None] = ContextVar("kms_turn", default=None)


def start_turn(conversation: str | None, via: str = "Brain"):
    """Call at the start of a chat reply; pass the result to end_turn."""
    return _turn.set(Turn(conversation, via))


def end_turn(token) -> None:
    _turn.reset(token)


def current_turn() -> Turn | None:
    return _turn.get()


def _dump(value: Any) -> str | None:
    if value is None:
        return None
    return json.dumps(value, default=str, ensure_ascii=False)[:20000]


def _load(text: str | None) -> Any:
    if not text:
        return None
    try:
        return json.loads(text)
    except ValueError:
        return text


def _title_of(*items: Any) -> str:
    for item in items:
        if isinstance(item, dict):
            for key in ("title", "content", "item", "name", "path", "note", "text", "markdown", "url"):
                v = item.get(key)
                if isinstance(v, str) and v.strip():
                    v = " ".join(v.split())
                    return v if len(v) <= 80 else v[:77] + "…"
    return ""


def describe(spec: ToolSpec, args: dict, before: Any = None, result: Any = None) -> str:
    """"todoist delete: Buy milk" from the tool's name and the item's title."""
    title = _title_of(before, result, args)
    words = spec.name.replace("_", " ")
    return f"{words}: {title}" if title else words


def hold_reason(spec: ToolSpec, turn: Turn | None) -> str | None:
    """Why this call must wait for an OK ("delete" or "bulk"), or None to run it now."""
    if turn is None or spec.effect not in ("write", "delete"):
        return None
    s = get_settings()
    if spec.confirm:
        return "confirm"
    if spec.effect == "delete" and s.brain_confirm_deletes:
        return "delete"
    if s.brain_confirm_over > 0 and turn.writes >= s.brain_confirm_over:
        return "bulk"
    return None


async def _before(spec: ToolSpec, args: dict) -> Any:
    if not spec.before:
        return None
    try:
        return await spec.before(args)
    except Exception as e:  # the item may be gone already; the change itself says so
        log.info("before %s failed: %s", spec.name, e)
        return None


def _insert(spec: ToolSpec, args: dict, before: Any, status: str, turn: Turn | None, via: str,
            result: Any = None, reason: str | None = None) -> int:
    now = db.now_iso()
    cur = db.execute(
        "INSERT INTO changes(conversation, turn, via, tool, effect, summary, input, before, result, status, reason, "
        "can_undo, created_at, done_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (turn.conversation if turn else None, turn.id if turn else None, via, spec.name, spec.effect,
         describe(spec, args, before, result), _dump(args) or "{}", _dump(before), _dump(result), status, reason,
         int(spec.undo is not None), now, now if status == "done" else None))
    if turn is not None:
        turn.made.append({"space": spaces.current(), "id": cur.lastrowid})
    return cur.lastrowid


async def call(spec: ToolSpec, args: dict, via: str | None = None) -> Any:
    """Runs a tool, recording a write or delete for undo, or holding it for an OK (see the module note)."""
    if spec.effect not in ("write", "delete"):
        return await spec.handler(args)
    turn = current_turn()
    via = via or (turn.via if turn else "Brain")
    before = await _before(spec, args)
    reason = hold_reason(spec, turn)
    because = None
    if not reason and turn is not None and spec.confirm_if:
        try:
            because = await spec.confirm_if(args)
        except Exception as e:  # the check couldn't tell (offline...): don't block the change on it
            log.info("confirm check of %s failed: %s", spec.name, e)
        reason = "confirm" if because else None
    if reason:
        cid = _insert(spec, args, before, "pending", turn, via, reason=reason)
        why = ("Deleting needs {owner}'s OK." if reason == "delete" else
               f"{because} So it needs {{owner}}'s OK." if because else
               "This kind of change keeps working after the chat, so it always needs {owner}'s OK." if reason == "confirm" else
               f"More than {get_settings().brain_confirm_over} changes in one reply need {{owner}}'s OK.")
        return Held(json.dumps({
            "waiting_for_ok": True, "change_id": cid, "summary": describe(spec, args, before),
            "note": f"Not done yet. {why} Tell {{owner}} what is waiting and ask; the chat shows Confirm and "
                    "Cancel buttons. If {owner} says yes in their next message, call changes_confirm with this id.",
        }, ensure_ascii=False).replace("{owner}", personalize("{owner}")))
    result = await spec.handler(args)
    if turn is not None:
        turn.writes += 1
    try:
        _insert(spec, args, before, "done", turn, via, result=result)
    except Exception:  # never fail a change that went through because the record couldn't be written
        log.exception("couldn't record change by %s", spec.name)
    return result


# --- reading, confirming and undoing ---

def _expire() -> None:
    cutoff = (datetime.now(timezone.utc) - PENDING_FOR).isoformat(timespec="seconds")
    db.execute("UPDATE changes SET status = 'expired' WHERE status = 'pending' AND created_at < ?", (cutoff,))


def _public(r: dict) -> dict:
    return {"id": r["id"], "space": spaces.current(), "tool": r["tool"], "effect": r["effect"],
            "summary": r["summary"], "status": r["status"], "reason": r["reason"], "via": r["via"],
            "can_undo": bool(r["can_undo"]) and r["status"] == "done", "error": r["error"],
            "created_at": r["created_at"], "done_at": r["done_at"], "undone_at": r["undone_at"],
            "conversation": r["conversation"]}


def _row(change_id: int) -> dict | None:
    rows = db.query("SELECT * FROM changes WHERE id = ?", (int(change_id),))
    return rows[0] if rows else None


def get(ids: list[int]) -> list[dict]:
    """These changes in this space, in the order given (unknown ids left out)."""
    _expire()
    out = []
    for i in ids:
        r = _row(i)
        if r:
            out.append(_public(r))
    return out


def recent(limit: int = 30, status: str | None = None) -> list[dict]:
    """Newest first: what the brain changed in this space, and what waits for an OK."""
    _expire()
    if status:
        rows = db.query("SELECT * FROM changes WHERE status = ? ORDER BY id DESC LIMIT ?", (status, limit))
    else:
        rows = db.query("SELECT * FROM changes ORDER BY id DESC LIMIT ?", (limit,))
    return [_public(r) for r in rows]


def details(refs: list[dict]) -> list[dict]:
    """What a set of recorded changes did, input and result included, across spaces: the context
    the brain needs to fix something it filed (core/replies.py). Unknown refs are left out."""
    out = []
    for ref in refs or []:
        try:
            with spaces.use(ref.get("space") or spaces.current()):
                r = _row(int(ref["id"]))
                if r:
                    out.append({**_public(r), "input": _load(r["input"]), "result": _load(r["result"])})
        except (KeyError, TypeError, ValueError):
            continue
    return out


def of_turn(turn: Turn) -> list[dict]:
    """The changes one chat reply recorded, across spaces, for the reply's Confirm and Undo buttons."""
    out = []
    for ref in turn.made:
        with spaces.use(ref["space"]):
            out += get([ref["id"]])
    return out


def _spec(name: str) -> ToolSpec | None:
    from .brain import tools  # here: the toolbox imports this module
    return tools.toolbox().get(name)


async def confirm(ids: list[int]) -> list[dict]:
    """Runs pending changes. Each comes back with its new status (done, failed, expired...)."""
    _expire()
    out = []
    for i in ids:
        r = _row(i)
        if not r:
            continue
        if r["status"] == "pending":
            spec = _spec(r["tool"])
            if spec is None:
                db.execute("UPDATE changes SET status = 'failed', error = ? WHERE id = ?",
                           (f"{r['tool']} isn't available any more", r["id"]))
            else:
                args = _load(r["input"]) or {}
                try:
                    result = await spec.handler(args)
                    before = _load(r["before"])
                    db.execute("UPDATE changes SET status = 'done', result = ?, summary = ?, done_at = ? WHERE id = ?",
                               (_dump(result), describe(spec, args, before, result), db.now_iso(), r["id"]))
                except Exception as e:
                    log.warning("confirmed change %s failed: %s", r["id"], e)
                    db.execute("UPDATE changes SET status = 'failed', error = ? WHERE id = ?", (str(e)[:500], r["id"]))
        out += get([r["id"]])
    return out


def cancel(ids: list[int]) -> list[dict]:
    for i in ids:
        db.execute("UPDATE changes SET status = 'cancelled', done_at = ? WHERE id = ? AND status = 'pending'",
                   (db.now_iso(), int(i)))
    return get(ids)


async def undo(ids: list[int]) -> list[dict]:
    """Reverses done changes, newest first (so two edits to one thing unwind in order). A change
    that can't be undone keeps its status and gets the reason in `error`."""
    out = []
    for i in sorted({int(x) for x in ids}, reverse=True):
        r = _row(i)
        if not r:
            continue
        spec = _spec(r["tool"])
        error = None
        if r["status"] != "done":
            error = f"It is {r['status']}, so there is nothing to undo."
        elif spec is None or spec.undo is None:
            error = f"{r['tool'].replace('_', ' ')} can't be undone from Noggin; change it in the app itself."
        else:
            try:
                note = await spec.undo({"input": _load(r["input"]) or {}, "result": _load(r["result"]),
                                        "before": _load(r["before"])})
                db.execute("UPDATE changes SET status = 'undone', undone_at = ?, error = NULL WHERE id = ?",
                           (db.now_iso(), r["id"]))
                db.log_activity("brain", "undo", f"Undid {r['summary']}" + (f": {note}" if note else ""),
                                {"change": r["id"]})
            except Exception as e:
                log.warning("undo of change %s failed: %s", r["id"], e)
                error = str(e)[:500] or type(e).__name__
        if error:
            db.execute("UPDATE changes SET error = ? WHERE id = ?", (error, r["id"]))
        out += [{**c, **({"error": error} if error else {})} for c in get([r["id"]])]
    return out


# --- the brain's own tools for this ---

def _ids(a: dict) -> list[int]:
    raw = a.get("ids") or ([a["id"]] if a.get("id") is not None else [])
    try:
        return [int(x) for x in raw]
    except (TypeError, ValueError):
        raise ConnectorError("ids are the change numbers from changes_list or a waiting_for_ok answer", status=400)


async def _list(a: dict):
    return recent(int(a.get("limit") or 15), a.get("status") or None)


async def _confirm(a: dict):
    ids, turn = _ids(a), current_turn()
    if turn is None:
        raise ConnectorError("Changes waiting for an OK are confirmed in the Noggin dashboard.", status=403)
    rows = [r for r in (_row(i) for i in ids) if r]
    mine = [r["id"] for r in rows if r["turn"] == turn.id]
    if mine:
        raise ConnectorError(f"Change {', '.join(map(str, mine))} was held in this same reply: only the owner can OK "
                             "it. Ask, and wait for their answer.", status=403)
    other = [r["id"] for r in rows if r["conversation"] != turn.conversation]
    if other:
        raise ConnectorError(f"Change {', '.join(map(str, other))} is from another chat; it can be confirmed "
                             "there or in the Memory tab.", status=403)
    return cancel(ids) if a.get("cancel") else await confirm(ids)


async def _undo(a: dict):
    return await undo(_ids(a))


IDS = {"type": "array", "items": {"type": "integer"}}

TOOLS = [
    ToolSpec("changes_list", "Changes you made recently through tools, newest first: id, summary, status (done, "
             "pending = waiting for {owner}'s OK, undone, cancelled, failed) and can_undo. status filters them.",
             obj_schema({"limit": {"type": "integer"}, "status": {"type": "string"}}), _list),
    ToolSpec("changes_confirm", "Run changes that are waiting for {owner}'s OK, after {owner} said yes in a "
             "message after you asked. cancel: true drops them instead (when {owner} says no). Never use it for "
             "changes held in the same reply.",
             obj_schema({"ids": IDS, "cancel": {"type": "boolean"}}, ["ids"]), _confirm),
    ToolSpec("changes_undo", "Undo changes you made (ids from changes_list), when {owner} asks to undo or "
             "take something back. Each comes back undone, or with an error saying why it can't be.",
             obj_schema({"ids": IDS}, ["ids"]), _undo),
]

def prompt_note() -> str:
    """Lines for the brain's "How to work" list, following the two settings."""
    s = get_settings()
    over = s.brain_confirm_over
    waits = []
    if s.brain_confirm_deletes:
        waits.append("Deleting anything waits for {owner}'s OK")
    if over > 0:
        waits.append(f"every change after the first {over} in one reply waits too" if waits else
                     f"Every change after the first {over} in one reply waits for {{owner}}'s OK")
    # Tools marked confirm (changes that keep acting after the chat) always wait, whatever the settings.
    waits.append("some changes that keep working after the chat always wait" if waits else
                 "Some changes that keep working after the chat always wait for {owner}'s OK")
    lines = []
    if waits:
        lines.append("- " + ", and ".join(waits) + ": the tool answers waiting_for_ok with a change id instead of "
                     "doing it. Say plainly what is waiting and ask; the chat shows Confirm and Cancel buttons. "
                     "When {owner} says yes in a later message, call changes_confirm with those ids.")
    if over > 0:
        lines.append(f"- Before changing more than {over} things at once, list them and ask first.")
    lines.append("- Your changes can be undone: when {owner} asks to undo or take something back, find it with "
                 "changes_list and use changes_undo.")
    return "\n".join(lines)
