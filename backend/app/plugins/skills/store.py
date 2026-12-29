"""Skills: procedures the brain follows the same way each time, in each space's own database.

A skill is a name, a line on when to use it, and its steps in Markdown. Suggested skills
(from suggest.py) wait with status "suggested" until the owner keeps or skips them; skipped
ones stay so the same procedure isn't suggested again."""

import re
import uuid

from ...core import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS skills (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    use_when TEXT NOT NULL DEFAULT '',   -- one line: the requests it is for
    steps TEXT NOT NULL DEFAULT '',      -- Markdown, usually a numbered list
    status TEXT NOT NULL DEFAULT 'active',  -- active | suggested | skipped
    source TEXT NOT NULL DEFAULT 'brain',   -- brain | owner | suggested
    chat_id TEXT,                        -- the chat it was worked out in
    why TEXT,                            -- for a suggestion: what it was based on
    uses INTEGER NOT NULL DEFAULT 0,
    last_used TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
)
"""
STATUSES = ("active", "suggested", "skipped")
_ready: set[str] = set()


def _ensure() -> None:
    key = str(db.path())
    if key not in _ready:
        db.execute(SCHEMA)
        if "why" not in {c["name"] for c in db.query("PRAGMA table_info(skills)")}:
            db.execute("ALTER TABLE skills ADD COLUMN why TEXT")  # databases from before suggestions said why
        _ready.add(key)


def norm(name: str) -> str:
    return re.sub(r"[^\w]+", " ", (name or "").lower()).strip()


def _with_chat(rows: list[dict]) -> list[dict]:
    for r in rows:
        chat = db.query("SELECT title FROM chats WHERE id = ?", (r["chat_id"],)) if r.get("chat_id") else []
        r["chat_title"] = chat[0]["title"] if chat else None
    return rows


def all_skills(status: str = "active") -> list[dict]:
    """Active skills most used first; suggestions and skipped ones newest first."""
    _ensure()
    order = "uses DESC, lower(name)" if status == "active" else "created_at DESC, rowid DESC"
    return _with_chat(db.query(f"SELECT * FROM skills WHERE status = ? ORDER BY {order}", (status,)))


def get(skill_id: str) -> dict | None:
    _ensure()
    rows = db.query("SELECT * FROM skills WHERE id = ?", (skill_id,))
    return _with_chat(rows)[0] if rows else None


def find(ref: str, status: str | None = "active") -> dict | None:
    """By id, or by name in any case and spacing, since the brain usually knows only the name."""
    r = get(ref or "")
    if r and (status is None or r["status"] == status):
        return r
    key = norm(ref)
    for s in db.query("SELECT * FROM skills" + (" WHERE status = ?" if status else ""), (status,) if status else ()):
        if norm(s["name"]) == key:
            return _with_chat([s])[0]
    return None


def create(name: str, use_when: str, steps: str, status: str = "active", source: str = "brain",
           chat_id: str | None = None, skill_id: str | None = None, why: str | None = None) -> dict:
    _ensure()
    sid, now = skill_id or uuid.uuid4().hex[:10], db.now_iso()
    db.execute("INSERT INTO skills(id, name, use_when, steps, status, source, chat_id, why, created_at, updated_at) "
               "VALUES (?,?,?,?,?,?,?,?,?,?)", (sid, name, use_when, steps, status, source, chat_id, why, now, now))
    return get(sid)


def restore(skill: dict) -> dict:
    """Puts back a skill exactly as it was (for undo)."""
    _ensure()
    db.execute("DELETE FROM skills WHERE id = ?", (skill["id"],))
    cols = ("id", "name", "use_when", "steps", "status", "source", "chat_id", "why", "uses", "last_used", "created_at", "updated_at")
    db.execute(f"INSERT INTO skills({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})",
               tuple(skill.get(c) for c in cols))
    return get(skill["id"])


def update(skill_id: str, **fields) -> dict | None:
    _ensure()
    fields = {k: v for k, v in fields.items() if k in ("name", "use_when", "steps", "status", "source")}
    if fields:
        sets = ", ".join(f"{k} = ?" for k in fields)
        db.execute(f"UPDATE skills SET {sets}, updated_at = ? WHERE id = ?", (*fields.values(), db.now_iso(), skill_id))
    return get(skill_id)


def used(skill_id: str) -> None:
    db.execute("UPDATE skills SET uses = uses + 1, last_used = ? WHERE id = ?", (db.now_iso(), skill_id))


def delete(skill_id: str) -> bool:
    _ensure()
    return db.execute("DELETE FROM skills WHERE id = ?", (skill_id,)).rowcount == 1
