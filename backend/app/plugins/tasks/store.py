"""Where tasks live: in Noggin's database (the default) or in Todoist.

TASKS_STORE picks it:
  local    Noggin's own list (one per space), with repeats, deadlines and reminders
  todoist  your Todoist account, through the Todoist plugin
  auto     (default) Todoist when the Todoist plugin is on and has a token, otherwise local

Both stores return the same plain task:
  {id, content, description, due, due_string, recurring, overdue, priority (1 urgent .. 4 none),
   project, labels, deadline, url, store}
`due` is "YYYY-MM-DD", or "YYYY-MM-DDTHH:MM:00" with a time (local time).
"""

import json
import re
from datetime import date, timedelta

from ...core import db, twoway
from ...core.config import local_today
from ...core.errors import ConnectorError
from ...core.plugin import active_plugins, plugin_ready
from ...core import plain_dates as dates
from .settings import settings

LOCAL_URL = "/?tab=tasks&task="
SOURCE = "tasks"  # documents copy for the brain's find


def which() -> str:
    """'local' or 'todoist'. Decided from settings, not from whether Todoist answers right now,
    so a Todoist outage never sends new tasks to the other list."""
    want = settings().store.strip().lower()
    if want in ("local", "todoist"):
        return want
    if "todoist" not in active_plugins():
        return "local"
    from ..todoist.settings import settings as todoist_settings
    return "todoist" if todoist_settings().token else "local"


def current():
    return TodoistStore() if which() == "todoist" else LocalStore()


def list_names() -> list[str]:
    """The lists with their own button on the Tasks tab (TASKS_LISTS). Each is a project of that name."""
    out: dict[str, str] = {}
    for name in settings().lists.split(","):
        name = name.strip().lstrip("#").strip()
        if name and name.lower() != "inbox":
            out.setdefault(name.lower(), name)
    return list(out.values())


def _plain(name: str | None) -> str:
    return re.sub(r"[\W_]+", "", (name or "").lower())


def find_list(name: str | None) -> str | None:
    """The list meant by a name, whatever its case, spaces or hyphens: "to-buy" is "To buy"."""
    want = _plain(name)
    return next((n for n in list_names() if want and _plain(n) == want), None)


def _clean_labels(v) -> list[str]:
    if not v:
        return []
    if isinstance(v, str):
        v = v.split(",")
    return [str(x).strip().lstrip("@") for x in v if str(x).strip()]


def _deadline(v: str | None, today: date) -> str | None:
    """A deadline is a date only. 'none' clears it."""
    if v is None:
        return None
    d = _parse(v, today)
    return d.date.isoformat() if d.date else ""


# ---------------------------------------------------------------- filters (Noggin's list)

def _term(term: str, t: dict, today: date):
    """One filter term against one task, Todoist style. Returns bool, or raises ValueError."""
    term = term.strip()
    neg = term.startswith("!")
    term = term.lstrip("!").strip().lower()
    day = (t["due"] or "")[:10]
    dl = t.get("deadline") or ""
    if term in ("", "all"):
        ok = True
    elif term in ("today", "tod"):
        ok = day == today.isoformat()
    elif term == "overdue":
        ok = bool(day) and day < today.isoformat()
    elif term in ("tomorrow", "tmr"):
        ok = day == (today + timedelta(days=1)).isoformat()
    elif term in ("no date", "no due date"):
        ok = not day
    elif term in ("subtask", "subtasks"):
        ok = bool(t.get("parent_id"))
    elif term == "recurring":
        ok = t["recurring"]
    elif term == "no deadline":
        ok = not dl
    elif term == "deadline":
        ok = bool(dl)
    elif m := re.fullmatch(r"(?:next )?(\d+) days?", term):
        ok = bool(day) and today.isoformat() <= day <= (today + timedelta(days=int(m.group(1)))).isoformat()
    elif m := re.fullmatch(r"deadline (?:in |within |before )?(?:next )?(\d+) days?", term):
        ok = bool(dl) and dl <= (today + timedelta(days=int(m.group(1)))).isoformat()
    elif m := re.fullmatch(r"(?:priority )?p([1-4])", term):
        ok = t["priority"] == int(m.group(1))
    elif term.startswith("##"):
        ok = (t["project"] or "Inbox").lower().startswith(term[2:].strip().lower())
    elif term.startswith("#"):
        ok = (t["project"] or "Inbox").lower() == term[1:].strip().lower()
    elif term.startswith("@"):
        ok = term[1:].strip() in [x.lower() for x in t["labels"]]
    elif term.startswith("search:"):
        words = term[7:].split()
        hay = f"{t['content']} {t.get('description') or ''}".lower()
        ok = all(w in hay for w in words)
    else:
        d = dates.parse(term, today)  # "dec 20", "fri": tasks due that day
        if not d.date:
            raise ValueError
        ok = day == d.date.isoformat()
    return ok != neg


