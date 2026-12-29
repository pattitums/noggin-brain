"""The library: one parent folder, such as the iCloud Obsidian folder, mounted at
NOTES_LIBRARY (/library). docker-compose.yml always mounts it: NOTES_LIBRARY_PATH in
.env names the folder on the computer, and ./notes in the repo is the default. From
the dashboard you pick folders inside it to use as notes sources, or create new ones,
with no change to docker-compose and no restart.

A container can't mount new host folders while it runs, so this is the trade:
mount the parent once, and everything below it can be picked at runtime. Folders
outside it need their own mount under NOTES_ROOT (docker-compose.override.yml).

Picked folders are kept in Noggin's database (kv "notes.library"), not in files,
so nothing personal ends up in the repo.
"""

import json
import os
import re
from pathlib import Path

from ...core import db
from ...core.errors import ConnectorError
from .settings import settings

KEY = "notes.library"
BAD_NAME = re.compile(r'[\\/:*?"<>|#^\[\]]')


def root() -> Path:
    return Path(settings().library)


def configured() -> bool:
    return root().is_dir()


def host_path() -> str:
    """The library's folder on the computer, as docker-compose.yml passes it in
    (NOTES_LIBRARY_HOST), for showing in the dashboard. Empty outside Docker."""
    return os.environ.get("NOTES_LIBRARY_HOST", "")


def picked() -> dict[str, dict]:
    """{source name: {"path": relative path in the library, "read_only": bool, "vault": str | None,
    "kind": "obsidian" | "noggin" (only when set in Folders; otherwise found from the folder)}}"""
    raw = db.kv_get(KEY)
    try:
        return json.loads(raw) if raw else {}
    except ValueError:
        return {}


def _save(entries: dict) -> None:
    db.kv_set(KEY, json.dumps(dict(sorted(entries.items()))))


def folder(rel: str) -> Path | None:
    """A folder inside the library, or None if the path leaves it or is hidden."""
    if not configured():
        return None
    base = root().resolve()
    rel = (rel or "").strip().strip("/")
    p = (base / rel).resolve() if rel else base
    if p != base and (base not in p.parents or any(x.startswith(".") for x in p.relative_to(base).parts)):
        return None
    return p


def _need(rel: str) -> Path:
    if not configured():
        raise ConnectorError("No notes library: set NOTES_LIBRARY_PATH in .env and run docker compose up -d "
                             "(see docs/setup.md)", status=503)
    p = folder(rel)
    if p is None or not p.is_dir():
        raise ConnectorError(f"Not a folder in the library: {rel or '/'}", status=404)
    return p


def _rel(p: Path) -> str:
    return p.relative_to(root().resolve()).as_posix() if p != root().resolve() else ""


def detect_vault(p: Path) -> str | None:
    """The Obsidian vault a folder belongs to, as "Vault" or "Vault/folder in it":
    the nearest folder at or above it (inside the library) that has a .obsidian folder."""
    base = root().resolve()
    for d in [p, *p.parents]:
        if (d / ".obsidian").is_dir():
            inner = p.relative_to(d).as_posix()
            return d.name if inner == "." else f"{d.name}/{inner}"
        if d == base:
            break
    return None


def browse(rel: str = "") -> dict:
    """The folders inside one library folder, for the picker."""
    if not configured():
        return {"configured": False, "host": host_path(), "path": "", "folders": []}
    p = _need(rel)
    by_path = {e["path"]: name for name, e in picked().items()}
    subs = []
    try:
        entries = sorted(p.iterdir(), key=lambda d: d.name.lower())
    except OSError as e:
        raise ConnectorError(f"Can't read {rel or 'the library'}: {e}", status=403)
    for d in entries:
        if d.name.startswith(".") or not d.is_dir():
            continue
        r = _rel(d)
        subs.append({"name": d.name, "path": r, "vault": (d / ".obsidian").is_dir(), "source": by_path.get(r)})
    here = _rel(p)
    return {"configured": True, "host": host_path(), "path": here, "name": p.name if here else "Library", "vault": detect_vault(p),
            "source": by_path.get(here), "folders": subs}


def _check_name(name: str) -> str:
    name = (name or "").strip()
    if not name or name.startswith(".") or BAD_NAME.search(name):
        raise ConnectorError('Choose a name without / \\ : * ? " < > | # ^ [ ] that doesn\'t start with a dot', status=400)
    return name


