"""The dashboard's Plugins page: every plugin there is, built-in or extra, whether it is on,
set up and what it needs, and switching one on or off.

Built-in plugins live in app/plugins/. Extra plugins (from other people) live in
extra-plugins/<id>/ and can carry a manifest, kms-plugin.json:

    {"id": "weather", "name": "Weather", "version": "1.2.0", "kms": 1,
     "description": "...", "author": "...", "homepage": "https://...", "license": "MIT"}

"kms" is the plugin contract version it was written for (PLUGIN_API in core/plugin.py).
`python3 scripts/kms_plugins.py install <git URL>` checks it before installing.

Turning a plugin on or off in the main space saves PLUGINS and needs a restart, because routes
are mounted when the backend starts. In another space it saves <SPACE>_PLUGINS and works at once.
Turning one on also turns on what it requires; turning one off also turns off what requires it."""

import importlib
import json
import logging
import pkgutil
import re
import sys
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from . import overrides, spaces
from .config import get_settings
from .plugin import PLUGIN_API, Plugin, active_plugins, drop_unmet, listing, load_plugins, with_split

log = logging.getLogger("kms.plugins")
router = APIRouter(prefix="/api/plugins", tags=["plugins"])

MANIFEST = "kms-plugin.json"
READY_CHECK = re.compile(r"plugin_ready\(\s*[\"'](\w+)[\"']")


def _pkg():
    from .. import plugins as pkg
    return pkg


def _builtin_dir() -> Path:
    return Path(_pkg().__file__).resolve().parent


def discover() -> tuple[dict[str, Plugin], dict[str, str]]:
    """({id: plugin} for every plugin that imports, {folder: error} for those that don't).
    A built-in plugin wins over an extra one with the same id, as in load_plugins()."""
    pkg = _pkg()
    found: dict[str, Plugin] = {}
    broken: dict[str, str] = {}
    for mod in pkgutil.iter_modules(pkg.__path__):
        if not mod.ispkg or mod.name in found or mod.name in broken:
            continue
        try:
            p = importlib.import_module(f"{pkg.__name__}.{mod.name}").plugin
        except Exception as e:  # a broken plugin shows on the page instead of breaking it
            broken[mod.name] = f"{type(e).__name__}: {e}"
            continue
        if p.id != mod.name:
            broken[mod.name] = f"The folder is {mod.name} but the plugin says its id is {p.id!r}."
            continue
        found[p.id] = p
    return found, broken


def folder(plugin_id: str) -> Path | None:
    mod = sys.modules.get(f"{_pkg().__name__}.{plugin_id}")
    f = getattr(mod, "__file__", None)
    return Path(f).resolve().parent if f else None


def is_extra(plugin_id: str) -> bool:
    d = folder(plugin_id)
    return bool(d) and d.parent != _builtin_dir()


