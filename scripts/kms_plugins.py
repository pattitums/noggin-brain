#!/usr/bin/env python3
"""See, check, add and remove Noggin plugins. Standard library only, so it runs
before anything is installed (and coding agents can rely on it).

    python3 scripts/kms_plugins.py list               # what's installed and how it fits together
    python3 scripts/kms_plugins.py check              # rules that keep every plugin removable
    python3 scripts/kms_plugins.py new weather --name "Weather" [--requires notion] [--no-ui]
    python3 scripts/kms_plugins.py new weather --extra  # a plugin of your own, in extra-plugins/weather/
    python3 scripts/kms_plugins.py install https://github.com/someone/kms-weather   # an extra plugin
    python3 scripts/kms_plugins.py remove money       # shows the plan; add --yes to do it
    python3 scripts/kms_plugins.py remove notion --cascade --yes   # also removes money, reminders

What `remove` touches (see docs/plugins.md, "Removing a plugin"):
  - backend/app/plugins/<id>/ and dashboard/src/plugins/<id>/
  - files tagged `[plugin: <id>]` in their first lines (e.g. docs/money.md)
  - tests whose plugin imports are all being removed
  - blocks in .env.example whose header ends in `[plugin: <id>]`
  - Markdown blocks between `<!-- plugin: <id> -->` and `<!-- /plugin: <id> -->`
  - rows for /api/<id>/ in docs/api.md and the plugin's row in docs/features.md
  - the id in the PLUGINS comment of .env.example, and a CHANGELOG line under Unreleased
Then it lists every remaining mention, for a person or an agent to tidy by hand.

Extra plugins (from other people) live in extra-plugins/<id>/: the backend package at the
top, the dashboard tab in dashboard/, tests in tests/. list and check include them, and
remove deletes the whole folder. An extra plugin describes itself in kms-plugin.json (id, name,
version, the plugin contract "kms" it was written for, author, homepage, license); install checks
it, runs the plugin's tests and keeps the folder only if they pass. See docs/plugins.md, "Extra plugins".
"""

from __future__ import annotations

import argparse
import ast
import re
import json
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "backend" / "app" / "plugins"
DASHBOARD = ROOT / "dashboard" / "src" / "plugins"
EXTRA = ROOT / "extra-plugins"
TESTS = ROOT / "backend" / "tests"
ENV_EXAMPLE = ROOT / ".env.example"
README = ROOT / "README.md"
ROW_DOCS = [README, ROOT / "docs" / "api.md", ROOT / "docs" / "features.md"]  # rows stripped on remove
CHANGELOG = ROOT / "CHANGELOG.md"
CORE_PATHS = [ROOT / "backend" / "app" / "core", ROOT / "backend" / "app" / "main.py",
              ROOT / "dashboard" / "src" / "core", ROOT / "dashboard" / "src" / "App.jsx",
              ROOT / "dashboard" / "src" / "main.jsx"]
SKIP_DIRS = {".git", "node_modules", "dist", "__pycache__", ".pytest_cache", "data", ".venv", "venv"}
ID_RE = re.compile(r"^[a-z][a-z0-9_]*$")
MANIFEST = "kms-plugin.json"
PLUGIN_PY = ROOT / "backend" / "app" / "core" / "plugin.py"
TEST_IMPORT = re.compile(r"^\s*(?:from|import)\s+app\.plugins\.(\w+)", re.M)


@dataclass
class Info:
    id: str
    name: str = ""
    description: str = ""
    requires: list[str] = field(default_factory=list)
    soft: set[str] = field(default_factory=set)        # other plugins used only when ready
    hard_imports: set[str] = field(default_factory=set)  # other plugins imported at module level
    tools: list[str] = field(default_factory=list)
    env_prefix: str = ""
    ui: bool = False
    extra: bool = False                                  # from extra-plugins/, not built in
    declared_id: str | None = None
    problems: list[str] = field(default_factory=list)
    unexplained: list[str] = field(default_factory=list)  # settings with no plain-word EXPLAIN entry


# ---------------------------------------------------------------- discovery

def _packages(base: Path) -> set[str]:
    if not base.is_dir():
        return set()
    return {p.name for p in base.iterdir() if p.is_dir() and (p / "__init__.py").exists()}


def plugin_dirs() -> list[str]:
    return sorted(_packages(BACKEND) | _packages(EXTRA))


def is_extra(pid: str) -> bool:
    return not (BACKEND / pid / "__init__.py").exists() and (EXTRA / pid / "__init__.py").exists()


