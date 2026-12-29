"""Read, search and add to folders of Markdown notes (Obsidian vaults or any
other folder). Each folder mounted under NOTES_ROOT is one source, and a note's
path is "<source>/<path inside it>", e.g. "Podcast/Episodes/Ep 12.md".

The brain only creates new files and appends to the end of existing ones, so
frontmatter, [[wikilinks]] and everything else the owner wrote stay byte-for-byte
as they were. The dashboard can also save a whole note the owner edited there
(save): it sends back the version it opened, and the save is refused when the
file changed since (in Obsidian, say), so nothing is overwritten unseen.

Search uses a SQLite FTS index that is refreshed from file modification times. A query
looks for edits made in Obsidian first, but only for a moment (refresh): when the folders
are big or slow it answers from the index and the edit shows up on the next query.
"""

import contextvars
import hashlib
import json
import logging
import os
import re
import threading
import time
import urllib.parse
from concurrent.futures import Future, ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from datetime import datetime, timezone
from pathlib import Path

import yaml

from ...core import db, spaces
from ...core.config import get_settings, local_stamp, owner
from ...core.errors import ConnectorError
from . import library
from .settings import settings

log = logging.getLogger("kms.notes")
SKIP_DIRS = {".obsidian", ".trash", ".git", "node_modules"}
WIKILINK = re.compile(r"!?\[\[([^\]|#^]+)(?:[#^][^\]|]*)?(?:\|[^\]]*)?\]\]")
TAG = re.compile(r"(?<![\w/#&])#([A-Za-z][\w/-]*)")
CODE = re.compile(r"```.*?```|`[^`\n]*`", re.S)
BAD_NAME = re.compile(r'[\\/:*?"<>|#^\[\]]')

SCHEMA = """
CREATE TABLE IF NOT EXISTS notes_index (
  path TEXT PRIMARY KEY, source TEXT, title TEXT, folder TEXT, mtime REAL, size INTEGER,
  tags TEXT, links TEXT, frontmatter TEXT
);
CREATE VIRTUAL TABLE IF NOT EXISTS notes_fts USING fts5(path UNINDEXED, title, tags, body);
"""
_sync_lock = threading.Lock()
_last_sync: dict[str, float] = {}  # per space (core/spaces.py)
SYNC_EVERY = 5.0  # seconds; queries within this window reuse the index
QUICK_WAIT = 0.4  # seconds a lookup waits for a scan of the folders before answering from the index
STORE_BATCH = 100  # notes saved to the index at a time, so a first scan never holds the database for long
_scanner = ThreadPoolExecutor(1, thread_name_prefix="notes-scan")
_scans: dict[str, Future] = {}  # per space: the scan under way, or the last one
_scans_lock = threading.Lock()
SOURCE = "notes"  # source name in the shared documents table (search by meaning, recall)
# What a notes folder is, shown on every note so you can tell them apart: an Obsidian vault (or a
# folder in one), or Noggin's own notes, plain Markdown that only Noggin writes. Notes kept in
# other apps (Capacities) are shown beside them by elsewhere.py.
KINDS = {"noggin": "Noggin", "obsidian": "Obsidian"}


def root() -> Path:
    return Path(settings().root)


def source_dirs() -> dict[str, Path]:
    """Every notes source and its folder: those mounted under NOTES_ROOT, then the
    ones picked in the dashboard from the library folder (a mounted name wins)."""
    out: dict[str, Path] = {}
    r = root()
    if r.is_dir():
        out = {d.name: d for d in sorted(r.iterdir()) if d.is_dir() and not d.name.startswith(".")}
    for name, entry in library.picked().items():
        d = library.folder(entry["path"])
        if name not in out and d is not None and d.is_dir():
            out[name] = d
    return dict(sorted(out.items()))


def sources() -> list[str]:
    return list(source_dirs())


def source_kinds(dirs: dict[str, Path] | None = None) -> dict[str, str]:
    """{source name: "obsidian" | "noggin"}. A folder is Obsidian when it is, or sits in, an
    Obsidian vault (a .obsidian folder), or NOTES_OBSIDIAN_VAULTS names it; otherwise it holds
    Noggin's own notes. A folder picked in the dashboard can be switched in Notes > Folders."""
    dirs = source_dirs() if dirs is None else dirs
    picked, named = library.picked(), settings().vault_names
    out = {}
    for name, d in dirs.items():
        entry = picked.get(name) if name in picked and library.folder(picked[name]["path"]) == d else None
        if entry and entry.get("kind") in KINDS:
            out[name] = entry["kind"]
        elif name in named or (entry and entry.get("vault")) or (d / ".obsidian").is_dir() \
                or (entry and library.detect_vault(d)):
            out[name] = "obsidian"
        else:
            out[name] = "noggin"
    return out


