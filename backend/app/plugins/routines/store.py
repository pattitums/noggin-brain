"""Routines and their past runs, in each space's own database (core/db.py)."""

import json
import uuid

from ...core import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS routines (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    schedule TEXT NOT NULL,              -- JSON, see schedule.py
    steps TEXT NOT NULL DEFAULT '[]',    -- JSON list of {"tool", "input", "label"}: run with no AI
    prompt TEXT NOT NULL DEFAULT '',     -- what the brain should do with the results (or on its own)
    level TEXT NOT NULL DEFAULT '',      -- where AI starts on the model ladder, '' = ROUTINES_TIER
    notify INTEGER NOT NULL DEFAULT 1,   -- post the result as a notification
    enabled INTEGER NOT NULL DEFAULT 1,
    next_run TEXT,                       -- local ISO time of the next run
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS routine_runs (
    id INTEGER PRIMARY KEY,
    routine_id TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    ok INTEGER,
    output TEXT,
    model TEXT,                          -- the model that wrote it, '' when no AI ran
    trigger TEXT NOT NULL                -- schedule | manual | missed
);
CREATE INDEX IF NOT EXISTS routine_runs_by_routine ON routine_runs(routine_id, id);
"""

# _ensure() runs SCHEMA one statement at a time (split on ";"), so keep semicolons out of its comments.
_ready: set[str] = set()


def _ensure() -> None:
    key = str(db.path())
    if key not in _ready:
        for statement in SCHEMA.split(";"):
            if statement.strip():
                db.execute(statement)
        _ready.add(key)


def _row(r: dict) -> dict:
    r = dict(r)
    r["schedule"] = json.loads(r["schedule"])
    r["steps"] = json.loads(r["steps"] or "[]")
    r["notify"], r["enabled"] = bool(r["notify"]), bool(r["enabled"])
    return r


def all_routines() -> list[dict]:
    _ensure()
    return [_row(r) for r in db.query("SELECT * FROM routines ORDER BY created_at")]


def get(routine_id: str) -> dict | None:
    _ensure()
    rows = db.query("SELECT * FROM routines WHERE id = ?", (routine_id,))
    return _row(rows[0]) if rows else None


def find(ref: str) -> dict | None:
    """By id, or by name (case-insensitive) since the brain often knows only the name."""
    r = get(ref)
    if r:
        return r
    rows = db.query("SELECT * FROM routines WHERE lower(name) = lower(?)", (ref.strip(),))
    return _row(rows[0]) if len(rows) == 1 else None


def create(name: str, schedule: dict, steps: list, prompt: str, level: str, notify: bool, next_run: str) -> dict:
    _ensure()
    rid, now = uuid.uuid4().hex[:10], db.now_iso()
    db.execute("INSERT INTO routines(id, name, schedule, steps, prompt, level, notify, enabled, next_run, created_at, "
               "updated_at) VALUES (?,?,?,?,?,?,?,1,?,?,?)",
               (rid, name, json.dumps(schedule), json.dumps(steps), prompt, level, int(notify), next_run, now, now))
    return get(rid)


def update(routine_id: str, **fields) -> dict | None:
    _ensure()
    cols = []
    for k, v in fields.items():
        if k in ("schedule", "steps"):
            v = json.dumps(v)
        elif k in ("notify", "enabled"):
            v = int(bool(v))
        cols.append((k, v))
    if cols:
        sets = ", ".join(f"{k} = ?" for k, _ in cols)
        db.execute(f"UPDATE routines SET {sets}, updated_at = ? WHERE id = ?",
                   tuple(v for _, v in cols) + (db.now_iso(), routine_id))
    return get(routine_id)


def delete(routine_id: str) -> bool:
    _ensure()
    gone = db.execute("DELETE FROM routines WHERE id = ?", (routine_id,)).rowcount == 1
    db.execute("DELETE FROM routine_runs WHERE routine_id = ?", (routine_id,))
    return gone


def start_run(routine_id: str, started_at: str, trigger: str) -> int:
    _ensure()
    return db.execute("INSERT INTO routine_runs(routine_id, started_at, trigger) VALUES (?,?,?)",
                      (routine_id, started_at, trigger)).lastrowid


def finish_run(run_id: int, finished_at: str, ok: bool, output: str, model: str, keep: int) -> None:
    db.execute("UPDATE routine_runs SET finished_at = ?, ok = ?, output = ?, model = ? WHERE id = ?",
               (finished_at, int(ok), output, model, run_id))
    rid = db.query("SELECT routine_id FROM routine_runs WHERE id = ?", (run_id,))[0]["routine_id"]
    db.execute("DELETE FROM routine_runs WHERE routine_id = ? AND id NOT IN "
               "(SELECT id FROM routine_runs WHERE routine_id = ? ORDER BY id DESC LIMIT ?)", (rid, rid, max(keep, 1)))


def runs(routine_id: str, limit: int = 10) -> list[dict]:
    _ensure()
    rows = db.query("SELECT * FROM routine_runs WHERE routine_id = ? ORDER BY id DESC LIMIT ?", (routine_id, limit))
    for r in rows:
        r["ok"] = None if r["ok"] is None else bool(r["ok"])
    return rows


def last_run(routine_id: str) -> dict | None:
    got = runs(routine_id, 1)
    return got[0] if got else None