def matches(flt: str, t: dict, today: date) -> bool:
    """'today | overdue', '#Work & p1', '@errand', 'search: milk', '7 days', 'p1 | p2', '!#Work'.
    & binds tighter than |, as in Todoist. Brackets aren't supported."""
    try:
        return any(all(_term(x, t, today) for x in part.split("&")) for part in flt.split("|"))
    except ValueError:
        raise ConnectorError(f"I can't read the filter '{flt}'. Use terms like today, overdue, 7 days, "
                             "#Project, @label, p1, search: words, joined with & and |.", status=400)


# ---------------------------------------------------------------- local (Noggin's database)

SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    content TEXT NOT NULL, description TEXT,
    project TEXT, labels TEXT NOT NULL DEFAULT '[]', priority INTEGER NOT NULL DEFAULT 4,
    due_date TEXT, due_time TEXT, every TEXT, after_done INTEGER NOT NULL DEFAULT 0,
    deadline TEXT,
    completed_at TEXT, ref TEXT, created_at TEXT NOT NULL, updated_at TEXT
);
CREATE INDEX IF NOT EXISTS tasks_items_open ON tasks_items(completed_at, due_date);
CREATE TABLE IF NOT EXISTS tasks_done (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL, content TEXT NOT NULL, due_date TEXT, done_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tasks_comments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL, text TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS tasks_comments_task ON tasks_comments(task_id);
CREATE TABLE IF NOT EXISTS tasks_filters (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE, query TEXT NOT NULL, created_at TEXT NOT NULL
);
"""
# Columns added after the first release, for databases made before them.
LATER_COLUMNS = ["ALTER TABLE tasks_done ADD COLUMN before_row TEXT",
                 "ALTER TABLE tasks_items ADD COLUMN parent_id INTEGER"]

COLS = ("t.*, (SELECT count(*) FROM tasks_comments c WHERE c.task_id = t.id) AS comments, "
        "(SELECT count(*) FROM tasks_items k WHERE k.parent_id = t.id AND k.completed_at IS NULL) AS subtasks")
_ready: set[tuple] = set()


def _db():
    """The current space's database, with the tasks tables made on first use."""
    key = (str(db.path()), id(db.conn()))
    if key not in _ready:
        db.conn().executescript(SCHEMA)
        for sql in LATER_COLUMNS:
            try:
                db.conn().execute(sql)
            except Exception:  # already there
                pass
        db.conn().commit()
        _ready.add(key)
    return db


def _row_to_task(r: dict, today: date | None = None) -> dict:
    today = today or local_today()
    due = r["due_date"]
    if due and r["due_time"]:
        due = f"{due}T{r['due_time']}:00"
    d = dates.Due(date.fromisoformat(r["due_date"]) if r["due_date"] else None, r["due_time"], r["every"],
                  bool(r["after_done"]))
    return {
        "id": str(r["id"]),
        "content": r["content"],
        "description": r["description"] or None,
        "due": due,
        "due_string": dates.describe(d) or None,
        "recurring": bool(r["every"]),
        "overdue": bool(r["due_date"]) and r["due_date"] < today.isoformat(),
        "priority": int(r["priority"] or 4),
        "project": r["project"] or "Inbox",
        "labels": json.loads(r["labels"] or "[]"),
        "deadline": r["deadline"] or None,
        "url": LOCAL_URL + str(r["id"]),
        "store": "local",
        "completed": bool(r["completed_at"]),
        "comments": int(r.get("comments") or 0),
        "parent_id": str(r["parent_id"]) if r.get("parent_id") else None,
        "subtasks": int(r.get("subtasks") or 0),
    }


_BLANK = {"content": "", "description": None, "due": None, "recurring": False, "priority": 4, "project": "Inbox",
          "labels": [], "deadline": None, "parent_id": None}


def _parse(text: str | None, today: date) -> dates.Due:
    try:
        return dates.parse(text, today)
    except ValueError as e:
        raise ConnectorError(str(e), status=400)


def _sort_key(t: dict):
    return (t["due"] or "9999", t["priority"], t["content"].lower())


def _changed(task_id, op: str = "upsert") -> None:
    """Tells two-way sync (core/twoway.py) that a task in Noggin's list changed, so connectors
    such as Todoist get it on their next run. Does nothing while no connector syncs tasks."""
    twoway.changed("tasks", str(task_id), op)


def _remember(t: dict) -> None:
    facts = [f"Due: {t['due_string']}" if t.get("due_string") else "",
             f"Deadline: {t['deadline']}" if t.get("deadline") else "",
             f"Project: {t['project']}" if t.get("project") else "",
             f"Priority: p{t['priority']}" if t.get("priority", 4) < 4 else "",
             f"Labels: {', '.join(t['labels'])}" if t.get("labels") else ""]
    text = "\n".join(p for p in (t["content"], t.get("description") or "", " · ".join(f for f in facts if f)) if p)
    db.upsert_document(SOURCE, t["id"], t["content"], text, t["url"], local_today().isoformat())


class LocalStore:
    name = "local"

    def _row(self, task_id: str) -> dict:
        try:
            rows = _db().query(f"SELECT {COLS} FROM tasks_items t WHERE id = ?", (int(task_id),))
        except ValueError:
            rows = []
        if not rows:
            raise ConnectorError(f"No task with id {task_id}", status=404)
        return rows[0]

    def _open(self) -> list[dict]:
        today = local_today()
        return [_row_to_task(r, today) for r in _db().query(f"SELECT {COLS} FROM tasks_items t WHERE completed_at IS NULL")]

    async def tasks(self, flt: str | None = None, most: int = 100) -> list[dict]:
        today = local_today()
        if flt:
            matches(flt, _BLANK, today)  # a bad filter says so even when the list is empty
        out = [t for t in self._open() if not flt or matches(flt, t, today)]
        return sorted(out, key=_sort_key)[:most]

    async def today(self) -> list[dict]:
        return await self.tasks("today | overdue", 500)

    async def inbox(self, most: int = 100) -> list[dict]:
        return await self.tasks("#Inbox", most)

    async def in_project(self, name: str, most: int = 500) -> list[dict]:
        return sorted((t for t in self._open() if t["project"].lower() == name.lower()), key=_sort_key)[:most]

    async def upcoming(self, days: int = 14) -> list[dict]:
        return await self.tasks(f"overdue | {days} days", 1000)

    async def projects(self) -> list[str]:
        return self.project_names()

    def project_names(self) -> list[str]:
        rows = _db().query("SELECT DISTINCT project FROM tasks_items WHERE project IS NOT NULL AND project != ''")
        names = {r["project"] for r in rows} | {"Inbox"}
        have = {n.lower() for n in names}
        names |= {n for n in (settings().project, *list_names()) if n and n.lower() not in have}
        return sorted(names, key=lambda n: (n != "Inbox", n.lower()))

    def _project(self, name: str | None) -> str:
        """Matches an existing project's spelling; a new name starts a new project."""
        name = (name or "").strip().lstrip("#")
        if not name:
            return ""
        rows = _db().query("SELECT DISTINCT project FROM tasks_items WHERE lower(project) = lower(?)", (name,))
        if rows:
            return rows[0]["project"]
        return "Inbox" if name.lower() == "inbox" else find_list(name) or name

    async def add(self, content: str, due: str | None = None, description: str | None = None,
                  priority: int | None = None, project: str | None = None, labels=None,
                  deadline: str | None = None, to_inbox: bool = False, ref: str | None = None,
                  due_parsed: dates.Due | None = None, parent_id: str | None = None) -> dict:
        if not (content or "").strip():
            raise ConnectorError("A task needs a name", status=400)
        today = local_today()
        d = due_parsed or (_parse(due, today) if due else dates.Due(None))
        parent = self._row(parent_id) if parent_id else None
        if parent:  # a subtask lives in its parent's project
            project = parent["project"]
        project = "Inbox" if to_inbox and not parent else self._project(project or settings().project) or "Inbox"
        cur = _db().execute(
            "INSERT INTO tasks_items(content, description, project, labels, priority, due_date, due_time, every, "
            "after_done, deadline, ref, created_at, parent_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (content.strip(), description or None, project, json.dumps(_clean_labels(labels)),
             max(1, min(4, int(priority or 4))), d.date.isoformat() if d.date else None, d.time, d.every,
             int(d.after_done), _deadline(deadline, today) or None, ref, db.now_iso(),
             parent["id"] if parent else None))
        t = _row_to_task(self._row(str(cur.lastrowid)), today)
        _remember(t)
        if not ref:  # a task copied from Todoist came from there: nothing to send back
            _changed(t["id"])
        return t

    async def get(self, task_id: str) -> dict:
        return _row_to_task(self._row(task_id))

    async def update(self, task_id: str, content: str | None = None, due: str | None = None,
                     description: str | None = None, priority: int | None = None, labels=None,
                     project: str | None = None, deadline: str | None = None,
                     parent_id: str | None = None) -> dict:
        self._row(task_id)
        today = local_today()
        sets: dict = {}
        if parent_id is not None:  # "" or "none" makes it a task of its own again
            if parent_id.strip().lower() in ("", "none"):
                sets["parent_id"] = None
            else:
                parent = self._row(parent_id)
                if str(parent["id"]) == str(task_id) or str(task_id) in self._ancestors(parent_id):
                    raise ConnectorError("A task can't be a subtask of itself or of its own subtask", status=400)
                sets["parent_id"], sets["project"] = parent["id"], parent["project"]
        if content:
            sets["content"] = content.strip()
        if description is not None:
            sets["description"] = description or None
        if due:
            d = _parse(due, today)
            sets |= {"due_date": d.date.isoformat() if d.date else None, "due_time": d.time, "every": d.every,
                     "after_done": int(d.after_done)}
        if priority:
            sets["priority"] = max(1, min(4, int(priority)))
        if labels is not None:
            sets["labels"] = json.dumps(_clean_labels(labels))
        if project:
            sets["project"] = self._project(project) or "Inbox"
        if deadline is not None:
            sets["deadline"] = _deadline(deadline, today) or None
        if not sets:
            raise ConnectorError("Nothing to change: pass content, due, deadline, description, priority, labels, "
                                 "project or parent_id", status=400)
        sets["updated_at"] = db.now_iso()
        _db().execute(f"UPDATE tasks_items SET {', '.join(f'{k} = ?' for k in sets)} WHERE id = ?",
                      (*sets.values(), int(task_id)))
        t = await self.get(task_id)
        _remember(t)
        _changed(task_id)
        return t

    async def restore_due(self, task_id: str, row: dict) -> None:
        """Sets the due date, time and repeat exactly as in a saved row (for undo)."""
        _db().execute("UPDATE tasks_items SET due_date = ?, due_time = ?, every = ?, after_done = ?, updated_at = ? "
                      "WHERE id = ?", (row.get("due_date"), row.get("due_time"), row.get("every"),
                                       row.get("after_done") or 0, db.now_iso(), int(task_id)))
        _remember(await self.get(task_id))
        _changed(task_id)

    async def put_back(self, task_id: str, row: dict) -> None:
        """Undoes completing a task: open again, on its old date, without the done-log entry."""
        _db().execute("UPDATE tasks_items SET completed_at = NULL WHERE id = ?", (int(task_id),))
        _db().execute("DELETE FROM tasks_done WHERE id = (SELECT max(id) FROM tasks_done WHERE task_id = ?)",
                      (int(task_id),))
        _changed(task_id, "reopen")
        await self.restore_due(task_id, row)

    async def close(self, task_id: str) -> dict:
        """Completes a task. A repeating one moves to its next date instead. Completing a task that
        doesn't repeat completes its open subtasks too. Returns the task after."""
        r = self._row(task_id)
        if not r["every"]:
            for k in _db().query("SELECT id FROM tasks_items WHERE parent_id = ? AND completed_at IS NULL", (r["id"],)):
                await self.close(str(k["id"]))
        today = local_today()
        before = {k: r[k] for k in ("due_date", "due_time", "every", "after_done")}
        _db().execute("INSERT INTO tasks_done(task_id, content, due_date, done_at, before_row) VALUES (?,?,?,?,?)",
                      (r["id"], r["content"], r["due_date"], db.now_iso(), json.dumps(before)))
        if r["every"] and r["due_date"]:
            base = today if r["after_done"] else date.fromisoformat(r["due_date"])
            nxt = dates.next_date(r["every"], base)
            while nxt <= today and not r["after_done"]:
                nxt = dates.next_date(r["every"], nxt)  # an overdue one skips to its next date after today
            _db().execute("UPDATE tasks_items SET due_date = ?, updated_at = ? WHERE id = ?",
                          (nxt.isoformat(), db.now_iso(), r["id"]))
            t = await self.get(task_id)
            _remember(t)
            _changed(task_id, "complete")
            return t
        _db().execute("UPDATE tasks_items SET completed_at = ? WHERE id = ?", (db.now_iso(), r["id"]))
        db.delete_document(SOURCE, str(r["id"]))
        _changed(task_id, "complete")
        return await self.get(task_id)

    async def reopen(self, task_id: str) -> dict:
        self._row(task_id)
        _db().execute("UPDATE tasks_items SET completed_at = NULL, updated_at = ? WHERE id = ?",
                      (db.now_iso(), int(task_id)))
        t = await self.get(task_id)
        _remember(t)
        _changed(task_id, "reopen")
        return t

    async def delete(self, task_id: str) -> None:
        self._row(task_id)
        for k in _db().query("SELECT id FROM tasks_items WHERE parent_id = ?", (int(task_id),)):
            await self.delete(str(k["id"]))  # subtasks go with their task
        _db().execute("DELETE FROM tasks_items WHERE id = ?", (int(task_id),))
        _db().execute("DELETE FROM tasks_comments WHERE task_id = ?", (int(task_id),))
        db.delete_document(SOURCE, str(task_id))
        _changed(task_id, "delete")

    def _ancestors(self, task_id: str) -> list[str]:
        out, cur = [], self._row(task_id)
        while cur.get("parent_id") and len(out) < 50:
            out.append(str(cur["parent_id"]))
            cur = self._row(str(cur["parent_id"]))
        return out

    async def subtasks(self, task_id: str) -> list[dict]:
        self._row(task_id)
        today = local_today()
        rows = _db().query(f"SELECT {COLS} FROM tasks_items t WHERE parent_id = ? AND completed_at IS NULL "
                           "ORDER BY id", (int(task_id),))
        return [_row_to_task(r, today) for r in rows]

    async def dated(self, start: date, days: int) -> list[dict]:
        """Open tasks due from start for `days` days, for the calendar."""
        end = (start + timedelta(days=days)).isoformat()
        rows = _db().query(f"SELECT {COLS} FROM tasks_items t WHERE completed_at IS NULL AND due_date >= ? "
                           "AND due_date < ?", (start.isoformat(), end))
        today = local_today()
        return sorted((_row_to_task(r, today) for r in rows), key=_sort_key)

    async def done(self, days: int = 7) -> list[dict]:
        """Tasks ticked off in the last few days, newest first. can_undo: the task is still here."""
        since = (local_today() - timedelta(days=days)).isoformat()
        rows = _db().query("SELECT d.id AS done_id, d.task_id, d.content, d.due_date, d.done_at, "
                           "t.every, t.id IS NOT NULL AS exists_now FROM tasks_done d "
                           "LEFT JOIN tasks_items t ON t.id = d.task_id WHERE d.done_at >= ? "
                           "ORDER BY d.done_at DESC, d.id DESC", (since,))
        latest: set[int] = set()
        out = []
        for r in rows:
            first = r["task_id"] not in latest  # only the latest tick of a task can be undone
            latest.add(r["task_id"])
            out.append({"id": str(r["task_id"]), "content": r["content"], "done_at": r["done_at"],
                        "due": r["due_date"], "recurring": bool(r["every"]),
                        "can_undo": bool(r["exists_now"]) and first, "url": LOCAL_URL + str(r["task_id"])})
        return out

    async def uncomplete(self, task_id: str) -> dict:
        """Undoes the latest tick: open again and, for a repeating task, back on the date it had."""
        self._row(task_id)
        rows = _db().query("SELECT id, before_row FROM tasks_done WHERE task_id = ? ORDER BY id DESC LIMIT 1",
                           (int(task_id),))
        if rows and rows[0]["before_row"]:
            await self.put_back(task_id, json.loads(rows[0]["before_row"]))
        else:
            _db().execute("UPDATE tasks_items SET completed_at = NULL WHERE id = ?", (int(task_id),))
            if rows:
                _db().execute("DELETE FROM tasks_done WHERE id = ?", (rows[0]["id"],))
            _remember(await self.get(task_id))
            _changed(task_id, "reopen")
        return await self.get(task_id)

    async def comments(self, task_id: str) -> list[dict]:
        self._row(task_id)
        return [{"id": str(r["id"]), "text": r["text"], "at": r["created_at"]} for r in _db().query(
            "SELECT id, text, created_at FROM tasks_comments WHERE task_id = ? ORDER BY id", (int(task_id),))]

    async def add_comment(self, task_id: str, text: str) -> dict:
        self._row(task_id)
        if not (text or "").strip():
            raise ConnectorError("A comment needs some text", status=400)
        cur = _db().execute("INSERT INTO tasks_comments(task_id, text, created_at) VALUES (?,?,?)",
                            (int(task_id), text.strip(), db.now_iso()))
        _db().execute("UPDATE tasks_items SET updated_at = ? WHERE id = ?", (db.now_iso(), int(task_id)))
        _changed(task_id)
        return {"id": str(cur.lastrowid), "text": text.strip(), "at": db.now_iso()}

    async def delete_comment(self, comment_id: str) -> None:
        rows = _db().query("SELECT task_id FROM tasks_comments WHERE id = ?", (int(comment_id),))
        _db().execute("DELETE FROM tasks_comments WHERE id = ?", (int(comment_id),))
        if rows:
            _db().execute("UPDATE tasks_items SET updated_at = ? WHERE id = ?", (db.now_iso(), rows[0]["task_id"]))
            _changed(rows[0]["task_id"])

    def raw(self, task_id: str) -> dict:
        return dict(self._row(task_id))

    def refs(self) -> set[str]:
        return {r["ref"] for r in _db().query("SELECT ref FROM tasks_items WHERE ref IS NOT NULL")}

    def count(self) -> int:
        return _db().query("SELECT count(*) AS n FROM tasks_items WHERE completed_at IS NULL")[0]["n"]

    def due_reminders(self, until: str, since: str) -> list[dict]:
        """Open tasks with a time, due between since and until ('YYYY-MM-DDTHH:MM', local)."""
        rows = _db().query("SELECT * FROM tasks_items WHERE completed_at IS NULL AND due_time IS NOT NULL "
                           "AND due_date || 'T' || due_time BETWEEN ? AND ?", (since, until))
        return [_row_to_task(r) for r in rows]