def kind_of(rel: str, kinds: dict[str, str] | None = None) -> str:
    return (kinds or source_kinds()).get(rel.partition("/")[0], "noggin")


def available() -> bool:
    return any(any(_walk(d)) for d in source_dirs().values())


def _walk(r: Path):
    for dirpath, dirnames, filenames in os.walk(r):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
        for f in filenames:
            if f.endswith(".md") and not f.startswith("."):
                yield Path(dirpath) / f


def _require() -> dict[str, Path]:
    dirs = source_dirs()
    if not dirs:
        raise ConnectorError("No notes folders yet: add one in the Notes tab > Folders, or mount one "
                             "in docker-compose.override.yml (see docs/setup.md)", status=503)
    return dirs


def safe_path(rel: str) -> Path:
    """Resolve a "<source>/<path>" note path, refusing anything outside its folder or hidden."""
    dirs = _require()
    rel = rel.strip().lstrip("/")
    if not rel.endswith(".md"):
        rel += ".md"
    source, _, inner = rel.partition("/")
    if source not in dirs:
        raise ConnectorError(f"Unknown notes folder in {rel}; folders: {', '.join(dirs)}", status=400)
    base = dirs[source].resolve()
    p = (base / inner).resolve()
    if base not in p.parents or any(part.startswith(".") for part in p.relative_to(base).parts):
        raise ConnectorError(f"Not a note in a notes folder: {rel}", status=400)
    return p


def rel_path(p: Path) -> str:
    """The "<source>/<path>" name of a file inside one of the sources."""
    p = p.resolve()
    for name, d in source_dirs().items():
        base = d.resolve()
        if base in p.parents:
            return f"{name}/{p.relative_to(base).as_posix()}"
    raise ConnectorError(f"Not in a notes folder: {p.name}", status=400)


def split_frontmatter(text: str) -> tuple[dict, str]:
    if text.startswith("---\n") or text.startswith("---\r\n"):
        end = re.search(r"^---\s*$", text[4:], re.M)
        if end:
            raw = text[4:4 + end.start()]
            try:
                fm = yaml.safe_load(raw) or {}
            except yaml.YAMLError:
                fm = {}
            return (fm if isinstance(fm, dict) else {}), text[4 + end.end():].lstrip("\r\n")
    return {}, text


def _tags(fm: dict, body: str) -> list[str]:
    raw = fm.get("tags") or fm.get("tag") or []
    if isinstance(raw, str):
        raw = re.split(r"[,\s]+", raw)
    tags = [str(t).lstrip("#") for t in raw if t]
    tags += TAG.findall(CODE.sub("", body))
    return sorted(set(tags), key=str.lower)


def parse(path: Path, rel: str | None = None) -> dict:
    text = path.read_text(encoding="utf-8", errors="replace")
    fm, body = split_frontmatter(text)
    rel = rel or rel_path(path)
    source, _, inner = rel.partition("/")
    parent = str(Path(inner).parent)
    return {
        "path": rel, "source": source, "title": fm.get("title") or path.stem, "folder": "" if parent == "." else parent,
        "frontmatter": fm, "body": body, "tags": _tags(fm, body),
        "links": sorted({m.strip() for m in WIKILINK.findall(CODE.sub("", body))}),
    }


def _conn():
    c = db.conn()
    c.executescript(SCHEMA)
    return c


def sync(force: bool = False) -> dict:
    """Bring the index in line with the files on disk, waiting until it's done. Cheap when nothing
    changed, but it looks at every file, so lookups use refresh() instead."""
    if not force and _fresh():
        return {"skipped": True}
    with _sync_lock:
        return _scan()


def _fresh() -> bool:
    at = _last_sync.get(spaces.current())
    return at is not None and time.monotonic() - at < SYNC_EVERY


def refresh(wait: float | None = QUICK_WAIT) -> bool:
    """Look for changes made outside Noggin (in Obsidian, say) without holding up the caller: the
    scan runs in its own thread and, past `wait` seconds, carries on while the caller answers from
    the index as it is. True when the index is up to date. wait=None waits for the scan, and so
    does the first look after a start, when the index can be days old."""
    if _fresh():
        return True
    space = spaces.current()
    if space not in _last_sync:
        wait = None
    with _scans_lock:
        scan = _scans.get(space)
        if scan is None or scan.done():
            scan = _scans[space] = _scanner.submit(contextvars.copy_context().run, sync, True)
            scan.add_done_callback(_scan_done)
    try:
        scan.result(timeout=wait)
        return True
    except FutureTimeout:
        if scan.done():  # the scan itself timed out reading a folder
            raise
        return False


