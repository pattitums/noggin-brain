"""The dashboard's Settings tab: every setting of the core and of each loaded plugin, read
from their settings classes, and changes saved as overrides (core/overrides.py) that win
over .env.

A plugin needs nothing extra: its settings.py classes are found, each field becomes a row,
and the comment beside or above a field becomes its help text. A field can say more with
pydantic's Field(json_schema_extra=...): {"env_only": True} keeps it out of the page and
{"restart": True} marks it as needing a restart.

Plain-word help: a settings module can hold EXPLAIN, a dict from field name (or the full
env name) to {"label", "what", "example", "get"}: a plain name for the setting, what it does
and when you'd change it, an example value, and where to get it (for keys and ids). The page
shows these to people who have never seen a .env file; Field(json_schema_extra={"explain":
{...}}) works too. Settings without it fall back to the comment.

Changing settings needs API_TOKEN: without it, anyone who can open the dashboard could
point the brain at another server. Secrets (tokens, keys, passwords) are never sent back,
only whether they are set."""

import asyncio
from datetime import datetime, timezone
import importlib
import inspect
import io
import logging
import os
import re
import signal
import sys
import tokenize
from typing import Literal, get_args, get_origin

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from pydantic_settings import BaseSettings

from . import overrides
from .config import Settings, get_settings
from .plugin import listing, load_plugins, with_split

log = logging.getLogger("kms.settings")
router = APIRouter(prefix="/api/settings", tags=["settings"])

SECRET = re.compile(r"(^|_)(token|key|secret|password)$")

# Core settings that stay in .env: the page itself depends on them.
CORE_ENV_ONLY = {"data_dir", "api_token", "allow_no_password",
                 "cf_access_team_domain", "cf_access_aud"}  # the tunnel's sign-in check can't be loosened from the page
# Core settings read once when the backend starts.
CORE_RESTART = {"plugins", "scheduler", "spaces", "space_name", "memory_suggest"}
EFFORTS = ["low", "medium", "high", "xhigh", "max"]
CURRENCIES = ("USD EUR GBP JPY CNY PHP SGD HKD AUD NZD CAD CHF SEK NOK DKK PLN CZK HUF INR IDR MYR THB VND KRW TWD "
              "AED SAR ILS TRY ZAR NGN KES EGP BRL MXN ARS CLP COP PEN").split()
LOCALES = ("en-US en-GB en-AU en-CA en-IN en-PH en-SG en-NZ en-IE fil-PH de-DE de-AT de-CH fr-FR fr-CA es-ES es-MX "
           "pt-BR pt-PT it-IT nl-NL sv-SE nb-NO da-DK fi-FI pl-PL cs-CZ ja-JP ko-KR zh-CN zh-TW id-ID ms-MY th-TH "
           "vi-VN tr-TR ar-AE he-IL hi-IN").split()


def _timezones() -> list[str]:
    from zoneinfo import available_timezones
    return sorted(z for z in available_timezones() if "/" in z and not z.startswith(("Etc/", "SystemV/", "posix/", "right/"))) + ["UTC"]


# Core settings with a list to pick from (you can still type your own unless it must be one of them).
CORE_CHOICES = {
    "timezone": (_timezones, True),
    "currency": (lambda: CURRENCIES, False),
    "locale": (lambda: LOCALES, False),
    "llm_provider": (lambda: ["anthropic", "openai_compat"], True),
    "llm_model": (lambda: CLAUDE_MODELS, False),
    "llm_effort": (lambda: EFFORTS, True),
    "llm_local_provider": (lambda: ["ollama", "anthropic", "openai_compat"], True),
    "llm_local_effort": (lambda: EFFORTS, True),
    "llm_middle_effort": (lambda: EFFORTS, True),
    "embed_provider": (lambda: ["ollama", "openai_compat"], True),
}
CLAUDE_MODELS = ["claude-opus-5-6", "claude-sonnet-5-6", "claude-haiku-5-5", "claude-fable-5-2", "claude-opus-5-5", "claude-sonnet-5-5"]


async def _ollama_models() -> list[str]:
    import httpx
    s = get_settings()
    url = (s.llm_local_url or "").rstrip("/")
    if not url:
        return []
    async with httpx.AsyncClient(timeout=5) as c:
        r = await c.get(f"{url}/api/tags")
        r.raise_for_status()
        return sorted(m["name"] for m in r.json().get("models", []))


