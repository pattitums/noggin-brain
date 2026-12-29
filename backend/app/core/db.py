"""SQLite store for the brain: memories, the activity log, chat history and tokens.

One file, no server. FTS5 gives keyword recall over memories, activity and documents;
core/semantic.py adds search by meaning on top when an embedding model is set up.
"""

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

from . import spaces
from .config import get_settings

_lock = threading.Lock()
# One SQLite file per space (core/spaces.py): the main space keeps DATA_DIR/kms.db,
# another space uses DATA_DIR/spaces/<id>/kms.db, so its memories, chats and documents stay apart.
_conns: dict[str, sqlite3.Connection] = {}

SCHEMA = """
CREATE TABLE IF NOT EXISTS memories (
    id INTEGER PRIMARY KEY,
    text TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'fact',      -- fact | preference | person | project | event
    source TEXT,                             -- chat | dashboard | widget | notion | capacities | calendar
    ref TEXT,                                -- id/url of the source object, if any
    created_at TEXT NOT NULL
);
CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(text, content='memories', content_rowid='id');
CREATE TRIGGER IF NOT EXISTS memories_ai AFTER INSERT ON memories BEGIN
    INSERT INTO memories_fts(rowid, text) VALUES (new.id, new.text);
END;
CREATE TRIGGER IF NOT EXISTS memories_ad AFTER DELETE ON memories BEGIN
    INSERT INTO memories_fts(memories_fts, rowid, text) VALUES ('delete', old.id, old.text);
END;
CREATE TRIGGER IF NOT EXISTS memories_au AFTER UPDATE OF text ON memories BEGIN
    INSERT INTO memories_fts(memories_fts, rowid, text) VALUES ('delete', old.id, old.text);
    INSERT INTO memories_fts(rowid, text) VALUES (new.id, new.text);
END;

-- Everything a client adds through the API is logged here, so the brain has
-- context on what happened across calendar, Notion and Capacities.
CREATE TABLE IF NOT EXISTS activity (
    id INTEGER PRIMARY KEY,
    source TEXT NOT NULL,
    action TEXT NOT NULL,
    summary TEXT NOT NULL,
    payload TEXT,
    created_at TEXT NOT NULL
);
CREATE VIRTUAL TABLE IF NOT EXISTS activity_fts USING fts5(summary, content='activity', content_rowid='id');
CREATE TRIGGER IF NOT EXISTS activity_ai AFTER INSERT ON activity BEGIN
    INSERT INTO activity_fts(rowid, summary) VALUES (new.id, new.summary);
END;

-- Text from outside sources (notes, pages, synced objects) kept for search. A plugin
-- writes here with upsert_document(); (source, ref) is the object's identity.
CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY,
    source TEXT NOT NULL,                    -- the plugin id, e.g. capacities or notion
    ref TEXT NOT NULL,                       -- the object's id in that source
    title TEXT NOT NULL DEFAULT '',
    text TEXT NOT NULL,
    url TEXT,
    updated_at TEXT,                         -- last edited upstream, as the source gives it
    indexed_at TEXT NOT NULL,
    UNIQUE(source, ref)
);
CREATE VIRTUAL TABLE IF NOT EXISTS documents_fts USING fts5(title, text, content='documents', content_rowid='id');
CREATE TRIGGER IF NOT EXISTS documents_ai AFTER INSERT ON documents BEGIN
    INSERT INTO documents_fts(rowid, title, text) VALUES (new.id, new.title, new.text);
END;
CREATE TRIGGER IF NOT EXISTS documents_ad AFTER DELETE ON documents BEGIN
    INSERT INTO documents_fts(documents_fts, rowid, title, text) VALUES ('delete', old.id, old.title, old.text);
END;
CREATE TRIGGER IF NOT EXISTS documents_au AFTER UPDATE OF title, text ON documents BEGIN
    INSERT INTO documents_fts(documents_fts, rowid, title, text) VALUES ('delete', old.id, old.title, old.text);
    INSERT INTO documents_fts(rowid, title, text) VALUES (new.id, new.title, new.text);
END;

-- Embedding vectors for semantic search (core/semantic.py), one row per chunk of an item.
-- kind is memory | activity | document; rows for another model are ignored, so changing
-- EMBED_MODEL re-indexes everything.
CREATE TABLE IF NOT EXISTS embeddings (
    kind TEXT NOT NULL,
    item_id INTEGER NOT NULL,
    chunk INTEGER NOT NULL,
    model TEXT NOT NULL,
    text TEXT NOT NULL,
    vector BLOB NOT NULL,
    PRIMARY KEY (kind, item_id, chunk, model)
);

-- Memories the brain suggests after a chat (core/automemory.py). The owner keeps or skips
-- each one on the Memory tab; kept ones become rows in `memories`. Skipped ones stay, so the
-- same suggestion isn't made again.
CREATE TABLE IF NOT EXISTS memory_suggestions (
    id INTEGER PRIMARY KEY,
    text TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'fact',
    chat_id TEXT,                            -- the chat it came from
    status TEXT NOT NULL DEFAULT 'pending',  -- pending | kept | skipped
    memory_id INTEGER,                       -- the memory it became, once kept
    created_at TEXT NOT NULL,
    decided_at TEXT
);

CREATE TABLE IF NOT EXISTS conversations (
    id TEXT PRIMARY KEY,
    messages TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- Brain chats as the owner sees them (what was asked, what the brain said, which tools
-- it used), for the chat history list. `conversations` keeps the raw model messages.
CREATE TABLE IF NOT EXISTS chats (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    transcript TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- Things the app wants the owner to see: bill reminders, the morning brief...
-- `key` de-duplicates (the same reminder isn't posted twice).
CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY,
    key TEXT UNIQUE,
    source TEXT NOT NULL,
    title TEXT NOT NULL,
    body TEXT,
    url TEXT,
    created_at TEXT NOT NULL,
    read_at TEXT
);

-- Changes the brain made through its tools (core/changes.py): what ran, the state before,
-- so it can be undone, and changes waiting for the owner's OK (status pending).
CREATE TABLE IF NOT EXISTS changes (
    id INTEGER PRIMARY KEY,
    conversation TEXT,                       -- the brain chat it came from, if any
    turn TEXT,                               -- the chat turn that asked for it
    via TEXT NOT NULL,                       -- Brain | Capture | Claude ...
    tool TEXT NOT NULL,
    effect TEXT NOT NULL,                    -- write | delete
    summary TEXT NOT NULL,
    input TEXT NOT NULL,
    before TEXT,
    result TEXT,
    status TEXT NOT NULL,                    -- pending | done | failed | cancelled | expired | undone
    reason TEXT,                             -- why it waited: delete | bulk
    can_undo INTEGER NOT NULL DEFAULT 0,
    error TEXT,
    created_at TEXT NOT NULL,
    done_at TEXT,
    undone_at TEXT
);

-- Two-way sync between built-ins and outside services (core/twoway.py).
-- Which local item is which item in a service, and when each side last changed it.
CREATE TABLE IF NOT EXISTS sync_links (
    kind TEXT NOT NULL,                      -- tasks, ...
    connector TEXT NOT NULL,                 -- the connector plugin's id: todoist, ...
    local_id TEXT NOT NULL,
    external_id TEXT NOT NULL,
    remote_updated TEXT,                     -- when the service last changed it, as the service says
    local_updated TEXT,                      -- when Noggin last changed it, as sent to the service
    synced_at TEXT NOT NULL,
    skip_through INTEGER NOT NULL DEFAULT 0, -- local changes up to this sync_log seq lost to a newer remote one
    PRIMARY KEY (kind, connector, local_id)
);
CREATE UNIQUE INDEX IF NOT EXISTS sync_links_external ON sync_links(kind, connector, external_id);
-- Changes made in Noggin, waiting to be sent to each connected service.
CREATE TABLE IF NOT EXISTS sync_log (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    local_id TEXT NOT NULL,
    op TEXT NOT NULL,                        -- upsert | delete | an op of the built-in's (complete, reopen)
    at TEXT NOT NULL
);
-- Both sides changed the same item: the newer one won, the other is kept here so it can be put back.
CREATE TABLE IF NOT EXISTS sync_conflicts (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,
    connector TEXT NOT NULL,
    local_id TEXT,
    external_id TEXT,
    winner TEXT NOT NULL,                    -- local | remote | failed (the service refused a change)
    title TEXT NOT NULL,
    kept TEXT,                               -- the winning version (JSON)
    lost TEXT,                               -- the losing version (JSON), null when it was a delete
    note TEXT,
    created_at TEXT NOT NULL,
    resolved_at TEXT,
    resolution TEXT                          -- undone | dismissed
);

CREATE TABLE IF NOT EXISTS kv (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def path(space: str | None = None) -> Path:
    """The database file of a space (the current one by default)."""
    space = space or spaces.current()
    base = Path(get_settings().data_dir)
    return base / "kms.db" if spaces.is_main(space) else base / "spaces" / space / "kms.db"


def conn() -> sqlite3.Connection:
    space = spaces.current()
    c = _conns.get(space)
    if c is None:
        file = path(space)
        file.parent.mkdir(parents=True, exist_ok=True)
        c = sqlite3.connect(file, check_same_thread=False)
        c.row_factory = sqlite3.Row
        c.executescript(SCHEMA)
        _conns[space] = c
    return c


def execute(sql: str, params: tuple = ()) -> sqlite3.Cursor:
    with _lock:
        cur = conn().execute(sql, params)
        conn().commit()
        return cur


def query(sql: str, params: tuple = ()) -> list[dict]:
    with _lock:
        return [dict(r) for r in conn().execute(sql, params).fetchall()]


def _fts_query(text: str) -> str:
    # Quote each word so user text can't break FTS syntax; OR them for recall.
    words = [w.replace('"', "") for w in text.split() if w.strip()]
    return " OR ".join(f'"{w}"' for w in words) or '""'


# --- memories ---

def add_memory(text: str, kind: str = "fact", source: str | None = None, ref: str | None = None,
               memory_id: int | None = None, created_at: str | None = None) -> dict:
    """Saves a memory. `memory_id` and `created_at` put a forgotten one back as it was (undo);
    if that id has been taken since, it gets a new one."""
    if memory_id is not None and get_memory(memory_id):
        memory_id = None
    cur = execute(
        "INSERT INTO memories(id, text, kind, source, ref, created_at) VALUES (?,?,?,?,?,?)",
        (memory_id, text, kind, source, ref, created_at or now_iso()),
    )
    return {"id": cur.lastrowid, "text": text, "kind": kind, "source": source, "ref": ref}


def get_memory(memory_id: int) -> dict | None:
    rows = query("SELECT * FROM memories WHERE id = ?", (int(memory_id),))
    return rows[0] if rows else None


def update_memory(memory_id: int, text: str | None = None, kind: str | None = None) -> dict | None:
    """Changes a memory's text or kind. Its search-by-meaning vectors are dropped, so the
    index loop embeds the new text within a minute (keyword search sees it at once)."""
    old = get_memory(memory_id)
    if not old:
        return None
    text = text if text is not None and text.strip() else old["text"]
    kind = kind or old["kind"]
    execute("UPDATE memories SET text = ?, kind = ? WHERE id = ?", (text.strip(), kind, old["id"]))
    if text.strip() != old["text"]:
        execute("DELETE FROM embeddings WHERE kind = 'memory' AND item_id = ?", (old["id"],))
    return get_memory(old["id"])


def search_memories(q: str, limit: int = 10) -> list[dict]:
    return query(
        "SELECT m.* FROM memories_fts f JOIN memories m ON m.id = f.rowid "
        "WHERE memories_fts MATCH ? ORDER BY rank LIMIT ?",
        (_fts_query(q), limit),
    )


def recent_memories(limit: int = 30) -> list[dict]:
    return query("SELECT * FROM memories ORDER BY id DESC LIMIT ?", (limit,))


def delete_memory(memory_id: int) -> None:
    execute("DELETE FROM memories WHERE id = ?", (memory_id,))
    execute("DELETE FROM embeddings WHERE kind = 'memory' AND item_id = ?", (memory_id,))


# --- memory suggestions ---

def add_suggestion(text: str, kind: str, chat_id: str | None) -> dict:
    cur = execute("INSERT INTO memory_suggestions(text, kind, chat_id, created_at) VALUES (?,?,?,?)",
                  (text, kind, chat_id, now_iso()))
    return {"id": cur.lastrowid, "text": text, "kind": kind, "chat_id": chat_id, "status": "pending"}


def list_suggestions(status: str = "pending", limit: int = 50) -> list[dict]:
    """Newest first, with the title of the chat each came from."""
    return query(
        "SELECT s.*, c.title AS chat_title FROM memory_suggestions s LEFT JOIN chats c ON c.id = s.chat_id "
        "WHERE s.status = ? ORDER BY s.id DESC LIMIT ?", (status, limit))


def get_suggestion(suggestion_id: int) -> dict | None:
    rows = query("SELECT * FROM memory_suggestions WHERE id = ?", (suggestion_id,))
    return rows[0] if rows else None


def decide_suggestion(suggestion_id: int, status: str, memory_id: int | None = None) -> None:
    execute("UPDATE memory_suggestions SET status = ?, memory_id = ?, decided_at = ? WHERE id = ?",
            (status, memory_id, now_iso(), suggestion_id))


# --- activity ---

def log_activity(source: str, action: str, summary: str, payload: dict | None = None) -> int:
    """Adds an entry to the activity log and returns its id."""
    cur = execute(
        "INSERT INTO activity(source, action, summary, payload, created_at) VALUES (?,?,?,?,?)",
        (source, action, summary, json.dumps(payload) if payload else None, now_iso()),
    )
    return cur.lastrowid


def recent_activity(limit: int = 20) -> list[dict]:
    return query("SELECT id, source, action, summary, created_at FROM activity ORDER BY id DESC LIMIT ?", (limit,))


def search_activity(q: str, limit: int = 10) -> list[dict]:
    return query(
        "SELECT a.id, a.source, a.action, a.summary, a.created_at FROM activity_fts f "
        "JOIN activity a ON a.id = f.rowid WHERE activity_fts MATCH ? ORDER BY rank LIMIT ?",
        (_fts_query(q), limit),
    )


# --- documents (text from outside sources, for search) ---

def upsert_document(source: str, ref: str, title: str, text: str, url: str | None = None,
                    updated_at: str | None = None) -> int:
    """Adds or updates one object from a source. Unchanged text keeps its embeddings;
    changed text is re-embedded by semantic.index_pending(). Returns the document id."""
    title, text = title or "", text or ""
    with _lock:
        c = conn()
        row = c.execute("SELECT id, title, text FROM documents WHERE source = ? AND ref = ?", (source, ref)).fetchone()
        if row is None:
            cur = c.execute(
                "INSERT INTO documents(source, ref, title, text, url, updated_at, indexed_at) VALUES (?,?,?,?,?,?,?)",
                (source, ref, title, text, url, updated_at, now_iso()))
            c.commit()
            return cur.lastrowid
        if row["title"] != title or row["text"] != text:
            c.execute("UPDATE documents SET title = ?, text = ?, url = ?, updated_at = ?, indexed_at = ? WHERE id = ?",
                      (title, text, url, updated_at, now_iso(), row["id"]))
            c.execute("DELETE FROM embeddings WHERE kind = 'document' AND item_id = ?", (row["id"],))
        else:
            c.execute("UPDATE documents SET url = ?, updated_at = ? WHERE id = ?", (url, updated_at, row["id"]))
        c.commit()
        return row["id"]


def delete_documents(source: str, keep_refs=None) -> int:
    """Deletes a source's documents, except those whose ref is in keep_refs
    (pass the refs still upstream after a full sync). Returns how many were deleted."""
    keep = set(keep_refs or [])
    gone = [r["id"] for r in query("SELECT id, ref FROM documents WHERE source = ?", (source,)) if r["ref"] not in keep]
    for i in range(0, len(gone), 500):
        part = gone[i:i + 500]
        marks = ",".join("?" * len(part))
        execute(f"DELETE FROM embeddings WHERE kind = 'document' AND item_id IN ({marks})", tuple(part))
        execute(f"DELETE FROM documents WHERE id IN ({marks})", tuple(part))
    return len(gone)


def delete_document(source: str, ref: str) -> bool:
    """Deletes one object from a source's local copy (it was deleted, completed or trashed upstream)."""
    rows = query("SELECT id FROM documents WHERE source = ? AND ref = ?", (source, ref))
    for r in rows:
        execute("DELETE FROM embeddings WHERE kind = 'document' AND item_id = ?", (r["id"],))
        execute("DELETE FROM documents WHERE id = ?", (r["id"],))
    return bool(rows)


