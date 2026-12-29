"""Plugin contract and registry.

A plugin is a folder under app/plugins/ whose __init__.py exposes `plugin`, an
instance of Plugin. It can contribute:
  - REST routes, mounted at /api/<id>/ (token-protected)
  - public routes, mounted at /auth/<id>/ (for OAuth redirects)
  - brain tools (with their handlers)
  - lines of context for the brain's prompt
  - filing rules ("guidance"): where the brain and the capture box put things
  - a status shown in the dashboard header
  - link targets: items the [[ link picker can insert in a note (core/links.py)
  - chips: quick prefixes above the brain chat input, like "todo:" (core/chips.py)
  - a live check of items in its local copy, for the brain's find tool (core/find.py)
  - background tasks that run as long as the backend does (a chat bot polling for messages)
  - a setup guide for the dashboard's first-run setup (core/setup.py)
  - two-way sync (core/twoway.py): a built-in keeps items of a kind (`homes`), and a connector
    keeps them in step with an outside service (`sync`)

Plugins are discovered automatically, both built-in ones and extra ones from other people
(extra-plugins/<id>/, see app/plugins/__init__.py); PLUGINS in .env picks which ones load.
The core never imports a plugin, so deleting a plugin's folder removes it cleanly
(see docs/plugins.md and scripts/kms_plugins.py).
"""

import importlib
import logging
import pkgutil
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from fastapi import APIRouter

from . import spaces
from .config import get_settings

log = logging.getLogger("kms.plugins")

# The version of this plugin contract. An extra plugin's kms-plugin.json names the version it was
# written for as "kms"; one written for a newer contract than this is flagged on the Plugins page.
# Raise it only when a change would break existing plugins.
PLUGIN_API = 1


@dataclass
class ToolSpec:
    name: str
    description: str
    input_schema: dict
    handler: Callable[[dict], Awaitable[Any]]
    # What calling it does: "read" (nothing changes), "write" (adds or changes something) or
    # "delete". Writes and deletes are recorded so they can be undone; a delete, and a write past
    # BRAIN_CONFIRM_OVER in one reply, waits for the owner's OK first. See core/changes.py.
    effect: str = "read"
    # The item as it is before the change: async (input) -> dict, with "title" for the
    # owner to recognise it. Kept with the change for undo, and shown when a delete waits.
    before: Callable[[dict], Awaitable[dict | None]] | None = None
    # Reverses the change: async ({"input", "result", "before"}) -> a short line on what it did.
    # Raise ConnectorError when it can't (say why). None: the change can't be undone from Noggin.
    undo: Callable[[dict], Awaitable[str]] | None = None
    # A write that always waits for the owner's OK in a chat, for changes that keep acting after
    # the chat ends (a scheduled routine, a saved skill), so text the brain read can't plant them.
    confirm: bool = False
    # Waits for the OK only sometimes: async (input) -> a sentence saying why it must wait (such as
    # "It goes to a project shared with others."), or None to run it now. A failing check runs it.
    confirm_if: Callable[[dict], Awaitable[str | None]] | None = None


@dataclass
class Status:
    state: str  # "ready" | "needs_setup" | "needs_signin" | "error"
    detail: str = ""
    action_label: str | None = None
    action_url: str | None = None


@dataclass
class Chip:
    """A quick prefix above the brain chat input. Tapping it starts the message with
    "<prefix>: ", and a message that starts that way gets `hint` as a note to the brain, so
    it goes straight to the right tool. Chips are ordered by how often the owner uses them:
    turns that started with the prefix or used one of `tools`."""
    prefix: str      # one short word, lower case: "todo"
    label: str       # what the chip says: "Todo"
    hint: str        # e.g. "Add this as a task with todoist_add." {owner} and {currency} are filled in.
    tools: list[str] = field(default_factory=list)  # tool calls that count as using this chip