async def _claude_models() -> list[str]:
    """The models this API key can use, newest first; the known ones when the API can't be asked."""
    import httpx
    key = get_settings().anthropic_api_key
    if not key:
        return CLAUDE_MODELS
    async with httpx.AsyncClient(timeout=5) as c:
        r = await c.get("https://api.anthropic.com/v1/models", params={"limit": 100},
                        headers={"x-api-key": key, "anthropic-version": "2023-06-01"})
        r.raise_for_status()
        return [m["id"] for m in r.json().get("data", [])] or CLAUDE_MODELS


async def _local_models() -> list[str]:
    s = get_settings()
    if s.llm_local_provider == "anthropic":
        return await _claude_models()
    return await _ollama_models() if s.llm_local_provider == "ollama" else []


async def _embed_models() -> list[str]:
    return await _ollama_models() if get_settings().embed_provider == "ollama" else []


# Core settings whose list is fetched when you open it.
CORE_LIVE = {"LLM_MODEL": _claude_models, "LLM_LOCAL_MODEL": _local_models, "EMBED_MODEL": _embed_models}
# Help for core settings that have no comment in config.py.
CORE_HELP = {
    "TIMEZONE": "Your time zone as an IANA name, e.g. Europe/Berlin. Schedules and \"today\" use it.",
    "LLM_MODEL": "The frontier model, e.g. claude-opus-5-6.",
}
CORE_SECTIONS = [
    ("brain", "Brain", ("llm_", "brain_", "anthropic_", "openai_compat_")),
    ("search", "Search by meaning", ("embed_",)),
    ("memory", "Memory suggestions", ("memory_",)),
    ("mcp", "Claude apps (MCP)", ("mcp_",)),
]

# Settings that belong to Docker Compose or to other containers, so the backend can't change them.
COMPOSE_ONLY = [
    {"keys": "API_TOKEN", "help": "The password for the dashboard and this page. The setup guide can set it with the setup code from the backend's log."},
    {"keys": "DASHBOARD_PORT, BACKEND_PORT, BIND_ADDRESS", "help": "The numbers (ports) you add to the address to open the dashboard and backend, and who may reach them. Change DASHBOARD_PORT when 8080 is taken, e.g. 8090."},
    {"keys": "BACKUP_PATH", "help": "The folder on your computer where daily backups are saved, e.g. ./backups or an external drive."},
    {"keys": "COMPOSE_PROFILES", "help": "Extra containers to run, and their own settings (such as a tunnel token)."},
    {"keys": "docker-compose.override.yml", "help": "Notes folders and other folders mounted into the backend."},
]
COMPOSE_NOTE = "Change these in .env (or docker-compose.override.yml), then run docker compose up -d."


# --- reading the settings classes ---

def _comments(cls: type) -> dict[str, tuple[str, str]]:
    """Help text for each field: (the comment beside it, the comment lines just above it)."""
    try:
        src = inspect.getsource(cls)
    except (OSError, TypeError):
        return {}
    notes: dict[int, str] = {}
    try:
        for tok in tokenize.generate_tokens(io.StringIO(src).readline):
            if tok.type == tokenize.COMMENT:
                notes[tok.start[0]] = tok.string.lstrip("#").strip()
    except (tokenize.TokenError, IndentationError):
        return {}
    out: dict[str, tuple[str, str]] = {}
    above: list[str] = []
    for n, line in enumerate(src.splitlines()[1:], start=2):
        text = line.strip()
        if not text:
            above = []
        elif text.startswith("#"):
            note = notes.get(n, "")
            # "# --- Brain ---" is a section heading, not help for the next field.
            above = [] if note.startswith("---") else [*above, note]
        else:
            m = re.match(r"(\w+)\s*:", text)
            if m and not text.startswith(("def ", "@", "model_config")):
                out[m.group(1)] = (notes.get(n, ""), " ".join(above))
            above = []
    return out


def _clean(help_text: str, env: str) -> str:
    """Drop a leading 'TODOIST_TOKEN:' (the name is shown already)."""
    return re.sub(rf"^{re.escape(env)}\b[:,]?\s*", "", help_text, flags=re.I).strip()