def _scan_done(scan: Future) -> None:
    if not scan.cancelled() and scan.exception():
        log.warning("looking through the notes folders failed: %s", scan.exception())


def _scan() -> dict:
    """One pass over every notes folder. Files are read without the database lock, so other work
    carries on however slow the folder is; what Noggin itself changed meanwhile is left alone."""
    dirs = source_dirs()
    kinds = source_kinds(dirs)
    index_text = settings().index_text
    # Notes already in the shared documents table (search by meaning). A note missing there is
    # read again even when unchanged, so turning this on fills it in for existing notes.
    in_docs = db.document_stamps(SOURCE) if index_text else {}
    with db._lock:
        known = {row[0]: row[1] for row in _conn().execute("SELECT path, mtime FROM notes_index")}
    seen, changed = set(), 0
    batch: list[tuple[str, dict, float, int]] = []

    def store() -> int:
        done = _store(batch, kinds, index_text, known)
        batch.clear()
        return done

    for p, rel in ((f, f"{src}/{f.relative_to(base).as_posix()}") for src, base in dirs.items() for f in _walk(base)):
        seen.add(rel)
        try:
            st = p.stat()
            if known.get(rel) == st.st_mtime and (not index_text or rel in in_docs):
                continue
            batch.append((rel, parse(p, rel), st.st_mtime, st.st_size))
        except OSError as e:  # e.g. an iCloud file not downloaded to this Mac
            log.warning("skipping %s: %s", rel, e)
            continue
        if len(batch) >= STORE_BATCH:
            changed += store()
    changed += store()
    gone = set(known) - seen
    _drop(gone, known)
    if index_text:
        for rel in set(in_docs) - seen:
            db.delete_document(SOURCE, rel)
    _last_sync[spaces.current()] = time.monotonic()
    return {"notes": len(seen), "updated": changed, "removed": len(gone)}


def _store(notes: list[tuple[str, dict, float, int]], kinds: dict[str, str], index_text: bool,
           known: dict[str, float] | None = None) -> int:
    """Puts parsed notes in the index: (path, note, mtime, size). With `known` (a scan's picture of
    the index when it began), a note whose entry changed since is skipped: Noggin wrote to it
    meanwhile and its entry is newer. Returns how many entries changed."""
    if not notes:
        return 0
    changed, docs = 0, []
    with db._lock:
        c = _conn()
        for rel, n, mtime, size in notes:
            row = c.execute("SELECT mtime FROM notes_index WHERE path = ?", (rel,)).fetchone()
            if known is not None and (row[0] if row else None) != known.get(rel):
                continue
            docs.append((rel, n, mtime))
            if known is not None and row and row[0] == mtime:
                continue  # only missing from the documents table
            if row:  # path isn't indexed in the FTS table, so this looks through all of it: skip it for new notes
                c.execute("DELETE FROM notes_fts WHERE path = ?", (rel,))
            c.execute("INSERT INTO notes_fts (path, title, tags, body) VALUES (?, ?, ?, ?)",
                      (rel, str(n["title"]), " ".join(n["tags"]), n["body"]))
            c.execute("INSERT OR REPLACE INTO notes_index VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                      (rel, n["source"], str(n["title"]), n["folder"], mtime, size, json.dumps(n["tags"]),
                       json.dumps(n["links"]), json.dumps(n["frontmatter"], default=str)))
            changed += 1
        c.commit()
    if index_text:  # outside the lock: the documents helpers take it themselves
        for rel, n, mtime in docs:
            stamp = datetime.fromtimestamp(mtime, timezone.utc).isoformat(timespec="seconds")
            db.upsert_document(SOURCE, rel, str(n["title"]), n["body"], open_url(rel, kinds), stamp)
    return changed


def _drop(rels, known: dict[str, float] | None = None) -> None:
    """Takes notes out of the index (and, from a scan, only those unchanged since it began)."""
    dropped = []
    with db._lock:
        c = _conn()
        for rel in rels:
            row = c.execute("SELECT mtime FROM notes_index WHERE path = ?", (rel,)).fetchone()
            if known is not None and (row[0] if row else None) != known.get(rel):
                continue
            c.execute("DELETE FROM notes_index WHERE path = ?", (rel,))
            c.execute("DELETE FROM notes_fts WHERE path = ?", (rel,))
            dropped.append(rel)
        c.commit()
    if settings().index_text:
        for rel in dropped:
            db.delete_document(SOURCE, rel)