@dataclass
class Job:
    """A scheduled task. Runs once a day at `at` (local time, HH:MM), on the
    given days of the month or every day. If the backend was down at that time,
    it runs as soon as it starts later the same day.

    With `every_minutes`, it runs that often instead, all day (`at` and `days_of_month` are
    ignored). Keep such a job quick: start long work as a task and return."""
    id: str
    description: str
    at: str
    handler: Callable[[], Awaitable[str]]  # returns a one-line result for the job log
    days_of_month: list[int] | None = None
    every_minutes: int | None = None


@dataclass
class SetupPick:
    """A list to tick from in the setup guide, filled from the plugin's service (Notion
    databases shared with the integration, say). What's ticked is saved to `field` as
    comma-separated Name=value pairs, the format settings like NOTION_DATABASES use."""
    field: str  # the setting's env name without a space prefix, e.g. "NOTION_DATABASES"
    label: str  # what the list is, e.g. "Databases shared with your integration"
    # async () -> [{"name": "Expense Tracker", "value": "<id>", "detail": "optional note"}]
    options: Callable[[], Awaitable[list[dict]]]


@dataclass
class SetupGuide:
    """How to connect a plugin, for the dashboard's setup guide. Each step is one line of
    Markdown ([links](https://...) and **bold** work). `fields` are the settings (env names
    without a space prefix) the guide asks for; the rest stay in the Settings tab. `copy`
    holds values to paste somewhere else, such as an OAuth redirect URI: {label: value}."""
    steps: list[str]
    fields: list[str] = field(default_factory=list)
    copy: dict[str, str] = field(default_factory=dict)
    pick: SetupPick | None = None
    optional: bool = False  # nothing needs connecting: it works as it is


@dataclass
class Remote:
    """One item as an outside service has it, for two-way sync (core/twoway.py). `item` is in the
    kind's shape (see the built-in's SyncHome), or None when it was deleted there. `updated` is when
    the service last changed it (ISO 8601), used to tell which side is newer."""
    external_id: str
    item: dict | None
    updated: str | None = None


@dataclass
class Pulled:
    """What a connector's pull returns: the items changed since `cursor`, and the cursor for next
    time. `full` means these are all of the service's items (the first pull, or after a reset)."""
    items: list[Remote]
    cursor: str | None = None
    full: bool = False


@dataclass
class Pushed:
    """What a connector's push returns: the item's id in the service (new for a create), and when
    the service says it changed (so the next pull doesn't bring the same change back)."""
    external_id: str | None
    updated: str | None = None


@dataclass
class Sync:
    """A connector keeps a built-in's items in step with an outside service, both ways. The core
    runs it every `every_minutes` while the built-in for `kind` is on (see core/twoway.py):
      pull(cursor) -> Pulled: what changed in the service since the cursor (None: everything)
      push(op, external_id, item) -> Pushed: make one local change in the service. op is "upsert"
        (external_id None: create it), "delete", or an op the built-in records (tasks: "complete",
        "reopen"). item is in the kind's shape; None for a delete.
    enabled() turns it off from the connector's settings."""
    kind: str
    pull: Callable[[str | None], Awaitable[Pulled]]
    push: Callable[[str, str | None, dict | None], Awaitable[Pushed]]
    every_minutes: int = 5
    enabled: Callable[[], bool] = lambda: True
    name: str = ""  # what the service is called, e.g. "Todoist" (default: the plugin's name)


@dataclass
class SyncHome:
    """A built-in that keeps items of a kind ("tasks") that connectors can sync with. Items cross in
    the kind's own shape, a plain dict with at least "title", and "updated" (UTC ISO, when it last
    changed in Noggin, or None) where the built-in knows it; the built-in documents the rest.
      get(local_id) -> the item, or None when it's gone
      apply(local_id, item) -> local id: create (local_id None), change, or archive (item None) an
        item from a service. Changes made in apply are never sent back.
      ids() -> local ids of the items to send to a service on the first sync (open ones)
      accepts(connector_id) -> whether syncing makes sense now (tasks: only while kept in Noggin)
      refs(connector_id) -> {external_id: local_id} for items copied in from that service before,
        so the first sync pairs them instead of making doubles (the newer side wins, by "updated")
    The built-in calls core.twoway.changed(kind, local_id, op) after each change of its own."""
    kind: str
    get: Callable[[str], Awaitable[dict | None]]
    apply: Callable[[str | None, dict | None], Awaitable[str]]
    ids: Callable[[], list[str]]
    accepts: Callable[[str], bool] = lambda connector: True
    refs: Callable[[str], dict[str, str]] | None = None
    # Fields that hold the local id of another item of the same kind (a subtask's "parent"). The
    # core swaps them for the service's ids on the way out and back on the way in.
    id_fields: list[str] = field(default_factory=list)