def _kind(annotation) -> str:
    return {bool: "bool", int: "int", float: "float"}.get(annotation, "text")


def _dotenv() -> dict[str, str]:
    try:
        from dotenv import dotenv_values
        return {k.upper(): v for k, v in dotenv_values(".env").items() if v is not None}
    except Exception:
        return {}


EXPLAIN_KEYS = ("label", "what", "example", "get")


def _explain_table(cls: type) -> dict:
    """The EXPLAIN dict in the module that defines a settings class, if it has one."""
    table = getattr(sys.modules.get(cls.__module__), "EXPLAIN", None)
    return table if isinstance(table, dict) else {}


def _explain(raw) -> dict[str, str]:
    if isinstance(raw, str):
        raw = {"what": raw}
    if not isinstance(raw, dict):
        return {k: "" for k in EXPLAIN_KEYS}
    return {k: str(raw.get(k) or "").strip() for k in EXPLAIN_KEYS}


def _fields(cls: type[BaseSettings], env_only: set[str] = frozenset(), restart: set[str] = frozenset()) -> list[dict]:
    prefix = (cls.model_config.get("env_prefix") or "").upper()
    helps = _comments(cls)
    table = _explain_table(cls)
    out = []
    for name, f in cls.model_fields.items():
        extra = f.json_schema_extra if isinstance(f.json_schema_extra, dict) else {}
        if name in env_only or extra.get("env_only"):
            continue
        env = f"{prefix}{name}".upper()
        default = f.get_default(call_default_factory=True)
        beside, above = helps.get(name, ("", ""))
        # "# CAPACITIES_SPACE_ID" beside a field says nothing once the name is dropped: use the lines above.
        help_text = f.description or _clean(beside, env) or _clean(above, env) or CORE_HELP.get(env, "")
        secret = bool(SECRET.search(name))
        kind = _kind(f.annotation)
        plain = _explain(extra.get("explain") or table.get(env) or table.get(name))
        choices, strict = None, False
        if extra.get("choices"):
            choices, strict = list(extra["choices"]), bool(extra.get("strict", True))
        elif get_origin(f.annotation) is Literal:
            choices, strict = [str(a) for a in get_args(f.annotation)], True
        elif cls is Settings and name in CORE_CHOICES:
            make, strict = CORE_CHOICES[name]
            choices = list(make())
        out.append({
            "key": env, "name": name, "type": kind,
            "choices": choices, "strict": strict, "live": False,
            "keywords": str(extra.get("keywords", "")),
            "help": help_text,
            # Plain words for people new to this: a name, what it does, an example, where to get it.
            **plain,
            "how": extra.get("how") or _how(name, kind, secret, help_text),
            "secret": secret,
            # Shown here, but left out of exports unless secrets are included (private feed links).
            "private": secret or bool(extra.get("private")),
            # Scheduled times (at, sync_at) are read when the backend starts.
            "restart": name in restart or name == "at" or name.endswith("_at") or bool(extra.get("restart")),
            "default": None if default is None or SECRET.search(name) else _text(default),
        })
    return out


def _how(name: str, kind: str, secret: bool, help_text: str) -> str:
    """How to fill a setting in, for its tooltip, when the settings class doesn't say (Field "how")."""
    if secret:
        return "Paste it and save. It's kept on the server and never shown again: Clear removes it, Use .env goes back to .env."
    if kind == "bool":
        return "Pick On or Off."
    if kind == "int":
        return "Type a whole number."
    if kind == "float":
        return "Type a number. Decimals are fine."
    if name == "at" or name.endswith("_at"):
        return "A time of day in 24-hour form, such as 07:30, in your time zone."
    low = help_text.lower()
    if "=" in help_text and ("," in help_text or "pairs" in low):
        return "A list of Name=value pairs, separated by commas, with no spaces needed around them."
    if "comma-separated" in low or "comma separated" in low:
        return "Several values separated by commas, such as a,b,c."
    return "Type the value. Leave it empty to use the default."


def _text(v) -> str:
    return ("true" if v else "false") if isinstance(v, bool) else str(v)