def backend_dir(pid: str) -> Path:
    return EXTRA / pid if is_extra(pid) else BACKEND / pid


def dashboard_dir(pid: str) -> Path:
    return EXTRA / pid / "dashboard" if is_extra(pid) else DASHBOARD / pid


def _literal(node):
    try:
        return ast.literal_eval(node)
    except Exception:
        return None


def _unexplained(path: Path) -> list[str]:
    """Settings fields in a settings.py that its EXPLAIN dict doesn't cover (shown in the Settings tab)."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError):
        return []
    explained: set[str] = set()
    fields: list[str] = []
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "EXPLAIN" for t in node.targets) \
                and isinstance(node.value, ast.Dict):
            explained |= {k.value.lower() for k in node.value.keys if isinstance(k, ast.Constant)}
        if isinstance(node, ast.ClassDef) and any("Settings" in ast.unparse(b) for b in node.bases):
            prefix = ""
            for item in node.body:
                if isinstance(item, ast.Assign) and any(getattr(t, "id", None) == "model_config" for t in item.targets):
                    prefix = next((_literal(k.value) or "" for k in getattr(item.value, "keywords", [])
                                   if k.arg == "env_prefix"), "")
                if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name) and item.target.id != "model_config":
                    env_only = "env_only" in ast.unparse(item.value) if item.value else False
                    if not env_only and "explain" not in (ast.unparse(item.value) if item.value else ""):
                        fields.append((item.target.id, (prefix + item.target.id).lower()))
    return [env.upper() for name, env in fields if name.lower() not in explained and env not in explained]


def scan(pid: str) -> Info:
    info = Info(pid, ui=(dashboard_dir(pid) / "index.js").exists(), extra=is_extra(pid))
    folder = backend_dir(pid)
    info.unexplained = _unexplained(folder / "settings.py")
    others = set(plugin_dirs()) - {pid}
    for py in sorted(f for f in folder.rglob("*.py") if "tests" not in f.relative_to(folder).parts):
        text = py.read_text(encoding="utf-8")
        try:
            tree = ast.parse(text)
        except SyntaxError as e:
            info.problems.append(f"{py.relative_to(ROOT)}: syntax error: {e}")
            continue
        ready_checks = set(re.findall(r"plugin_ready\(\s*[\"'](\w+)[\"']", text))
        top_level = {id(n) for n in tree.body}
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "Plugin":
                kw = {k.arg: k.value for k in node.keywords}
                info.declared_id = _literal(kw.get("id"))
                info.name = _literal(kw.get("name")) or ""
                info.description = _literal(kw.get("description")) or ""
                info.requires = _literal(kw.get("requires")) or []
            if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "ToolSpec" and node.args:
                name = _literal(node.args[0])
                if isinstance(name, str):
                    info.tools.append(name)
            if isinstance(node, ast.keyword) and node.arg == "env_prefix":
                info.env_prefix = _literal(node.value) or ""
            if isinstance(node, ast.ImportFrom) and node.level >= 2 and node.module:
                other = node.module.split(".")[0]
                if other not in others:
                    continue
                if id(node) in top_level:
                    info.hard_imports.add(other)
                elif other in ready_checks:
                    info.soft.add(other)
                else:
                    info.hard_imports.add(other)
    # The dashboard panel may call another plugin's API; it must cope with a 404 (.catch).
    if info.ui:
        for f in dashboard_dir(pid).rglob("*.js*"):
            info.soft |= set(re.findall(r"/api/(\w+)/", f.read_text(encoding="utf-8"))) & others
    info.soft -= set(info.requires)
    return info


def scan_all() -> dict[str, Info]:
    return {pid: scan(pid) for pid in plugin_dirs()}


def dependents(infos: dict[str, Info], pid: str) -> set[str]:
    """Plugins that `requires` pid, directly or through others."""
    out, todo = set(), [pid]
    while todo:
        cur = todo.pop()
        for i in infos.values():
            if cur in i.requires and i.id not in out:
                out.add(i.id)
                todo.append(i.id)
    return out


def repo_files():
    for p in ROOT.rglob("*"):
        if p.is_file() and not (set(p.relative_to(ROOT).parts) & SKIP_DIRS):
            yield p


def plugin_api() -> int:
    """The plugin contract version (PLUGIN_API in backend/app/core/plugin.py)."""
    m = re.search(r"^PLUGIN_API\s*=\s*(\d+)", PLUGIN_PY.read_text(encoding="utf-8"), re.M) if PLUGIN_PY.exists() else None
    return int(m.group(1)) if m else 1


def read_manifest(folder: Path) -> tuple[dict | None, list[str]]:
    """(kms-plugin.json of a plugin folder or None, problems with it)."""
    f = folder / MANIFEST
    if not f.is_file():
        return None, []
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except ValueError as e:
        return None, [f"{MANIFEST} isn't valid JSON: {e}"]
    if not isinstance(data, dict):
        return None, [f"{MANIFEST} should hold one JSON object"]
    return data, manifest_problems(data, folder.name)


def manifest_problems(data: dict, folder_name: str) -> list[str]:
    out = []
    pid = data.get("id")
    if not isinstance(pid, str) or not ID_RE.match(pid):
        out.append(f'{MANIFEST}: "id" must be lowercase letters, digits and _')
    elif pid != folder_name:
        out.append(f'{MANIFEST}: "id" is {pid!r} but the folder is {folder_name!r}')
    for key in ("name", "version"):
        if not isinstance(data.get(key), str) or not data.get(key).strip():
            out.append(f'{MANIFEST}: "{key}" is missing')
    kms = data.get("kms")
    if not isinstance(kms, int) or kms < 1:
        out.append(f'{MANIFEST}: "kms" must be the plugin contract version it was written for (now {plugin_api()})')
    elif kms > plugin_api():
        out.append(f"{MANIFEST}: written for plugin contract {kms}, but this Noggin has {plugin_api()}; update Noggin first")
    return out


# ---------------------------------------------------------------- list

def cmd_list(_args) -> int:
    infos = scan_all()
    for i in infos.values():
        deps = sorted(dependents(infos, i.id))
        print(f"{i.id}  ({i.name or '?'}){'' if i.ui else '  [no dashboard tab]'}{'  [extra]' if i.extra else ''}")
        print(f"    {i.description}")
        if i.extra:
            data, _ = read_manifest(backend_dir(i.id))
            if data:
                print(f"    version {data.get('version', '?')}" + (f", {data['homepage']}" if data.get("homepage") else ""))
        if i.requires:
            print(f"    requires: {', '.join(i.requires)}")
        if i.soft:
            print(f"    uses when set up: {', '.join(sorted(i.soft))}")
        if deps:
            print(f"    needed by: {', '.join(deps)}")
        if i.env_prefix:
            print(f"    settings: {i.env_prefix}* in .env")
        if i.tools:
            print(f"    brain tools: {', '.join(i.tools)}")
    orphans = sorted(p.name for p in DASHBOARD.iterdir() if p.is_dir() and p.name not in infos)
    if orphans:
        print(f"\nDashboard folders with no backend plugin: {', '.join(orphans)}")
    return 0


# ---------------------------------------------------------------- check

def cmd_check(_args) -> int:
    infos = scan_all()
    errors, warnings = [], []
    env = ENV_EXAMPLE.read_text(encoding="utf-8") if ENV_EXAMPLE.exists() else ""
    tools_seen: dict[str, str] = {}
    for i in infos.values():
        errors += i.problems
        if not ID_RE.match(i.id):
            errors.append(f"{i.id}: folder name must be lowercase letters, digits and _")
        if i.declared_id != i.id:
            errors.append(f"{i.id}: Plugin(id=...) is {i.declared_id!r}; it must equal the folder name")
        for r in i.requires:
            if r not in infos:
                errors.append(f"{i.id}: requires {r!r}, which isn't installed")
        for h in sorted(i.hard_imports - set(i.requires)):
            errors.append(f"{i.id}: imports plugin {h!r} without listing it in requires=[...]. Add it to requires, "
                          f"or import it inside a function after `if plugin_ready(\"{h}\"):`")
        for t in i.tools:
            if t in tools_seen:
                errors.append(f"{i.id}: tool {t} is also defined by {tools_seen[t]}")
            tools_seen[t] = i.id
        if i.extra:
            data, problems = read_manifest(backend_dir(i.id))
            errors += [f"extra-plugins/{i.id}: {p}" for p in problems]
            if data is None and not problems:
                warnings.append(f"extra-plugins/{i.id}: no {MANIFEST}; add one so the Plugins page shows its version "
                                "and `install` can check it (see docs/plugins.md)")
        if i.env_prefix and not i.extra and f"[plugin: {i.id}]" not in env:
            warnings.append(f"{i.id}: has {i.env_prefix}* settings but no `# --- ... [plugin: {i.id}]` block in .env.example")
        if i.unexplained:
            warnings.append(f"{i.id}: settings without plain-word help in EXPLAIN (settings.py): {', '.join(i.unexplained)}")
    dash = [(p.name, p) for p in DASHBOARD.iterdir() if p.is_dir()]
    dash += [(pid, EXTRA / pid / "dashboard") for pid in sorted(_packages(EXTRA))
             if (EXTRA / pid / "dashboard").is_dir()]
    for name, d in sorted(dash):
        where = d.relative_to(ROOT)
        idx = d / "index.js"
        if not idx.exists():
            errors.append(f"{where}: missing index.js")
            continue
        m = re.search(r"\bid:\s*[\"']([\w-]+)[\"']", idx.read_text(encoding="utf-8"))
        if not m or m.group(1) != name:
            errors.append(f"{where}/index.js: id must be {name!r}")
        if name not in infos:
            errors.append(f"{where}: no backend plugin with that id")
    for pid in sorted(_packages(EXTRA) & _packages(BACKEND)):
        warnings.append(f"extra-plugins/{pid} has the id of a built-in plugin, so it is ignored; rename it")
    # The core must never name a plugin, or deleting one would break it.
    ids = set(infos)
    for base in CORE_PATHS:
        files = [base] if base.is_file() else list(base.rglob("*")) if base.exists() else []
        for f in files:
            if f.suffix not in (".py", ".js", ".jsx"):
                continue
            text = f.read_text(encoding="utf-8")
            for m in re.finditer(r"(?:app\.plugins\.|\.\.plugins\.|from \.plugins\.|plugins/)(\w+)", text):
                if m.group(1) in ids:
                    errors.append(f"{f.relative_to(ROOT)}: core code imports plugin {m.group(1)!r}")
    # Core tests must run with any set of plugins.
    for t in ("test_api.py", "test_plugins.py", "test_anthropic_provider.py"):
        p = TESTS / t
        if p.exists() and TEST_IMPORT.search(p.read_text(encoding="utf-8")):
            errors.append(f"backend/tests/{t}: core test imports a plugin; move that test to test_<plugin>.py")
    for w in warnings:
        print(f"warning: {w}")
    for e in errors:
        print(f"error: {e}")
    if not errors:
        print(f"ok: {len(infos)} plugins ({', '.join(infos)}); each can be removed cleanly.")
    return 1 if errors else 0


# ---------------------------------------------------------------- remove

def strip_env_blocks(text: str, ids: set[str]) -> str:
    out, skipping = [], False
    for line in text.splitlines(keepends=True):
        m = re.match(r"#\s*---.*---\s*(?:\[plugin:\s*(\w+)\])?\s*$", line)
        if m:
            skipping = m.group(1) in ids
        if not skipping:
            out.append(line)
    text = "".join(out)

    def fix_plugins_line(m):
        kept = [x for x in m.group(2).split(",") if x.strip() not in ids]
        return m.group(1) + ",".join(kept) + m.group(3)
    return re.sub(r"(# \()([\w,]*)(\)\.)", fix_plugins_line, text)


def strip_md_blocks(text: str, ids: set[str]) -> str:
    for pid in ids:
        text = re.sub(rf"\n?<!-- plugin: {pid} -->.*?<!-- /plugin: {pid} -->\n?", "\n", text, flags=re.S)
    return text


def strip_readme(text: str, ids: set[str]) -> str:
    lines = []
    for line in text.splitlines(keepends=True):
        if any(re.match(rf"\s{{4}}{pid}/\s", line) for pid in ids):
            continue
        if line.startswith("|") and any(f"`/api/{pid}/" in line or f"(`{pid}`)" in line for pid in ids):
            continue
        lines.append(line)
    return "".join(lines)


def tagged_files(ids: set[str]) -> list[Path]:
    out = []
    for f in repo_files():
        if f.suffix in (".png", ".jpg", ".ico", ".lock") or f.name == "package-lock.json":
            continue
        try:
            head = "".join(f.read_text(encoding="utf-8").splitlines(keepends=True)[:5])
        except (UnicodeDecodeError, OSError):
            continue
        m = re.search(r"\[plugin:\s*(\w+)\]", head)
        # .env.example and README carry block tags, not file tags.
        if m and m.group(1) in ids and f not in (ENV_EXAMPLE, README) and not head.lstrip().startswith("# ---"):
            out.append(f)
    return out


def add_changelog(names: list[str]) -> None:
    if not CHANGELOG.exists():
        return
    text = CHANGELOG.read_text(encoding="utf-8")
    listed = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
    line = f"- Removed the {listed} plugin{'s' if len(names) > 1 else ''}.\n"
    m = re.search(r"## \[Unreleased\]\n", text)
    if not m:
        return
    start = m.end()
    nxt = re.search(r"\n## \[", text[start:])
    section = text[start:start + nxt.start()] if nxt else text[start:]
    if "### Removed\n" in section:
        i = start + section.index("### Removed\n") + len("### Removed\n")
        text = text[:i] + line + text[i:]
    else:
        end = start + (nxt.start() + 1 if nxt else len(section))
        text = text[:end].rstrip("\n") + "\n\n### Removed\n" + line + "\n" + text[end:]
    CHANGELOG.write_text(text, encoding="utf-8")


def cmd_remove(args) -> int:
    infos = scan_all()
    ids = set(args.ids)
    unknown = ids - set(infos)
    if unknown:
        print(f"Not installed: {', '.join(sorted(unknown))}. Installed: {', '.join(infos)}")
        return 1
    needed_by = set().union(*(dependents(infos, i) for i in ids)) - ids
    if needed_by and not args.cascade:
        print(f"{', '.join(sorted(needed_by))} require{'s' if len(needed_by) == 1 else ''} "
              f"{', '.join(sorted(ids))}. Remove {'it' if len(needed_by) == 1 else 'them'} too with --cascade, "
              "or remove the dependency from that plugin first.")
        return 1
    ids |= needed_by
    soft_users = sorted(i.id for i in infos.values() if i.id not in ids and i.soft & ids)

    folders = [p for pid in sorted(ids)
               for p in ((EXTRA / pid,) if is_extra(pid) else (BACKEND / pid, DASHBOARD / pid)) if p.exists()]
    tests, mixed = [], []
    for t in sorted(TESTS.glob("test_*.py")):
        used = set(TEST_IMPORT.findall(t.read_text(encoding="utf-8")))
        if used and used <= ids:
            tests.append(t)
        elif used & ids:
            mixed.append(t)
    files = tagged_files(ids)

    print(f"Removing: {', '.join(sorted(ids))}")
    for p in folders + tests + files:
        print(f"  delete {p.relative_to(ROOT)}{'/' if p.is_dir() else ''}")
    print("  edit   .env.example (its settings block, PLUGINS comment), docs/api.md and docs/features.md rows,")
    print("         Markdown blocks marked <!-- plugin: id -->, CHANGELOG.md (Unreleased > Removed)")
    if mixed:
        print("  tests that also cover other plugins (skipped automatically; edit by hand): "
              + ", ".join(str(t.relative_to(ROOT)) for t in mixed))
    if soft_users:
        print(f"  {', '.join(soft_users)} use{'s' if len(soft_users) == 1 else ''} it only when it's set up; "
              "that code keeps working and can be tidied by hand.")
    if not args.yes:
        print("\nNothing changed yet. Run again with --yes to do it.")
        return 0

    for p in folders:
        shutil.rmtree(p)
    for p in tests + files:
        p.unlink()
    if ENV_EXAMPLE.exists():
        ENV_EXAMPLE.write_text(strip_env_blocks(ENV_EXAMPLE.read_text(encoding="utf-8"), ids), encoding="utf-8")
    for doc in ROW_DOCS:
        if doc.exists():
            doc.write_text(strip_readme(doc.read_text(encoding="utf-8"), ids), encoding="utf-8")
    for md in repo_files():
        if md.suffix == ".md" and md != CHANGELOG:
            text = md.read_text(encoding="utf-8")
            new = strip_md_blocks(text, ids)
            if new != text:
                md.write_text(new, encoding="utf-8")
    # Extra plugins aren't part of this repo's history, so only built-in ones get a CHANGELOG line.
    built_in = [infos[i].name or i for i in sorted(ids) if not infos[i].extra]
    if built_in:
        add_changelog(built_in)

    print("\nDone. Still mentioned (check each; CHANGELOG history is left alone):")
    words = {i for i in ids} | {infos[i].name for i in ids if infos[i].name}
    pat = re.compile(r"\b(" + "|".join(re.escape(w) for w in sorted(words, key=len, reverse=True)) + r")\b", re.I)
    hits = 0
    for f in sorted(repo_files()):
        if f == CHANGELOG or f.suffix in (".png", ".jpg", ".ico") or f.name == "package-lock.json":
            continue
        try:
            lines = f.read_text(encoding="utf-8").splitlines()
        except (UnicodeDecodeError, OSError):
            continue
        for n, line in enumerate(lines, 1):
            if pat.search(line):
                hits += 1
                print(f"  {f.relative_to(ROOT)}:{n}: {line.strip()[:110]}")
    if not hits:
        print("  nothing")
    print("\nNext: python3 scripts/kms_plugins.py check, backend tests, dashboard build.")
    return 0


# ---------------------------------------------------------------- new

BACKEND_INIT = '''"""{name}: {description}"""

from ...core.plugin import Plugin, Status
from .routes import router
from .settings import settings
from .tools import TOOLS


def status() -> Status:
    if not settings().token:
        return Status("needs_setup", "Set {prefix}TOKEN")
    return Status("ready")


plugin = Plugin(
    id="{id}",
    name="{name}",
    description="{description}",
    router=router,              # mounted at /api/{id}/
    tools=TOOLS,
    requires={requires},
    status=status,
    # Filing rules for the brain and the capture box, e.g.
    # guidance=["Bird sightings: {id}_add."],
)
'''

BACKEND_SETTINGS = '''"""Settings for the {name} plugin, read from {prefix}* in .env (WORK_{prefix}* in a Work space)."""

from pydantic_settings import BaseSettings, SettingsConfigDict

from ...core.spaces import per_space


class {cls}Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="{prefix}", extra="ignore")

    token: str = ""


settings = per_space({cls}Settings)  # each space (Personal, Work...) has its own copy

# Plain-word help for the Settings tab: a name, what it does and when to change it, an example,
# and where to get it (docs/plugins.md, "Settings").
EXPLAIN = {{
    "token": {{
        "label": "{name} key",
        "what": "Lets Noggin read and add to your {name} account.",
        "get": "In {name}, open Settings and look for API or Integrations.",
    }},
}}
'''

BACKEND_ROUTES = '''from fastapi import APIRouter

from ...core.errors import ConnectorError
from .settings import settings

router = APIRouter()


@router.get("/items")
async def items():
    if not settings().token:
        raise ConnectorError("{name} is not set up: set {prefix}TOKEN")
    return []
'''

BACKEND_TOOLS = '''from ...core.plugin import ToolSpec, obj_schema


async def _list(a):
    return []


TOOLS = [
    ToolSpec("{id}_list", "List {name} items.", obj_schema({{}}), _list),
]
'''

TEST = '''from fastapi.testclient import TestClient

from app.main import app
from app.plugins.{id} import plugin  # noqa: F401  (this file is skipped if the plugin is removed)


def test_{id}_is_listed():
    with TestClient(app) as c:
        assert "{id}" in {{p["id"] for p in c.get("/api/plugins").json()}}
'''

DASH_INDEX = '''import Panel from "./Panel.jsx";

// Matches the backend plugin with id "{id}" (backend/app/plugins/{id}).
export default {{
  id: "{id}", label: "{name}", order: 50, Panel,
  examples: [],
}};
'''

DASH_PANEL = '''import {{ useEffect, useState }} from "react";
import {{ api }} from "../../core/api.js";

export default function Panel({{ version }}) {{
  const [items, setItems] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {{
    api("/api/{id}/items").then(setItems).catch((e) => setError(e.message));
  }}, [version]);

  if (error) return <p className="muted">{{error}}</p>;
  if (!items) return <p className="muted">Loading…</p>;
  return (
    <div>
      <h2>{name}</h2>
      {{items.length === 0 ? <p className="muted">Nothing yet.</p> : null}}
    </div>
  );
}}
'''


EXTRA_README = '''# {name}

{description}

An extra plugin for Noggin. To install it, put this folder at `extra-plugins/{id}/` in your Noggin
checkout (for example `git clone <this repo> extra-plugins/{id}`), then rebuild:
`docker compose up -d --build`.

## Settings

Add these to your Noggin `.env`, or set them on the dashboard's Settings tab:

```
{prefix}TOKEN=
```

## Layout

- `__init__.py`, `settings.py`, `routes.py`, `tools.py`: the backend plugin (`app.plugins.{id}`)
- `dashboard/`: the dashboard tab; it imports the app's helpers as `@kms/core/api.js`
- `tests/`: run with `cd backend && pytest -p tests.conftest ../extra-plugins/{id}/tests`
- `requirements.txt`: extra Python packages, installed when the backend starts
'''


def cmd_new(args) -> int:
    pid = args.id
    if not ID_RE.match(pid):
        print("The id must be lowercase letters, digits and _ (it is also the URL prefix and folder name).")
        return 1
    infos = scan_all()
    if pid in infos or (DASHBOARD / pid).exists() or (EXTRA / pid).exists():
        print(f"{pid} already exists.")
        return 1
    for r in args.requires:
        if r not in infos:
            print(f"requires {r!r}, which isn't installed.")
            return 1
    name = args.name or pid.replace("_", " ").title()
    v = dict(id=pid, name=name, description=args.description or f"{name} for Noggin.",
             prefix=pid.upper() + "_", cls="".join(w.title() for w in pid.split("_")),
             requires=repr(args.requires))
    b = EXTRA / pid if args.extra else BACKEND / pid
    b.mkdir(parents=True)
    (b / "__init__.py").write_text(BACKEND_INIT.format(**v))
    (b / "settings.py").write_text(BACKEND_SETTINGS.format(**v))
    (b / "routes.py").write_text(BACKEND_ROUTES.format(**v))
    (b / "tools.py").write_text(BACKEND_TOOLS.format(**v))
    tests = b / "tests" if args.extra else TESTS
    tests.mkdir(exist_ok=True)
    (tests / f"test_{pid}.py").write_text(TEST.format(**v))
    made = [b] if args.extra else [b, TESTS / f"test_{pid}.py"]
    if not args.no_ui:
        d = b / "dashboard" if args.extra else DASHBOARD / pid
        d.mkdir()
        index = DASH_INDEX.format(**v)
        panel = DASH_PANEL.format(**v)
        if args.extra:
            index = index.replace(f"(backend/app/plugins/{pid})", f"(extra-plugins/{pid})")
            panel = panel.replace('"../../core/api.js"', '"@kms/core/api.js"')
        (d / "index.js").write_text(index)
        (d / "Panel.jsx").write_text(panel)
        if not args.extra:
            made.append(d)
    if args.extra:
        (b / "README.md").write_text(EXTRA_README.format(**v))
        (b / "requirements.txt").write_text("# Python packages this plugin needs beyond the Noggin backend's own, one per line.\n")
        manifest = {"id": pid, "name": name, "version": "0.1.0", "kms": plugin_api(), "description": v["description"],
                    "author": "", "homepage": "", "license": "MIT"}
        (b / MANIFEST).write_text(json.dumps(manifest, indent=2) + "\n")
        print(f"Created extra-plugins/{pid}/ (backend, {'dashboard tab, ' if not args.no_ui else ''}test, README, "
              f"requirements.txt, {MANIFEST}).")
        print(f"\nNext: fill in routes and tools, then run check and "
              f"`cd backend && pytest -p tests.conftest ../extra-plugins/{pid}/tests`. "
              "Share the folder as its own git repository.")
        return 0
    if ENV_EXAMPLE.exists():
        text = ENV_EXAMPLE.read_text(encoding="utf-8").rstrip("\n")
        text += f"\n\n# --- {name} plugin --- [plugin: {pid}]\n# What this needs and where to get it.\n{v['prefix']}TOKEN=\n"
        ENV_EXAMPLE.write_text(re.sub(r"(# \()([\w,]*)(\)\.)",
                                      lambda m: f"{m.group(1)}{','.join(filter(None, [m.group(2), pid]))}{m.group(3)}",
                                      text, count=1), encoding="utf-8")
    print("Created:")
    for p in made:
        print(f"  {p.relative_to(ROOT)}")
    print(f"  .env.example: {v['prefix']}TOKEN block")
    print("\nNext: fill in client/routes/tools, add `guidance` if the brain should file things here, "
          "add a row per route to docs/api.md, a row to the plugin table in docs/features.md, a section to docs/setup.md wrapped in "
          f"<!-- plugin: {pid} --> ... <!-- /plugin: {pid} -->, and a CHANGELOG line. Then run check and the tests.")
    return 0


# ---------------------------------------------------------------- install

def _run_tests(pid: str) -> int | None:
    """Run an extra plugin's tests with the backend's pytest. None when there's nothing to run."""
    tests = EXTRA / pid / "tests"
    if not tests.is_dir() or not any(tests.glob("test_*.py")):
        return None
    backend = ROOT / "backend"
    cmd = [sys.executable, "-m", "pytest", "-q", "-p", "tests.conftest", str(tests)]
    env = {**os.environ, "EXTRA_PLUGINS_DIR": str(EXTRA)}
    try:
        return subprocess.run(cmd, cwd=backend, env=env).returncode
    except OSError:
        return None