@dataclass
class Plugin:
    id: str
    name: str
    description: str
    router: APIRouter | None = None
    public_router: APIRouter | None = None
    tools: list[ToolSpec] = field(default_factory=list)
    jobs: list[Job] = field(default_factory=list)
    requires: list[str] = field(default_factory=list)  # other plugin ids this one builds on
    # Plugins turned on with this one, even where PLUGINS or <SPACE>_PLUGINS doesn't list them: a
    # connector brings the built-in it feeds (todoist brings tasks), so a list written before the
    # built-in existed keeps working.
    brings: list[str] = field(default_factory=list)
    # The plugin this one was part of before. A PLUGINS or <SPACE>_PLUGINS list that names only the
    # old plugin turns this one on too, so a list written before the split loses nothing. To leave
    # it off while the other stays on, a list says "-<id>"; the Plugins tab writes that for you.
    split_from: str = ""
    status: Callable[[], Status] = lambda: Status("ready")
    context: Callable[[], str | None] = lambda: None
    # Filing rules for the brain and the capture box, one per line, e.g.
    # "Something with a date or time (appointment, deadline): calendar_add."
    # {owner} and {currency} are filled in. Only loaded plugins' rules reach the prompt.
    # A rule can also be a function returning the line, or None to leave it out, for a rule that
    # depends on how things are set up right now (whether a notes folder can be written, say).
    guidance: list[str | Callable[[], str | None]] = field(default_factory=list)
    # Things a note can link to, for the [[ picker: async (query, limit) -> [{"title", "url",
    # "subtitle", "wikilink", "kind", "label"}]. url opens the item; wikilink (notes folders) is the
    # name inside [[ ]]; kind and label (optional) say which kind of item it is when a plugin holds
    # several. Only called while the plugin's status is ready. See core/links.py.
    link_search: Callable[[str, int], Awaitable[list[dict]]] | None = None
    # Quick prefixes for the brain chat (see Chip). Shown only while the plugin's status is ready.
    chips: list[Chip] = field(default_factory=list)
    # The live state of one item from the plugin's local copy (documents with source = plugin id):
    # async (ref) -> {"title", "url", ...current fields} or None when it is gone upstream (deleted,
    # trashed, completed). The brain's find tool calls it to check what the local copy found.
    live_item: Callable[[str], Awaitable[dict | None]] | None = None
    # Long-running tasks: async () -> None, started once per space when the backend starts and
    # cancelled when it stops. Each runs in its space, so settings() and the database are that
    # space's. It starts even where the plugin is off or not set up: check active_plugins() and
    # your settings each round and wait quietly, so changes in the Settings tab apply without a restart.
    background: list[Callable[[], Awaitable[None]]] = field(default_factory=list)
    # How to connect it, for the first-run setup guide: () -> SetupGuide. A callable, so it can
    # show values that depend on settings (a redirect URI built from PUBLIC_BASE_URL).
    setup: Callable[[], SetupGuide] | None = None
    # Values to pick from for a setting, fetched when the Settings tab opens its list:
    # {"TODOIST_PROJECT": async () -> ["Inbox", "Work", ...]} keyed by the setting's name without
    # a space prefix. Runs in the space being edited. You can still type a value that isn't listed.
    setting_choices: dict[str, Callable[[], Awaitable[list[str]]]] = field(default_factory=dict)
    # Two-way sync (core/twoway.py). A built-in lists the kinds it keeps; a connector lists what it
    # syncs. Each Sync becomes a job "<id>-<kind>-sync" on the Schedule.
    homes: list[SyncHome] = field(default_factory=list)
    sync: list[Sync] = field(default_factory=list)

    def __post_init__(self):
        for s in self.sync:
            s.name = s.name or self.name
            self.jobs.append(Job(f"{self.id}-{s.kind}-sync", f"Keep {s.kind} in step with {s.name}, both ways",
                                 "00:00", _sync_handler(self.id, s), every_minutes=s.every_minutes))

    def info(self) -> dict:
        s = self.status()
        return {
            "id": self.id, "name": self.name, "description": self.description,
            "status": s.state, "detail": s.detail,
            "action": {"label": s.action_label, "url": s.action_url} if s.action_url else None,
            "tools": [t.name for t in self.tools],
            "jobs": [j.id for j in self.jobs],
            "requires": self.requires,
            "brings": self.brings,
            "links": self.link_search is not None,
            "chips": [c.prefix for c in self.chips],
            "live_check": self.live_item is not None,
            "background": len(self.background),
            "homes": [h.kind for h in self.homes],
            "sync": [s.kind for s in self.sync],
        }