def _plugin_classes(plugin) -> list[type[BaseSettings]]:
    """The settings classes in a plugin's settings.py (by convention: one per plugin)."""
    pkg = next((n for n, m in list(sys.modules.items())
                if n.startswith("app.plugins.") and n.count(".") == 2 and getattr(m, "plugin", None) is plugin), None)
    if not pkg:
        return []
    try:
        mod = importlib.import_module(f"{pkg}.settings")
    except ImportError:
        return []
    return [c for c in vars(mod).values()
            if inspect.isclass(c) and issubclass(c, BaseSettings) and c is not BaseSettings and c.__module__ == mod.__name__]


# --- spaces (core/spaces.py, when this install has it) ---

def _spaces():
    try:
        return importlib.import_module("app.core.spaces")
    except ImportError:
        return None


def _space_list() -> tuple[list[dict], str]:
    sp = _spaces()
    if not sp:
        return [{"id": "main", "name": "Main"}], "main"
    return [{"id": i, "name": sp.name(i)} for i in sp.ids()], sp.MAIN


def _space_prefix(space: str, main: str) -> str:
    return "" if space == main else f"{space.upper()}_"


# --- the page ---

def groups(space: str) -> list[dict]:
    spaces, main = _space_list()
    if space not in {s["id"] for s in spaces}:
        raise HTTPException(404, f"No space called {space}")
    out: list[dict] = []
    if space == main:
        core = _fields(Settings, CORE_ENV_ONLY, CORE_RESTART)
        general = {"id": "core", "name": "General", "plugin": False, "fields": []}
        sections = {sid: {"id": sid, "name": label, "plugin": False, "fields": []} for sid, label, _ in CORE_SECTIONS}
        for f in core:
            sid = next((sid for sid, _, prefixes in CORE_SECTIONS if f["name"].startswith(prefixes)), None)
            (sections[sid] if sid else general)["fields"].append(f)
        out += [general, *sections.values()]
    sp = _spaces()
    shown = sp.space_plugins(space) if sp and hasattr(sp, "space_plugins") else None
    shown = with_split(shown, load_plugins()) if shown is not None else None
    for p in load_plugins().values():
        if shown is not None and p.id not in shown:
            continue
        fields = [f for cls in _plugin_classes(p) for f in _fields(cls)]
        if fields:
            out.append({"id": p.id, "name": p.name, "plugin": True, "fields": fields})
    live = {k for p in load_plugins().values() for k in p.setting_choices} | set(CORE_LIVE)
    for g in out:
        for f in g["fields"]:
            f["live"] = f["key"] in live
    _fill(out, _space_prefix(space, main))
    return out


def _fill(out: list[dict], prefix: str) -> None:
    """Current value and where it comes from: this page, .env or the default."""
    saved = overrides.load()
    file_env = _dotenv()
    for g in out:
        for f in g["fields"]:
            key = prefix + f["key"]
            value, source, env = _effective(key, f, saved, file_env)
            f["env_key"] = key
            f["source"] = source
            f["env_value"] = None if f["secret"] else env
            if f["secret"]:
                f["is_set"] = bool(value)
                f["value"] = None
            else:
                f["value"] = value


def _effective(key: str, f: dict, saved: dict[str, str], file_env: dict[str, str]) -> tuple[str | None, str, str | None]:
    """(value in use, where it comes from: page/env/default, what .env says)."""
    env = overrides.base(key)
    if env is None:
        env = file_env.get(key)
    if key in saved:
        return saved[key], "page", env
    if env is not None:
        return env, "env", env
    return f["default"], "default", env


def _set_values(space: str) -> dict[str, tuple[dict, str]]:
    """Settings of a space that are set (in this tab or .env), by name without the space prefix:
    {key: (field, value)}. Secrets included: this never leaves the server as is."""
    spaces, main = _space_list()
    prefix = _space_prefix(space, main)
    saved, file_env = overrides.load(), _dotenv()
    out = {}
    for g in groups(space):
        for f in g["fields"]:
            value, source, _ = _effective(prefix + f["key"], f, saved, file_env)
            if source != "default" and value not in (None, ""):
                out[f["key"]] = (f, value)
    return out


def _plugin_switches(space: str, main: str) -> list[dict] | None:
    """For a space other than the main one: each loaded plugin and whether it is on there
    (<SPACE>_PLUGINS). The main space's PLUGINS decides what loads at all, so it stays a setting."""
    sp = _spaces()
    if space == main or not sp or not hasattr(sp, "space_plugins"):
        return None
    on = sp.space_plugins(space)
    on = with_split(on, load_plugins()) if on is not None else None
    return [{"id": p.id, "name": p.name, "on": on is None or p.id in on} for p in load_plugins().values()]