def cmd_install(args) -> int:
    src = args.source
    local = Path(src).expanduser()
    with tempfile.TemporaryDirectory(prefix="kms-plugin-") as tmp:
        work = Path(tmp) / "plugin"
        if local.is_dir():
            shutil.copytree(local, work, ignore=shutil.ignore_patterns("__pycache__", "node_modules"))
        else:
            if not shutil.which("git"):
                print("Installing from a URL needs git. Install git, or clone it yourself and pass the folder.")
                return 1
            cmd = ["git", "clone", "--depth", "1", *(["--branch", args.ref] if args.ref else []), src, str(work)]
            if subprocess.run(cmd).returncode != 0:
                print(f"Couldn't clone {src}.")
                return 1
        if not (work / "__init__.py").exists():
            print(f"{src} has no __init__.py at its top, so it isn't a Noggin plugin (see docs/plugins.md, \"Extra plugins\").")
            return 1
        data, problems = read_manifest(work)
        if data is None and not problems:
            print(f"{src} has no {MANIFEST}, so it can't be checked. If you trust it, clone it yourself:\n"
                  f"  git clone {src} extra-plugins/<id>")
            return 1
        pid = data.get("id") if data else None
        problems = [p for p in problems if "but the folder is" not in p]  # the temp folder has another name
        if problems:
            for p in problems:
                print(f"error: {p}")
            return 1
        if (BACKEND / pid).exists():
            print(f"{pid} is the id of a built-in plugin; the plugin needs another id.")
            return 1
        target = EXTRA / pid
        if target.exists() and not args.replace:
            print(f"extra-plugins/{pid} already exists. Add --replace to install this version over it.")
            return 1
        print(f"{data['name']} {data['version']} ({pid})" + (f" by {data['author']}" if data.get("author") else ""))
        if data.get("description"):
            print(f"  {data['description']}")
        print("  A plugin runs with full access to your Noggin and its data. Install only code you trust.")
        if not args.yes:
            print("\nAdd --yes to install it.")
            return 0
        EXTRA.mkdir(exist_ok=True)
        old = None
        if target.exists():
            old = Path(tmp) / "old"
            shutil.move(str(target), old)
        shutil.move(str(work), target)
        info = scan(pid)
        failed = [*info.problems] + ([f"Plugin(id=...) is {info.declared_id!r}"] if info.declared_id != pid else [])
        if not failed and not args.no_tests:
            code = _run_tests(pid)
            if code is None:
                print("No tests to run (or pytest isn't installed here).")
            elif code != 0:
                failed.append("its tests failed (add --no-tests to install it anyway)")
        if failed:
            shutil.rmtree(target)
            if old:
                shutil.move(str(old), target)
            for f in failed:
                print(f"error: {f}")
            print(f"Not installed{'; the version you had is back' if old else ''}.")
            return 1
    print(f"\nInstalled extra-plugins/{pid}/.")
    print("Next: `docker compose up -d --build` to load it, then turn it on in the dashboard's Plugins tab "
          "if PLUGINS doesn't load every plugin. Its settings show in the Settings tab.")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="installed plugins, dependencies, settings and tools").set_defaults(fn=cmd_list)
    sub.add_parser("check", help="check the rules that keep plugins removable").set_defaults(fn=cmd_check)
    rm = sub.add_parser("remove", help="remove plugins and their docs, settings and tests")
    rm.add_argument("ids", nargs="+")
    rm.add_argument("--cascade", action="store_true", help="also remove plugins that require these")
    rm.add_argument("--yes", action="store_true", help="do it (without this, only print the plan)")
    rm.set_defaults(fn=cmd_remove)
    nw = sub.add_parser("new", help="scaffold a new plugin (backend, dashboard tab, test, .env.example block)")
    nw.add_argument("id")
    nw.add_argument("--name")
    nw.add_argument("--description")
    nw.add_argument("--requires", nargs="*", default=[])
    nw.add_argument("--no-ui", action="store_true", help="no dashboard tab")
    nw.add_argument("--extra", action="store_true",
                    help="make it in extra-plugins/<id>/, to keep or share outside this repo's code")
    nw.set_defaults(fn=cmd_new)
    ins = sub.add_parser("install", help="install an extra plugin from a git URL or a folder, after checking it")
    ins.add_argument("source", help="git URL (or a local folder) whose top holds the plugin and its kms-plugin.json")
    ins.add_argument("--ref", help="branch or tag to install")
    ins.add_argument("--replace", action="store_true", help="install over an extra plugin with the same id")
    ins.add_argument("--no-tests", action="store_true", help="don't run its tests first")
    ins.add_argument("--yes", action="store_true", help="do it (without this, only show what it is)")
    ins.set_defaults(fn=cmd_install)
    args = ap.parse_args()
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