def document_stamps(source: str) -> dict[str, str | None]:
    """{ref: updated_at} for a source, so a sync can skip objects that haven't changed."""
    return {r["ref"]: r["updated_at"] for r in query("SELECT ref, updated_at FROM documents WHERE source = ?", (source,))}


def get_document(doc_id: int) -> dict | None:
    rows = query("SELECT * FROM documents WHERE id = ?", (doc_id,))
    return rows[0] if rows else None


def search_documents(q: str, limit: int = 10, source: str | None = None) -> list[dict]:
    where = " AND d.source = ?" if source else ""
    params = (_fts_query(q), source, limit) if source else (_fts_query(q), limit)
    return query(
        "SELECT d.id, d.source, d.ref, d.title, d.url, d.updated_at, "
        "snippet(documents_fts, 1, '', '', '…', 40) AS snippet FROM documents_fts f "
        f"JOIN documents d ON d.id = f.rowid WHERE documents_fts MATCH ?{where} ORDER BY rank LIMIT ?",
        params,
    )


def find_documents(source: str, q: str = "", limit: int = 10) -> list[dict]:
    """A source's documents for a title picker: titles containing q first (those starting
    with it before the rest), then text matches by word prefix. Empty q gives the newest."""
    cols = "id, source, ref, title, url, updated_at, substr(text, 1, 120) AS head"
    q = " ".join(q.split())
    if not q:
        return query(f"SELECT {cols} FROM documents WHERE source = ? AND title != '' "
                     "ORDER BY updated_at DESC LIMIT ?", (source, limit))
    like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    rows = query(f"SELECT {cols} FROM documents WHERE source = ? AND title LIKE ? ESCAPE '\\' "
                 "ORDER BY lower(title) LIKE lower(?) || '%' DESC, length(title) LIMIT ?", (source, like, q, limit))
    if len(rows) < limit:
        words = [w.replace('"', "") for w in q.split() if w.replace('"', "")]
        fts = " AND ".join(f'"{w}"*' for w in words)
        seen = {r["id"] for r in rows}
        more = query("SELECT d.id, d.source, d.ref, d.title, d.url, d.updated_at, substr(d.text, 1, 120) AS head "
                     "FROM documents_fts f JOIN documents d ON d.id = f.rowid "
                     "WHERE documents_fts MATCH ? AND d.source = ? AND d.title != '' ORDER BY rank LIMIT ?",
                     (fts, source, limit)) if fts else []
        rows += [r for r in more if r["id"] not in seen][: limit - len(rows)]
    return rows