def page(space: str | None = None) -> dict:
    spaces, main = _space_list()
    space = space or main
    editable = bool(get_settings().api_token)
    return {
        "editable": editable,
        "locked_reason": "" if editable else
        "Set a password to change settings here: open the setup guide and type the setup code from the backend's log, "
        "or set API_TOKEN in .env. Without one, anyone who can open the dashboard could change them.",
        "spaces": spaces, "space": space, "main_space": main,
        "plugins": _plugin_switches(space, main),
        "groups": groups(space),
        "compose_only": COMPOSE_ONLY, "compose_note": COMPOSE_NOTE,
    }


def _check(f: dict, raw: str) -> str:
    raw = raw.strip()
    if f.get("choices") and f.get("strict") and raw and raw not in f["choices"]:
        raise HTTPException(422, f"{f['key']}: pick one of the list (you typed {raw})")
    if "\n" in raw or "\r" in raw:
        raise HTTPException(422, f"{f['key']}: one line only")
    if f["type"] == "bool":
        low = raw.lower()
        if low in ("true", "1", "yes", "on"):
            return "true"
        if low in ("false", "0", "no", "off"):
            return "false"
        raise HTTPException(422, f"{f['key']}: true or false")
    if f["type"] == "int":
        try:
            return str(int(raw))
        except ValueError:
            raise HTTPException(422, f"{f['key']}: a whole number") from None
    if f["type"] == "float":
        try:
            return str(float(raw))
        except ValueError:
            raise HTTPException(422, f"{f['key']}: a number") from None
    return raw


class Change(BaseModel):
    space: str | None = None
    values: dict[str, str | None]  # env name without the space prefix -> new value, or None for the .env value


def _require_token() -> None:
    if not get_settings().api_token:
        raise HTTPException(403, page()["locked_reason"])


@router.get("")
async def read(space: str | None = None):
    """Every setting with its value and source; secrets only say whether they are set."""
    return page(space)


@router.put("")
async def save(body: Change):
    """Save changes. A value of null goes back to .env (or the default)."""
    _require_token()
    spaces, main = _space_list()
    space = body.space or main
    known = {f["key"]: f for g in groups(space) for f in g["fields"]}
    prefix = _space_prefix(space, main)
    changes: dict[str, str | None] = {}
    restart = []
    for key, value in body.values.items():
        f = known.get(key.upper())
        if not f:
            raise HTTPException(422, f"{key} can't be changed here")
        changes[prefix + f["key"]] = None if value is None else _check(f, value)
        if f["restart"]:
            restart.append(f["key"])
    overrides.update(changes)
    log.info("settings changed from the dashboard: %s", ", ".join(sorted(changes)))  # names only, never values
    return {**page(space), "restart_needed": restart}


@router.get("/search")
async def search(q: str, space: str | None = None):
    """Settings that fit a question or a few words, best first, matched on names, plugin, help
    and keywords, with synonyms, and by meaning when search by meaning is on (core/settings_search.py)."""
    from . import settings_search
    spaces, main = _space_list()
    return await settings_search.search(q, groups(space or main))


@router.get("/choices")
async def choices(key: str, space: str | None = None):
    """Values to pick from for one setting, fetched now (Todoist projects, Ollama models...).
    An empty list, with the reason, when the source can't be reached; you can still type a value."""
    spaces_, main = _space_list()
    space = _space_or_404(space or main)
    key = key.upper()
    fetch = CORE_LIVE.get(key) or next((p.setting_choices[key] for p in load_plugins().values()
                                        if key in p.setting_choices), None)
    if not fetch:
        raise HTTPException(404, f"{key} has no list")
    sp = _spaces()
    try:
        if sp:
            with sp.use(space):
                got = await fetch()
        else:
            got = await fetch()
    except Exception as e:  # noqa: BLE001 - shown next to the box, typing still works
        return {"key": key, "choices": [], "error": f"Couldn't load the list: {type(e).__name__}"}
    return {"key": key, "choices": [str(c) for c in dict.fromkeys(got) if str(c)], "error": None}