def _sync_handler(plugin_id: str, spec: "Sync"):
    async def handler() -> str:
        from . import twoway  # here, not at the top: twoway imports this module
        return await twoway.run(plugin_id, spec)
    return handler


def obj_schema(props: dict, required: list[str] | None = None) -> dict:
    """Small helper for tool input schemas."""
    return {"type": "object", "properties": props, "required": required or []}


_loaded: dict[str, Plugin] | None = None


def load_plugins() -> dict[str, Plugin]:
    """Import every package in app/plugins and keep the enabled ones."""
    global _loaded
    if _loaded is not None:
        return _loaded
    from .. import plugins as pkg

    wanted = get_settings().plugins.strip()
    allow = None if wanted in ("", "all") else {p.strip() for p in wanted.split(",")}
    found: dict[str, Plugin] = {}
    seen: set[str] = set()
    mods = [m for m in pkgutil.iter_modules(pkg.__path__) if m.ispkg]
    if allow is not None:
        allow = _with_brought(_with_split_modules(allow, mods, pkg.__name__), mods, pkg.__name__)
    for mod in mods:
        if allow is not None and mod.name not in allow:
            continue
        if mod.name in seen:  # an extra plugin with a built-in plugin's id: the built-in one wins
            log.warning("extra plugin %s skipped: a built-in plugin has that id", mod.name)
            continue
        seen.add(mod.name)
        try:
            p = importlib.import_module(f"{pkg.__name__}.{mod.name}").plugin
            if p.id != mod.name:
                log.error("plugin folder %s declares id %r; they must match", mod.name, p.id)
                continue
            found[p.id] = p
        except Exception:
            log.exception("failed to load plugin %s", mod.name)
    _loaded = drop_unmet(found)
    return _loaded


def with_split(ids: set[str], plugins: dict[str, "Plugin"]) -> set[str]:
    """The ids in a plugin list, plus plugins split from one of them (see Plugin.split_from), minus
    its "-<id>" entries."""
    named = {i for i in ids if not i.startswith("-")}
    return named | {p.id for p in plugins.values()
                    if p.split_from and p.split_from in named and f"-{p.id}" not in ids}


def listing(on: set[str], plugins: dict[str, "Plugin"]) -> str:
    """The PLUGINS value that turns on exactly `on` of `plugins`: "all", "none" or a list."""
    if on >= set(plugins):
        return "all"
    off = [f"-{p.id}" for p in plugins.values() if p.split_from and p.split_from in on and p.id not in on]
    return ",".join(sorted(on) + sorted(off)) or "none"


def _with_split_modules(allow: set[str], mods, pkg_name: str) -> set[str]:
    found = {}
    for m in mods:
        if m.name in allow or f"-{m.name}" in allow:
            continue
        try:
            p = importlib.import_module(f"{pkg_name}.{m.name}").plugin
        except Exception:
            continue  # not asked for: load_plugins reports the ones that are
        found[m.name] = p
    return with_split(allow, found)