def count_documents() -> dict[str, int]:
    return {r["source"]: r["n"] for r in query("SELECT source, COUNT(*) AS n FROM documents GROUP BY source")}


# --- conversations ---

def load_conversation(conv_id: str) -> list[dict]:
    rows = query("SELECT messages FROM conversations WHERE id = ?", (conv_id,))
    return json.loads(rows[0]["messages"]) if rows else []


def save_conversation(conv_id: str, messages: list[dict]) -> None:
    execute(
        "INSERT INTO conversations(id, messages, updated_at) VALUES (?,?,?) "
        "ON CONFLICT(id) DO UPDATE SET messages=excluded.messages, updated_at=excluded.updated_at",
        (conv_id, json.dumps(messages), now_iso()),
    )


# --- chat history (what the dashboard lists and reopens) ---

def _title(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= 60 else text[:57].rstrip() + "…"


def add_chat_turn(chat_id: str, user_text: str, reply: str, tool_calls: list[dict] | None = None,
                  changes: list[dict] | None = None, images: list[str] | None = None) -> None:
    """Appends one exchange to a chat, creating the chat (titled by its first message) if new.
    `changes` are the reply's recorded changes (core/changes.py); only their space and id are kept,
    so a reopened chat shows their current state. `images` are refs of the photos sent with the
    message (core/images.py), shown while they are still kept."""
    turn = [{"role": "user", "text": user_text, **({"images": images} if images else {})},
            {"role": "brain", "text": reply,
             "tools": [{"name": t.get("name"), "input": t.get("input"),
                        **({"ok": False, "error": t.get("error") or ""} if t.get("ok") is False else {})}
                       for t in tool_calls or []],
             **({"changes": [{"space": c["space"], "id": c["id"]} for c in changes]} if changes else {})}]
    rows = query("SELECT transcript FROM chats WHERE id = ?", (chat_id,))
    now = now_iso()
    if rows:
        execute("UPDATE chats SET transcript = ?, updated_at = ? WHERE id = ?",
                (json.dumps(json.loads(rows[0]["transcript"]) + turn), now, chat_id))
    else:
        execute("INSERT INTO chats(id, title, transcript, created_at, updated_at) VALUES (?,?,?,?,?)",
                (chat_id, _title(user_text) or "Chat", json.dumps(turn), now, now))


def list_chats(q: str | None = None, limit: int = 50) -> list[dict]:
    """Newest first. `q` matches the title or anything said in the chat."""
    _backfill_chats()
    rows = query("SELECT id, title, transcript, created_at, updated_at FROM chats ORDER BY updated_at DESC")
    out = []
    for r in rows:
        transcript = json.loads(r["transcript"])
        if q and q.lower() not in (r["title"] + " " + " ".join(m.get("text", "") for m in transcript)).lower():
            continue
        last = next((m["text"] for m in reversed(transcript) if m.get("text")), "")
        out.append({"id": r["id"], "title": r["title"], "preview": _title(last), "messages": len(transcript),
                    "created_at": r["created_at"], "updated_at": r["updated_at"]})
        if len(out) >= limit:
            break
    return out


def chat_turns_since(since: str) -> list[dict]:
    """Every turn of the chats touched since `since` (ISO time), as {"user", "tools", "at"}:
    what the owner wrote and the names of the tools the brain used for it."""
    _backfill_chats()
    out = []
    for r in query("SELECT transcript, updated_at FROM chats WHERE updated_at >= ?", (since,)):
        user = None
        for m in json.loads(r["transcript"]):
            if m.get("role") == "user":
                user = m.get("text") or ""
            elif m.get("role") == "brain" and user is not None:
                out.append({"user": user, "tools": [t.get("name") for t in m.get("tools") or []], "at": r["updated_at"]})
                user = None
    return out


def get_chat(chat_id: str) -> dict | None:
    _backfill_chats()
    rows = query("SELECT * FROM chats WHERE id = ?", (chat_id,))
    if not rows:
        return None
    r = rows[0]
    return {**r, "messages": json.loads(r.pop("transcript"))}


def rename_chat(chat_id: str, title: str) -> bool:
    return execute("UPDATE chats SET title = ? WHERE id = ?", (_title(title) or "Chat", chat_id)).rowcount > 0


def delete_chat(chat_id: str) -> None:
    """Deletes the chat and the model's copy of it, so it can't be continued either."""
    execute("DELETE FROM chats WHERE id = ?", (chat_id,))
    execute("DELETE FROM conversations WHERE id = ? OR id LIKE ?", (chat_id, f"%:{chat_id}"))


def _text_of(content) -> str:
    if isinstance(content, str):
        return content
    parts = []
    for b in content or []:
        if not isinstance(b, dict):
            continue
        if b.get("type") == "text" and not b.get("text", "").startswith("<context>"):
            parts.append(b["text"])
        elif b.get("type") in ("image", "image_url"):
            parts.append("(photo)")
    return "\n".join(p for p in parts if p.strip())


def transcript_from_messages(messages: list[dict]) -> list[dict]:
    """Turns stored model messages (Anthropic, OpenAI-style or Ollama) into what the dashboard shows."""
    out: list[dict] = []
    for m in messages:
        role, content = m.get("role"), m.get("content")
        if role == "user":
            if isinstance(content, list) and all(isinstance(b, dict) and b.get("type") == "tool_result" for b in content):
                continue  # tool results, not something the owner typed
            out.append({"role": "user", "text": _text_of(content)})
        elif role == "assistant":
            tools = [{"name": b.get("name"), "input": b.get("input")} for b in content or []
                     if isinstance(content, list) and isinstance(b, dict) and b.get("type") == "tool_use"]
            for tc in m.get("tool_calls") or []:
                fn = tc.get("function", {})
                args = fn.get("arguments")
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except ValueError:
                        pass
                tools.append({"name": fn.get("name"), "input": args})
            text = _text_of(content)
            if out and out[-1]["role"] == "brain":  # the tool loop: one reply made of several model turns
                prev = out[-1]
                prev["tools"] += tools
                prev["text"] = "\n\n".join(t for t in (prev["text"], text) if t.strip())
            else:
                out.append({"role": "brain", "text": text, "tools": tools})
    return out


_backfilled = False


def _backfill_chats() -> None:
    """Chats saved before the history list existed live only in `conversations`; copy them once."""
    global _backfilled
    if _backfilled or kv_get("chats_backfilled"):
        _backfilled = True
        return
    known = {r["id"] for r in query("SELECT id FROM chats")}
    newest: dict[str, dict] = {}
    for r in query("SELECT id, messages, updated_at FROM conversations ORDER BY updated_at"):
        chat_id = r["id"].split(":", 1)[-1]
        if chat_id not in known:
            newest[chat_id] = r  # if the chat moved between models, keep the most recent copy
    for chat_id, r in newest.items():
        transcript = transcript_from_messages(json.loads(r["messages"]))
        first = next((m["text"] for m in transcript if m["role"] == "user" and m["text"]), "")
        if transcript:
            execute("INSERT OR IGNORE INTO chats(id, title, transcript, created_at, updated_at) VALUES (?,?,?,?,?)",
                    (chat_id, _title(first) or "Chat", json.dumps(transcript), r["updated_at"], r["updated_at"]))
    kv_set("chats_backfilled", now_iso())
    _backfilled = True


# --- key/value (OAuth tokens etc.) ---

def kv_get(key: str) -> str | None:
    rows = query("SELECT value FROM kv WHERE key = ?", (key,))
    return rows[0]["value"] if rows else None


def kv_set(key: str, value: str) -> None:
    execute(
        "INSERT INTO kv(key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, value),
    )


# --- notifications ---

def notify(source: str, title: str, body: str | None = None, url: str | None = None, key: str | None = None) -> bool:
    """Post a notification. Returns False if one with the same key already exists."""
    cur = execute(
        "INSERT OR IGNORE INTO notifications(key, source, title, body, url, created_at) VALUES (?,?,?,?,?,?)",
        (key, source, title, body, url, now_iso()),
    )
    return cur.rowcount == 1


def list_notifications(unread_only: bool = False, limit: int = 50) -> list[dict]:
    where = "WHERE read_at IS NULL" if unread_only else ""
    return query(f"SELECT * FROM notifications {where} ORDER BY id DESC LIMIT ?", (limit,))


def mark_read(notification_id: int | None = None) -> None:
    if notification_id is None:
        execute("UPDATE notifications SET read_at = ? WHERE read_at IS NULL", (now_iso(),))
    else:
        execute("UPDATE notifications SET read_at = ? WHERE id = ?", (now_iso(), notification_id))