# ---------------------------------------------------------------- Todoist

def _todoist():
    if not plugin_ready("todoist"):
        raise ConnectorError("Tasks are set to Todoist (TASKS_STORE), but the Todoist plugin isn't set up: "
                             "set TODOIST_TOKEN, or set TASKS_STORE=local", status=503)
    from ..todoist import client
    return client


def _tag(t: dict) -> dict:
    return {**t, "store": "todoist"}


class TodoistStore:
    name = "todoist"

    async def tasks(self, flt: str | None = None, most: int = 100) -> list[dict]:
        return self._counted(await _todoist().tasks(flt, most=most))

    async def in_project(self, name: str, most: int = 500) -> list[dict]:
        """Open tasks in one project; empty while Todoist has no project of that name."""
        return self._counted(await _todoist().in_project(name, most))

    @staticmethod
    async def _list_project(name: str | None) -> str | None:
        """A list from TASKS_LISTS gets its Todoist project the first time something goes in it.
        Any other project must exist already."""
        found = find_list(name)
        if found:
            await _todoist().ensure_project(found)
        return found or name

    @staticmethod
    def _counted(raw: list[dict]) -> list[dict]:
        got = [_tag(t) for t in raw]
        kids: dict = {}
        for t in got:
            if t.get("parent_id"):
                kids[t["parent_id"]] = kids.get(t["parent_id"], 0) + 1
        return [{**t, "subtasks": kids.get(t["id"], 0)} for t in got]

    async def today(self) -> list[dict]:
        return [_tag(t) for t in await _todoist().today()]

    async def inbox(self, most: int = 100) -> list[dict]:
        return [_tag(t) for t in await _todoist().inbox(most)]

    async def upcoming(self, days: int = 14) -> list[dict]:
        return await self.tasks(f"overdue | {days} days", 1000)

    async def projects(self) -> list[str]:
        return sorted((await _todoist().projects(refresh=True)).values())

    async def add(self, content, due=None, description=None, priority=None, project=None, labels=None,
                  deadline=None, to_inbox=False, parent_id=None, **_) -> dict:
        dl = _deadline(deadline, local_today()) if deadline else None
        if project and not to_inbox and not parent_id:
            project = await self._list_project(project)
        return _tag(await _todoist().add(content, due, description, priority, project, _clean_labels(labels) or None,
                                         to_inbox=to_inbox, deadline=dl or None, parent_id=parent_id))

    async def get(self, task_id: str) -> dict:
        return _tag(await _todoist().get(task_id))

    async def update(self, task_id, content=None, due=None, description=None, priority=None, labels=None,
                     project=None, deadline=None, parent_id=None) -> dict:
        dl = _deadline(deadline, local_today()) if deadline is not None else None
        if project:
            project = await self._list_project(project)
        return _tag(await _todoist().update(task_id, content, due, description, priority,
                                            _clean_labels(labels) if labels is not None else None, project,
                                            deadline=dl, parent_id=parent_id))

    async def subtasks(self, task_id: str) -> list[dict]:
        return [_tag(t) for t in await _todoist().subtasks(task_id)]

    async def dated(self, start: date, days: int) -> list[dict]:
        end = (start + timedelta(days=days)).isoformat()
        got = await _todoist().tasks("!no date", most=2000)
        return [_tag(t) for t in got if t["due"] and start.isoformat() <= t["due"][:10] < end]

    async def close(self, task_id: str) -> dict:
        await _todoist().close(task_id)
        return {"id": task_id}

    async def reopen(self, task_id: str) -> dict:
        await _todoist().reopen(task_id)
        return {"id": task_id}

    async def delete(self, task_id: str) -> None:
        await _todoist().delete(task_id)

    async def done(self, days: int = 7) -> list[dict]:
        from datetime import datetime, timezone
        until = datetime.now(timezone.utc)
        since = until - timedelta(days=min(days, 90))
        fmt = "%Y-%m-%dT%H:%M:%SZ"
        got = await _todoist().completed(since.strftime(fmt), until.strftime(fmt))
        return [{**t, "can_undo": not t["recurring"]} for t in got]

    async def uncomplete(self, task_id: str) -> dict:
        await _todoist().reopen(task_id)
        return _tag(await _todoist().get(task_id))

    async def comments(self, task_id: str) -> list[dict]:
        return await _todoist().comments(task_id)

    async def add_comment(self, task_id: str, text: str) -> dict:
        if not (text or "").strip():
            raise ConnectorError("A comment needs some text", status=400)
        return await _todoist().add_comment(task_id, text.strip())

    async def delete_comment(self, comment_id: str) -> None:
        await _todoist().delete_comment(comment_id)


# ---------------------------------------------------------------- saved filters (kept in Noggin for either store)

def filters() -> list[dict]:
    return [{"id": str(r["id"]), "name": r["name"], "query": r["query"]}
            for r in _db().query("SELECT id, name, query FROM tasks_filters ORDER BY lower(name)")]


def save_filter(name: str, query: str) -> dict:
    """Saves a search under a name; saving a name again replaces its query."""
    name, query = (name or "").strip(), (query or "").strip()
    if not name or not query:
        raise ConnectorError("A saved filter needs a name and a filter", status=400)
    if which() == "local":
        matches(query, _BLANK, local_today())  # says so now if it can't be read
    _db().execute("INSERT INTO tasks_filters(name, query, created_at) VALUES (?,?,?) "
                  "ON CONFLICT(name) DO UPDATE SET query = excluded.query", (name, query, db.now_iso()))
    return find_filter(name)


def delete_filter(filter_id: str) -> None:
    _db().execute("DELETE FROM tasks_filters WHERE id = ?", (int(filter_id),))


def find_filter(name: str) -> dict | None:
    return next((f for f in filters() if f["name"].lower() == name.strip().lower()), None)