def _wrote(*rels: str, removed: tuple[str, ...] = ()) -> None:
    """Updates the index for notes Noggin just wrote or removed, without looking at any other file."""
    notes = []
    for rel in rels:
        try:
            p = safe_path(rel)
            st = p.stat()
            notes.append((rel, parse(p, rel), st.st_mtime, st.st_size))
        except (OSError, ConnectorError) as e:  # the next scan picks it up
            log.warning("couldn't index %s: %s", rel, e)
    _store(notes, source_kinds(), settings().index_text)
    if removed:
        _drop(removed)


def open_url(rel: str, kinds: dict[str, str] | None = None) -> str:
    """Where a note opens: Noggin's own notes in the dashboard's Notes tab, Obsidian notes in
    Obsidian (obsidian://). By default an Obsidian source is taken to be a whole vault of the
    same name. NOTES_OBSIDIAN_VAULTS maps a source to "Vault" or "Vault/folder in it" when the
    mounted folder is a vault with another name, or only part of one."""
    if kind_of(rel, kinds) == "noggin":
        base = get_settings().dashboard_url.rstrip("/")
        return f"{base}/?" + urllib.parse.urlencode({"tab": "notes", "note": rel}, quote_via=urllib.parse.quote)
    source, _, inner = rel.partition("/")
    vault, _, prefix = vault_name(source).partition("/")
    file = "/".join(x for x in (prefix.strip("/"), inner.removesuffix(".md")) if x)
    q = urllib.parse.urlencode({"vault": vault, "file": file}, quote_via=urllib.parse.quote)
    return f"obsidian://open?{q}"


def vault_name(source: str) -> str:
    """"Vault" or "Vault/folder in it" for a source: NOTES_OBSIDIAN_VAULTS, else what was
    found when the folder was picked in the dashboard, else the source's own name."""
    return settings().vault_names.get(source) or library.picked().get(source, {}).get("vault") or source


def read_only_sources() -> set[str]:
    return settings().read_only_sources | {n for n, e in library.picked().items() if e.get("read_only")}


def _row(r: dict, snippet: str | None = None, kinds: dict[str, str] | None = None) -> dict:
    kinds = kinds if kinds is not None else source_kinds()
    out = {"path": r["path"], "source": r["source"], "kind": kind_of(r["path"], kinds), "title": r["title"],
           "folder": r["folder"], "tags": json.loads(r["tags"] or "[]"),
           "modified": local_stamp(r["mtime"]), "url": open_url(r["path"], kinds)}
    if snippet is not None:
        out["snippet"] = " ".join(snippet.split())
    return out


def search(q: str = "", source: str | None = None, folder: str | None = None, tag: str | None = None,
           limit: int = 30, kind: str | None = None) -> list[dict]:
    """Notes matching q (newest first when q is empty). kind keeps only "obsidian" or "noggin" folders."""
    current = refresh()
    found = _search(q, source, folder, tag, limit, kind)
    if not found and not current:  # it may be in a note the scan hasn't reached yet
        refresh(wait=None)
        found = _search(q, source, folder, tag, limit, kind)
    return found


def _search(q: str, source: str | None, folder: str | None, tag: str | None, limit: int, kind: str | None) -> list[dict]:
    kinds = source_kinds()
    where, params = [], []
    if kind:
        names = [n for n, k in kinds.items() if k == kind]
        if not names:
            return []
        where.append(f"n.source IN ({','.join('?' * len(names))})")
        params += names
    if source:
        where.append("n.source = ?")
        params.append(source)
    if folder:
        where.append("(n.folder = ? OR n.folder LIKE ?)")
        params += [folder, folder.rstrip("/") + "/%"]
    if tag:
        where.append("n.tags LIKE ?")
        params.append(f'%"{tag.lstrip("#")}"%')
    if q.strip():
        sql = ("SELECT n.*, snippet(notes_fts, 3, '**', '**', '…', 16) AS snip FROM notes_fts f "
               "JOIN notes_index n ON n.path = f.path WHERE notes_fts MATCH ?"
               + "".join(f" AND {w}" for w in where) + " ORDER BY bm25(notes_fts, 0, 8, 4, 1) LIMIT ?")
        rows = db.query(sql, (db._fts_query(q), *params, limit))
        return [_row(r, r["snip"], kinds) for r in rows]
    sql = "SELECT n.* FROM notes_index n" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY mtime DESC LIMIT ?"
    return [_row(r, kinds=kinds) for r in db.query(sql, (*params, limit))]