def make_folder(parent: str, name: str) -> dict:
    """Create a new folder inside the library."""
    p = _need(parent)
    name = _check_name(name)
    new = p / name
    if new.exists():
        raise ConnectorError(f"{name} already exists here", status=409)
    new.mkdir()
    rel = _rel(new.resolve())
    db.log_activity("notes", "folder", f"New folder {rel} in the notes library", {"path": rel})
    return {"path": rel}


def add(name: str, rel: str, read_only: bool = False) -> dict:
    """Use a library folder as a notes source called `name`."""
    from . import vault

    name = _check_name(name)
    p = _need(rel)
    rel = _rel(p)
    if name in vault.sources():
        raise ConnectorError(f"There is already a notes folder called {name}", status=409)
    entries = picked()
    entries[name] = {"path": rel, "read_only": bool(read_only), "vault": detect_vault(p)}
    _save(entries)
    db.log_activity("notes", "source", f"Added notes folder {name} ({rel or 'library'})", {"name": name, "path": rel})
    vault.sync(force=True)
    return {"name": name, **entries[name]}


def update(name: str, read_only: bool | None = None, new_name: str | None = None, kind: str | None = None) -> dict:
    from . import vault

    entries = picked()
    if name not in entries:
        raise ConnectorError(f"{name} wasn't added from the dashboard", status=404)
    if kind is not None and kind not in vault.KINDS:
        raise ConnectorError(f"A notes folder is {' or '.join(vault.KINDS)}, not {kind}", status=400)
    entry = entries.pop(name)
    if read_only is not None:
        entry["read_only"] = bool(read_only)
    if kind is not None:
        entry["kind"] = kind
    if new_name and new_name.strip() != name:
        new_name = _check_name(new_name)
        if new_name in vault.sources():
            raise ConnectorError(f"There is already a notes folder called {new_name}", status=409)
        name = new_name
    entries[name] = entry
    _save(entries)
    vault.sync(force=True)
    return {"name": name, **entry}


def remove(name: str) -> dict:
    """Stop using a folder as a notes source. The folder and its notes stay as they are."""
    from . import vault

    entries = picked()
    if entries.pop(name, None) is None:
        raise ConnectorError(f"{name} wasn't added from the dashboard", status=404)
    _save(entries)
    db.log_activity("notes", "source", f"Removed notes folder {name} (files kept)", {"name": name})
    vault.sync(force=True)
    return {"removed": name}


NOGGIN = "Noggin"


def start_noggin() -> dict:
    """Noggin's own notes: a folder called Noggin at the top of the library, made if it isn't
    there, used as a notes folder of kind "noggin" and as the home for new notes when no other
    is set. For anyone who doesn't keep notes in Obsidian, or wants some kept only here."""
    from . import vault

    base = _need("")
    if NOGGIN in vault.sources():
        raise ConnectorError(f"There is already a notes folder called {NOGGIN}", status=409)
    d = base / NOGGIN
    if d.exists() and not d.is_dir():
        raise ConnectorError(f"{NOGGIN} in the library is a file, not a folder", status=409)
    made = not d.exists()
    d.mkdir(exist_ok=True)
    entries = picked()
    entries[NOGGIN] = {"path": NOGGIN, "read_only": False, "vault": None, "kind": "noggin"}
    _save(entries)
    db.log_activity("notes", "source", f"{'Made' if made else 'Using'} the {NOGGIN} notes folder in the library",
                    {"name": NOGGIN, "path": NOGGIN})
    vault.sync(force=True)
    return {"name": NOGGIN, **entries[NOGGIN], "created": made}


def first_run() -> bool:
    """On a new install, start Noggin's own notes folder without being asked, so notes work before
    anything is connected. Only in the main space, only while no folder has ever been picked there
    (so removing it later sticks), and only when the library is empty and can be written to: a
    library that already holds folders is someone's own notes, and they pick what to use."""
    from ...core import spaces
    from . import vault

    if not spaces.is_main() or db.kv_get(KEY) is not None or not configured() or vault.sources():
        return False
    try:
        if not os.access(root(), os.W_OK) or any(not d.name.startswith(".") for d in root().iterdir()):
            return False
        start_noggin()
    except (ConnectorError, OSError):
        return False
    return True