def manifest(path: Path | None) -> tuple[dict | None, str | None]:
    """(the folder's kms-plugin.json, or None; a problem with it, or None)."""
    if not path or not (path / MANIFEST).is_file():
        return None, None
    try:
        data = json.loads((path / MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        return None, f"{MANIFEST} can't be read: {e}"
    if not isinstance(data, dict):
        return None, f"{MANIFEST} should hold one JSON object."
    return data, manifest_problem(data, path.name)


def manifest_problem(data: dict, folder_name: str) -> str | None:
    if data.get("id") != folder_name:
        return f"{MANIFEST} says the id is {data.get('id')!r}, but the folder is {folder_name}."
    kms = data.get("kms", 1)
    if not isinstance(kms, int) or kms < 1:
        return f'"kms" in {MANIFEST} should be a whole number, the plugin contract version (now {PLUGIN_API}).'
    if kms > PLUGIN_API:
        return (f"Written for a newer Noggin (plugin contract {kms}; this Noggin has {PLUGIN_API}). "
                "Update Noggin, or use an older version of the plugin.")
    return None


def uses(path: Path | None, others: set[str]) -> list[str]:
    """Other plugins this one uses when they are set up (plugin_ready checks in its code)."""
    if not path:
        return []
    found: set[str] = set()
    for py in path.rglob("*.py"):
        if "tests" in py.relative_to(path).parts:
            continue
        try:
            found |= set(READY_CHECK.findall(py.read_text(encoding="utf-8")))
        except OSError:
            continue
    return sorted(found & others)


def has_settings(plugin_id: str) -> bool:
    d = folder(plugin_id)
    return bool(d) and (d / "settings.py").is_file()


def _ids(raw: str | None, avail: dict[str, Plugin]) -> set[str] | None:
    """The plugin ids a PLUGINS-style value names; None for "all" or empty."""
    raw = (raw or "").strip()
    if raw in ("", "all"):
        return None
    return with_split({x.strip() for x in raw.split(",") if x.strip()}, avail) & set(avail)


def resolve(wanted: set[str], avail: dict[str, Plugin]) -> set[str]:
    """What actually runs for a list: plus what the listed ones bring, minus those whose
    requirements are missing (as load_plugins does)."""
    ids = set(wanted)
    todo = list(ids)
    while todo:
        for b in avail[todo.pop()].brings:
            if b in avail and b not in ids:
                ids.add(b)
                todo.append(b)
    return set(drop_unmet({k: avail[k] for k in ids}, quiet=True))


def with_requirements(pid: str, avail: dict[str, Plugin]) -> set[str]:
    out, todo = set(), [pid]
    while todo:
        cur = todo.pop()
        if cur in out or cur not in avail:
            continue
        out.add(cur)
        todo += avail[cur].requires
    return out


def dependents(pid: str, avail: dict[str, Plugin]) -> set[str]:
    """Plugins that require pid, directly or through others."""
    out, todo = set(), [pid]
    while todo:
        cur = todo.pop()
        for p in avail.values():
            if cur in p.requires and p.id not in out:
                out.add(p.id)
                todo.append(p.id)
    return out


def _status(p: Plugin) -> dict:
    try:
        s = p.status()
        return {"status": s.state, "detail": s.detail,
                "action": {"label": s.action_label, "url": s.action_url} if s.action_url else None}
    except Exception as e:  # a plugin's status check shouldn't break the page
        return {"status": "error", "detail": str(e), "action": None}


def catalog(space: str | None = None) -> dict:
    space = space or spaces.MAIN
    if not spaces.exists(space):
        raise HTTPException(404, f"No space called {space}")
    avail, broken = discover()
    loaded = load_plugins()
    main = spaces.is_main(space)
    with spaces.use(space):
        here = active_plugins(space)
        rows = []
        for p in avail.values():
            d = folder(p.id)
            extra = is_extra(p.id)
            data, problem = manifest(d) if extra else (None, None)
            row = {
                "id": p.id, "name": p.name, "description": p.description,
                "source": "extra" if extra else "built-in",
                "version": (data or {}).get("version"),
                "author": (data or {}).get("author"),
                "homepage": (data or {}).get("homepage"),
                "license": (data or {}).get("license"),
                "manifest": data is not None, "problem": problem,
                "loaded": p.id in loaded,
                "on": p.id in here,
                "requires": p.requires, "brings": p.brings,
                "needed_by": sorted(x.id for x in avail.values() if p.id in x.requires),
                "uses": uses(d, set(avail) - {p.id}),
                "tools": [t.name for t in p.tools],
                "jobs": [{"id": j.id, "description": j.description,
                          "when": f"every {j.every_minutes} min" if j.every_minutes else j.at} for j in p.jobs],
                "settings": has_settings(p.id),
                "setup_guide": p.setup is not None,
                "status": None, "detail": "", "action": None,
            }
            if p.id in here:
                row.update(_status(p))
            rows.append(row)
    rows.sort(key=lambda r: (r["source"] != "built-in", r["name"].lower()))
    wanted = resolve(_ids(get_settings().plugins, avail) or set(avail), avail)
    return {
        "space": space, "main_space": spaces.MAIN, "is_main": main,
        "space_name": spaces.name(space),
        "spaces": [{"id": sid, "name": spaces.name(sid)} for sid in spaces.ids()],
        "editable": bool(get_settings().api_token),
        "plugin_api": PLUGIN_API,
        # PLUGINS was changed since the backend started: a restart applies it.
        "restart_needed": wanted != set(loaded),
        "pending": {"on": sorted(wanted - set(loaded)), "off": sorted(set(loaded) - wanted)},
        "plugins": rows,
        "broken": [{"id": k, "error": v} for k, v in sorted(broken.items())],
    }


@router.get("/catalog")
async def read(space: str | None = None):
    """Every plugin there is, loaded or not, with its state in the space."""
    return catalog(space)


class Switch(BaseModel):
    space: str | None = None
    id: str
    on: bool


@router.put("/switch")
async def switch(body: Switch):
    """Turn a plugin on or off in a space, with what it requires (on) or what requires it (off).
    Returns the page again plus "changed": every plugin id switched."""
    if not get_settings().api_token:
        raise HTTPException(403, "Set a password (API_TOKEN) to change plugins here.")
    space = body.space or spaces.MAIN
    if not spaces.exists(space):
        raise HTTPException(404, f"No space called {space}")
    avail, _ = discover()
    if body.id not in avail:
        raise HTTPException(404, f"No plugin called {body.id}")
    group = with_requirements(body.id, avail) if body.on else {body.id} | dependents(body.id, avail)

    if spaces.is_main(space):
        current = _ids(get_settings().plugins, avail)
        current = set(avail) if current is None else current
        # Keep what's running now in the list, so switching one never drops another by surprise.
        current = resolve(current, avail)
        new = current | group if body.on else current - group
        new = resolve(new, avail)
        key = "PLUGINS"
        value = listing(new, avail)
    else:
        loaded = load_plugins()
        if body.on and not group <= set(loaded):
            names = ", ".join(sorted(avail[x].name for x in group - set(loaded)))
            raise HTTPException(409, f"Turn {names} on in {spaces.name(spaces.MAIN)} first: "
                                     "a plugin runs in other spaces only when it runs there.")
        current = set(active_plugins(space))
        new = current | group if body.on else current - (group & set(loaded))
        new = set(drop_unmet({k: loaded[k] for k in new}, quiet=True))
        key = f"{space.upper()}_PLUGINS"
        value = listing(new, loaded)
    overrides.update({key: value})
    log.info("plugins in %s: %s", space, value)
    changed = (new - current) if body.on else (current - new)
    return {**catalog(space), "changed": sorted(changed)}