def resolve(name: str, source: str | None = None) -> str | None:
    """Find a note by path, or by name the way Obsidian resolves [[wikilinks]]
    (preferring the given source, since links only point inside their own vault). A name the index
    doesn't have, or whose file has gone, is looked for on disk before giving up."""
    with db._lock:
        _conn()  # the tables, before the first scan has made them
    found = _lookup(name, source)
    if not found or not _on_disk(found):
        refresh(wait=None)
        found = _lookup(name, source)
    return found


def _on_disk(rel: str) -> bool:
    try:
        return safe_path(rel).is_file()
    except ConnectorError:
        return False


def _lookup(name: str, source: str | None = None) -> str | None:
    """resolve(), from the index as it is."""
    name = name.strip().removesuffix(".md")
    rows = db.query("SELECT path, source FROM notes_index WHERE path = ? OR path LIKE ? OR lower(title) = lower(?) "
                    "ORDER BY (source = ?) DESC, length(path)", (name + ".md", "%/" + name + ".md", name, source or ""))
    return rows[0]["path"] if rows else None


def read(path_or_name: str) -> dict:
    refresh()  # for the backlinks
    rel = resolve(path_or_name) or path_or_name
    p = safe_path(rel)
    if not p.is_file():
        raise ConnectorError(f"No note called {path_or_name}", status=404)
    n = parse(p)
    stem = Path(n["path"]).stem
    inner = n["path"].partition("/")[2].removesuffix(".md")
    back = db.query("SELECT path, title FROM notes_index WHERE path != ? AND source = ? AND (links LIKE ? OR links LIKE ?)",
                    (n["path"], n["source"], f'%"{stem}"%', f'%"{inner}"%'))
    n["backlinks"] = [{"path": b["path"], "title": b["title"]} for b in back]
    n["outlinks"] = [{"name": l, "path": _lookup(l, n["source"])} for l in n.pop("links")]
    n["kind"] = kind_of(n["path"])
    n["url"] = open_url(n["path"])
    n["modified"] = local_stamp(p.stat().st_mtime)
    raw = p.read_bytes()
    n["text"] = raw.decode("utf-8", errors="replace")
    n["version"] = version_of(raw)
    n["read_only"] = n["source"] in read_only_sources()
    return n


def version_of(raw: bytes) -> str:
    """A short content hash. Saves compare it rather than modification times, which
    iCloud and Docker mounts don't always keep precisely."""
    return hashlib.sha256(raw).hexdigest()[:16]


def folders() -> list[dict]:
    refresh()
    return db.query("SELECT source, folder, COUNT(*) AS notes FROM notes_index GROUP BY source, folder ORDER BY source, folder")


def source_list() -> list[dict]:
    refresh()
    counts = {r["source"]: r["n"] for r in db.query("SELECT source, COUNT(*) AS n FROM notes_index GROUP BY source")}
    ro, picked = read_only_sources(), library.picked()
    mounted = {d.name for d in root().iterdir()} if root().is_dir() else set()
    default = default_source() if sources() else None
    kinds = source_kinds()
    return [{"name": s, "kind": kinds[s], "notes": counts.get(s, 0), "read_only": s in ro,
             "obsidian_vault": vault_name(s) if kinds[s] == "obsidian" else None, "default": s == default,
             "added": "mounted" if s in mounted else "dashboard",
             "path": None if s in mounted else picked[s]["path"]}
            for s in sources()]


def default_source() -> str:
    want = settings().default_source
    have = sources()
    if want and want in have:
        return want
    if not have:
        _require()
    return have[0]


def writable_default() -> str | None:
    """Where a new note goes when nobody names a folder: the default folder (NOTES_DEFAULT_SOURCE,
    else the first) when Noggin may write to it, else the first folder it may write to."""
    ro = read_only_sources()
    have = [s for s in sources() if s not in ro]
    if not have:
        return None
    want = default_source()
    return want if want in have else have[0]


def _writable(rel: str):
    source = rel.partition("/")[0]
    if source in read_only_sources():
        raise ConnectorError(f"The notes folder {source} is read-only", status=403)


def _atomic_write(p: Path, text: str, mode: str = "x") -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, mode, encoding="utf-8", newline="") as f:
        f.write(text)


def file_name(title: str) -> str:
    """A note's file name (without .md) for a title: characters files and [[links]] can't hold
    become spaces."""
    return re.sub(r"\s+", " ", BAD_NAME.sub(" ", title)).strip().strip(".") or "Untitled"