@router.post("/restart")
async def restart():
    """Stop the backend so Docker starts it again (restart: unless-stopped) with every setting fresh."""
    _require_token()
    asyncio.get_running_loop().call_later(0.5, os.kill, os.getpid(), signal.SIGTERM)
    return {"restarting": True}


# --- copying between spaces, and to or from a file ---

def _space_or_404(space: str) -> str:
    spaces, _ = _space_list()
    if space not in {s["id"] for s in spaces}:
        raise HTTPException(404, f"No space called {space}")
    return space


@router.get("/copy")
async def copy_preview(source: str, target: str):
    """What can be copied from one space to another: every setting set in `source` that
    `target` also has, and whether `target` already has it (secrets never sent, only compared)."""
    _space_or_404(source), _space_or_404(target)
    if source == target:
        raise HTTPException(422, "Pick two different spaces")
    here, there = _set_values(source), _set_values(target)
    target_keys = {f["key"]: f for g in groups(target) for f in g["fields"]}
    _, main = _space_list()
    items = []
    for g in groups(source):
        for f in g["fields"]:
            got = here.get(f["key"])
            if not got or f["key"] not in target_keys:
                continue
            value = got[1]
            now = there.get(f["key"])
            items.append({
                "key": f["key"], "group": g["name"], "secret": f["secret"], "help": f["help"], "label": f["label"],
                "from_key": _space_prefix(source, main) + f["key"], "to_key": _space_prefix(target, main) + f["key"],
                "value": None if f["secret"] else value,
                "target": "same" if now and now[1] == value else "different" if now else "empty",
                "target_value": None if f["secret"] or not now else now[1],
            })
    return {"source": source, "target": target, "items": items}


class Copy(BaseModel):
    source: str
    target: str
    keys: list[str]  # names without the space prefix


@router.post("/copy")
async def copy(body: Copy):
    """Copy the chosen settings' values (secrets included) from one space to another,
    saved as this tab's values in the target space."""
    _require_token()
    _space_or_404(body.source), _space_or_404(body.target)
    if body.source == body.target:
        raise HTTPException(422, "Pick two different spaces")
    have = _set_values(body.source)
    target_keys = {f["key"] for g in groups(body.target) for f in g["fields"]}
    _, main = _space_list()
    prefix = _space_prefix(body.target, main)
    changes, skipped = {}, []
    for key in dict.fromkeys(k.upper() for k in body.keys):
        if key in have and key in target_keys:
            changes[prefix + key] = have[key][1]
        else:
            skipped.append(key)
    if changes:
        overrides.update(changes)
    log.info("settings copied from %s to %s: %s", body.source, body.target, ", ".join(sorted(changes)))  # names only
    restart = [k for k in changes if any(f["restart"] for g in groups(body.target) for f in g["fields"] if prefix + f["key"] == k)]
    return {"copied": [k.removeprefix(prefix) if prefix else k for k in changes], "skipped": skipped,
            "restart_needed": restart}


@router.get("/export")
async def export(space: str | None = None, secrets: bool = False):
    """A space's settings that are set (in this tab or .env), as a file to import into another
    space or install. Secrets only with secrets=true, which needs API_TOKEN."""
    spaces, main = _space_list()
    space = _space_or_404(space or main)
    if secrets:
        _require_token()
    values = {k: v for k, (f, v) in sorted(_set_values(space).items()) if secrets or not f.get("private")}
    return {
        "kms_settings": 1, "space": space,
        "space_name": next(s["name"] for s in spaces if s["id"] == space),
        "exported_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "secrets": secrets, "values": values,
    }


class Plugins(BaseModel):
    space: str
    on: list[str]  # plugin ids to show in the space


@router.put("/plugins")
async def set_plugins(body: Plugins):
    """Turn plugins on or off in a space other than the main one, saved as <SPACE>_PLUGINS.
    Works at once: a plugin turned off keeps its settings, it just isn't used there."""
    _require_token()
    _, main = _space_list()
    space = _space_or_404(body.space)
    if space == main:
        raise HTTPException(422, "Use PLUGINS for the main space")
    loaded = load_plugins()
    on = [p for p in loaded if p in set(body.on)]
    overrides.update({f"{space.upper()}_PLUGINS": listing(set(on), loaded)})
    log.info("plugins in %s: %s", space, ",".join(on))
    return page(space)