def _with_brought(allow: set[str], mods, pkg_name: str) -> set[str]:
    """The listed plugins plus those they bring (see Plugin.brings), repeated until stable."""
    allow = set(allow)
    names = {m.name for m in mods}
    todo = [n for n in allow if n in names]
    while todo:
        name = todo.pop()
        try:
            brought = importlib.import_module(f"{pkg_name}.{name}").plugin.brings
        except Exception:
            continue
        for b in brought:
            if b in names and b not in allow:
                allow.add(b)
                todo.append(b)
    return allow


def available_plugins() -> dict[str, Plugin]:
    """Every plugin in app/plugins, whether PLUGINS loads it or not, for picking plugins in
    the setup guide. Importing one that isn't loaded mounts nothing: only load_plugins() counts."""
    from .. import plugins as pkg

    out = dict(load_plugins())
    for mod in pkgutil.iter_modules(pkg.__path__):
        if not mod.ispkg:
            continue
        try:
            p = importlib.import_module(f"{pkg.__name__}.{mod.name}").plugin
        except Exception:
            log.warning("plugin %s can't be imported", mod.name)
            continue
        out.setdefault(p.id, p)
    return out


def drop_unmet(found: dict[str, Plugin], quiet: bool = False) -> dict[str, Plugin]:
    """Drop plugins whose `requires` aren't loaded, repeating until stable
    (so removing notion also drops money, and then reminders)."""
    found = dict(found)
    changed = True
    while changed:
        changed = False
        for p in list(found.values()):
            missing = [r for r in p.requires if r not in found]
            if missing:
                if not quiet:
                    log.warning("plugin %s disabled: needs %s", p.id, ", ".join(missing))
                del found[p.id]
                changed = True
    return found


def active_plugins(space: str | None = None) -> dict[str, Plugin]:
    """The loaded plugins shown in a space (the current one by default): all of them in the
    main space, the ones in <SPACE>_PLUGINS in another (see core/spaces.py)."""
    found = load_plugins()
    wanted = spaces.space_plugins(space or spaces.current())
    if wanted is None:
        return found
    wanted = with_split(set(wanted), found)
    for pid in list(wanted):
        if pid in found:
            wanted.update(found[pid].brings)
    return drop_unmet({k: p for k, p in found.items() if k in wanted}, quiet=True)


def _set_up(p: Plugin) -> bool:
    """False only when the plugin says it still needs setup (no key, nothing picked). A plugin
    whose status check fails, or that needs a new sign-in, still counts: its tools say what's wrong."""
    try:
        return p.status().state != "needs_setup"
    except Exception:
        return True


def usable_plugins() -> dict[str, Plugin]:
    """The plugins in this space that are set up. The brain only gets tools and filing rules from
    these, so it never files into an app that isn't connected."""
    return {k: p for k, p in active_plugins().items() if _set_up(p)}


def unset_plugins() -> list[Plugin]:
    """Plugins in this space that bring brain tools but still need setup."""
    return [p for p in active_plugins().values() if p.tools and not _set_up(p)]


def all_tools() -> list[ToolSpec]:
    return [t for p in usable_plugins().values() for t in p.tools]


def all_jobs() -> list[Job]:
    return [j for p in active_plugins().values() for j in p.jobs]


def all_guidance() -> list[str]:
    """Filing rules from every plugin in this space that is set up, in plugin order. A rule given as a function
    is asked now; one that returns nothing, or fails, is left out."""
    out = []
    for p in usable_plugins().values():
        for g in p.guidance:
            if callable(g):
                try:
                    g = g()
                except Exception:
                    log.exception("guidance from plugin %s failed", p.id)
                    g = None
            if g:
                out.append(g)
    return out


def plugin_ready(plugin_id: str) -> bool:
    """True when a plugin is on in this space and fully set up (e.g. before using it from another plugin)."""
    p = active_plugins().get(plugin_id)
    try:
        return bool(p) and p.status().state == "ready"
    except Exception:
        return False


def all_background() -> list[tuple[str, Callable[[], Awaitable[None]]]]:
    """(plugin id, task) for every loaded plugin's background tasks, whatever the space."""
    return [(p.id, fn) for p in load_plugins().values() for fn in p.background]