def create(title: str, body: str = "", source: str | None = None, folder: str | None = None,
           tags: list[str] | None = None, properties: dict | None = None) -> dict:
    """Write a new note. Refuses to overwrite: use append for existing notes."""
    source = source or writable_default() or default_source()
    name = file_name(title)
    folder = (settings().new_note_folder if folder is None else folder).strip("/")
    rel = "/".join(x for x in (source, folder, f"{name}.md") if x)
    _writable(rel)
    p = safe_path(rel)
    fm = dict(properties or {})
    if tags:
        fm["tags"] = [t.lstrip("#") for t in tags]
    text = (("---\n" + yaml.safe_dump(fm, sort_keys=False, allow_unicode=True) + "---\n\n") if fm else "") + body.rstrip() + "\n"
    try:
        _atomic_write(p, text, "x")
    except FileExistsError:
        raise ConnectorError(f"A note called {rel} already exists; append to it instead", status=409)
    db.log_activity("notes", "create", f"New note {rel}", {"path": rel})
    _wrote(rel)
    return {"path": rel, "url": open_url(rel), "version": version_of(text.encode("utf-8"))}


def append(path_or_name: str, text: str, heading: str | None = None) -> dict:
    """Add text to the end of a note, leaving everything above untouched."""
    rel = resolve(path_or_name) or path_or_name
    p = safe_path(rel)
    rel = rel_path(p)
    _writable(rel)
    if not p.is_file():
        raise ConnectorError(f"No note called {path_or_name}", status=404)
    existing = p.read_bytes()
    sep = b"" if not existing or existing.endswith(b"\n\n") else (b"\n" if existing.endswith(b"\n") else b"\n\n")
    block = (f"## {heading}\n\n" if heading else "") + text.rstrip() + "\n"
    with open(p, "ab") as f:
        f.write(sep + block.encode("utf-8"))
    db.log_activity("notes", "append", f"Added to {rel}: {text[:200]}", {"path": rel})
    _wrote(rel)
    return {"path": rel, "url": open_url(rel), "version": version_of(p.read_bytes())}


def save(path: str, text: str, version: str, via: str = "the dashboard") -> dict:
    """Replace a whole note with text edited in the dashboard. `version` is the one
    read() returned; when the file has changed since, nothing is written (409)."""
    p = safe_path(path)
    rel = rel_path(p)
    _writable(rel)
    if not p.is_file():
        raise ConnectorError(f"No note called {path}", status=404)
    current = p.read_bytes()
    if version_of(current) != version:
        raise ConnectorError(f"{rel} changed since you opened it (in Obsidian or another tab). "
                             "Copy your edits, reload the note and edit again.", status=409)
    new = text.encode("utf-8")
    if new == current:
        return {"path": rel, "version": version, "changed": False}
    # Write beside the note and swap it in, so a crash or full disk never leaves half a note.
    tmp = p.with_name(f".{p.name}.kms-save")
    try:
        with open(tmp, "wb") as f:
            f.write(new)
            f.flush()
            os.fsync(f.fileno())
        try:
            os.chmod(tmp, p.stat().st_mode & 0o7777)
        except OSError:
            pass
        os.replace(tmp, p)
    except OSError as e:
        tmp.unlink(missing_ok=True)
        if isinstance(e, PermissionError) or e.errno == 30:  # EROFS: mounted read-only
            raise ConnectorError(f"Can't write to {rel}: the folder is mounted read-only", status=403)
        raise ConnectorError(f"Couldn't save {rel}: {e.strerror or e}", status=500)
    db.log_activity("notes", "edit", f"Edited {rel} in {via}", {"path": rel})
    _wrote(rel)
    return {"path": rel, "version": version_of(new), "changed": True}


def replace(path_or_name: str, old: str, new: str, replace_all: bool = False) -> dict:
    """Swap one exact piece of a note's text for another (empty `new` deletes it). The piece
    must appear once, unless replace_all; otherwise nothing is written and the error says why."""
    rel = resolve(path_or_name) or path_or_name
    p = safe_path(rel)
    if not p.is_file():
        raise ConnectorError(f"No note called {path_or_name}", status=404)
    raw = p.read_bytes()
    text = raw.decode("utf-8")
    if not old:
        raise ConnectorError("Say which text to replace", status=400)
    count = text.count(old)
    if count == 0:
        raise ConnectorError(f"That text isn't in {rel_path(p)}; read the note and copy the exact words", status=404)
    if count > 1 and not replace_all:
        raise ConnectorError(f"That text appears {count} times in {rel_path(p)}; include more around it "
                             "so it appears once, or pass replace_all", status=409)
    out = save(rel_path(p), text.replace(old, new) if replace_all else text.replace(old, new, 1),
               version_of(raw), via="the brain")
    return {**out, "replaced": count if replace_all else 1, "url": open_url(out["path"])}


FM_TITLE = re.compile(r"^title:[^\n]*$", re.M)


def _fm_title(text: str, title: str) -> str:
    """text with the frontmatter's title: line (if it has one) set to title."""
    m = re.match(r"---\r?\n(.*?)\r?\n---[ \t]*(\r?\n|$)", text, re.S)
    if not m or not FM_TITLE.search(m.group(1)):
        return text
    line = "title: " + yaml.safe_dump(title, allow_unicode=True, default_style=None, width=10_000).strip()
    line = line.removesuffix("\n...").strip()
    block = FM_TITLE.sub(lambda _: line, m.group(1), count=1)
    return text[:m.start(1)] + block + text[m.end(1):]


def _relink(text: str, old: set[str], new_for: dict[str, str]) -> tuple[str, int]:
    """Point [[links]] to a renamed note: each link whose target is in old gets new_for[target],
    keeping any #heading and |alias. Code is left alone."""
    count = 0

    def fix(m: re.Match) -> str:
        nonlocal count
        target = m.group(1).strip()
        key = target.removesuffix(".md")
        if key not in old:
            return m.group(0)
        count += 1
        start, end = m.span(1)
        whole = m.group(0)
        return whole[:start - m.start()] + new_for[key] + whole[end - m.start():]

    out, last = [], 0
    for c in CODE.finditer(text):
        out.append(WIKILINK.sub(fix, text[last:c.start()]))
        out.append(c.group(0))
        last = c.end()
    out.append(WIKILINK.sub(fix, text[last:]))
    return "".join(out), count


def _swap_in(p: Path, new: bytes) -> None:
    tmp = p.with_name(f".{p.name}.kms-save")
    try:
        with open(tmp, "wb") as f:
            f.write(new)
            f.flush()
            os.fsync(f.fileno())
        try:
            os.chmod(tmp, p.stat().st_mode & 0o7777)
        except OSError:
            pass
        os.replace(tmp, p)
    except OSError:
        tmp.unlink(missing_ok=True)
        raise


def rename(path_or_name: str, title: str, version: str | None = None, fm_title: str | None = None,
           via: str = "the dashboard") -> dict:
    """Give a note a new title: its file is renamed in the same folder, a title: property in its
    frontmatter follows (fm_title sets that one on its own, for undo), and [[links]] to it from
    notes in the same folder are changed to the new name, so they keep working. With version,
    nothing happens when the note changed since it was opened (409). Refuses to overwrite."""
    rel = resolve(path_or_name) or path_or_name
    p = safe_path(rel)
    rel = rel_path(p)
    _writable(rel)
    if not p.is_file():
        raise ConnectorError(f"No note called {path_or_name}", status=404)
    raw = p.read_bytes()
    if version and version_of(raw) != version:
        raise ConnectorError(f"{rel} changed since you opened it. Reload the note and rename it again.", status=409)
    title = title.strip()
    if not title:
        raise ConnectorError("Give the note a title", status=400)
    name = file_name(title)
    target = p.with_name(name + ".md")
    new_rel = rel_path(target)
    text = raw.decode("utf-8")
    old_fm = split_frontmatter(text)[0].get("title")
    retitled = _fm_title(text, title if fm_title is None else fm_title)
    moving = target != p
    if moving and target.exists() and not (target.resolve() == p.resolve() or _same_file(target, p)):
        raise ConnectorError(f"A note called {new_rel} already exists; pick another title", status=409)
    if not moving and retitled == text:
        return {"path": rel, "old_path": rel, "url": open_url(rel), "version": version_of(raw),
                "old_title": old_fm, "changed": False, "links_updated": []}

    # Which [[links]] pointed here, read from the index before anything moves.
    source = rel.partition("/")[0]
    old_inner, new_inner = rel.partition("/")[2].removesuffix(".md"), new_rel.partition("/")[2].removesuffix(".md")
    old_stem = p.stem
    refresh(wait=None)
    others_same_name = db.query("SELECT 1 FROM notes_index WHERE source = ? AND path != ? AND (path = ? OR path LIKE ?)",
                                (source, rel, f"{source}/{old_stem}.md", f"%/{old_stem}.md"))
    olds = {old_inner} | (set() if others_same_name else {old_stem})
    new_for = {old_inner: new_inner, old_stem: name}
    back = db.query("SELECT path FROM notes_index WHERE path != ? AND source = ? AND (links LIKE ? OR links LIKE ?)",
                    (rel, source, f'%"{old_stem}"%', f'%"{old_inner}"%')) if moving else []

    try:
        if retitled != text:
            _swap_in(p, retitled.encode("utf-8"))
        if moving:
            os.rename(p, target)
    except OSError as e:
        if isinstance(e, PermissionError) or e.errno == 30:
            raise ConnectorError(f"Can't rename {rel}: the folder is mounted read-only", status=403)
        raise ConnectorError(f"Couldn't rename {rel}: {e.strerror or e}", status=500)

    updated = []
    for b in back:
        bp = safe_path(b["path"])
        if not bp.is_file():
            continue
        try:
            before = bp.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        after, n = _relink(before, olds, new_for)
        if n:
            try:
                _swap_in(bp, after.encode("utf-8"))
                updated.append(b["path"])
            except OSError:
                log.warning("couldn't update links in %s after renaming %s", b["path"], rel)
    note = f" and updated links in {len(updated)} note{'s' if len(updated) != 1 else ''}" if updated else ""
    db.log_activity("notes", "rename", f"Renamed {rel} to {new_rel} in {via}{note}",
                    {"path": new_rel, "old_path": rel, "links_updated": updated})
    _wrote(new_rel, *updated, removed=(rel,) if moving else ())
    return {"path": new_rel, "old_path": rel, "url": open_url(new_rel), "version": version_of(target.read_bytes()),
            "old_title": old_fm, "changed": True, "links_updated": updated}


def _same_file(a: Path, b: Path) -> bool:
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def snapshot(path_or_name: str) -> dict:
    """A note's whole text and version, before the brain changes it (for undo)."""
    rel = resolve(path_or_name) or path_or_name
    p = safe_path(rel)
    if not p.is_file():
        raise ConnectorError(f"No note called {path_or_name}", status=404)
    raw = p.read_bytes()
    return {"path": rel_path(p), "title": rel_path(p), "text": raw.decode("utf-8", errors="replace"),
            "version": version_of(raw)}


def remove(path: str, version: str) -> None:
    """Delete a note the brain created, only if nobody has changed it since (`version` from create)."""
    p = safe_path(path)
    rel = rel_path(p)
    _writable(rel)
    if not p.is_file():
        return
    if version_of(p.read_bytes()) != version:
        raise ConnectorError(f"{rel} changed since it was created, so it wasn't deleted; delete it yourself "
                             "if you don't want it", status=409)
    p.unlink()
    db.log_activity("notes", "delete", f"Deleted {rel} (undo)", {"path": rel})
    _drop([rel])


def summary() -> str | None:
    try:
        srcs = source_list()
    except ConnectorError:
        return None
    if not srcs:
        return None
    listed = ", ".join(f"{s['name']} ({KINDS[s['kind']]}, {s['notes']} notes{', read-only' if s['read_only'] else ''})"
                       for s in srcs)
    return (f"Markdown notes folders (Obsidian: a vault {owner()} also opens in Obsidian; Noggin: notes kept only "
            f"in Noggin): {listed}. Default for new notes: {default_source()}. "
            f"Use notes_search when {owner()} asks about anything that may be in them"
            + ("; recall also finds them by meaning." if settings().index_text else "."))


def link_targets(q: str = "", limit: int = 8) -> list[dict]:
    """Notes for the [[ link picker: titles or file names containing q first, then text
    matches; the newest notes when q is empty. wikilink is the name Obsidian resolves."""
    refresh()
    q = " ".join(q.split())
    if q:
        like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        rows = db.query("SELECT * FROM notes_index WHERE title LIKE ? ESCAPE '\\' OR path LIKE ? ESCAPE '\\' "
                        "ORDER BY lower(title) LIKE lower(?) || '%' DESC, length(title) LIMIT ?", (like, like, q, limit))
        seen = {r["path"] for r in rows}
        rows += [r for r in search(q, limit=limit) if r["path"] not in seen]
    else:
        rows = db.query("SELECT * FROM notes_index ORDER BY mtime DESC LIMIT ?", (limit,))
    out = []
    kinds = source_kinds()
    for r in rows[:limit]:
        r = r if "url" in r else _row(r, kinds=kinds)
        out.append({"title": r["title"], "url": r["url"], "wikilink": Path(r["path"]).stem, "scope": r["source"],
                    "kind": r["kind"], "label": KINDS[r["kind"]],
                    "subtitle": r["source"] + (f" / {r['folder']}" if r["folder"] else "")})
    return out
