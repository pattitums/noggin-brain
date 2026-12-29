"""Spaces: separate copies of the whole Noggin inside one install, such as Personal and Work.

Each space has its own database (memories, chats, activity, synced documents, sign-in
tokens, notifications), its own plugin settings and its own list of plugins. The first
space is the main one and uses .env as before. Others are listed in SPACES and read their
settings from the same .env with the space's id in front: WORK_EXAMPLE_TOKEN for Work.

The space of a request comes from the X-KMS-Space header (or ?space=), set by the
dashboard's space switcher. Code that runs outside a request (scheduled jobs, background
indexing) loops over every space with `use(space)`.

Plugins read their settings through `per_space(SettingsClass)`, which returns the current
space's copy. A space other than the main one starts from the plugin's defaults: it never
inherits the main space's tokens, so its data stays apart."""

import os
import re
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache
from typing import Callable, TypeVar

from .config import get_settings

MAIN = "personal"
HEADER = "x-kms-space"

_current: ContextVar[str] = ContextVar("kms_space", default=MAIN)


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.strip().lower()).strip("_")


@lru_cache
def _all() -> dict[str, str]:
    """{space id: display name}, the main space first."""
    s = get_settings()
    out = {MAIN: s.space_name.strip() or "Personal"}
    for name in s.spaces.split(","):
        sid = _slug(name)
        if sid and sid != MAIN and sid not in out:
            out[sid] = name.strip()
    return out


def ids() -> list[str]:
    return list(_all())


def name(space: str | None = None) -> str:
    return _all().get(space or current(), space or current())


def several() -> bool:
    """True when more than the main space is set up."""
    return len(_all()) > 1


def exists(space: str) -> bool:
    return space in _all()


def current() -> str:
    return _current.get()


def is_main(space: str | None = None) -> bool:
    return (space or current()) == MAIN


@contextmanager
def use(space: str):
    """Run the block as `space`: its database, settings and plugins."""
    token = _current.set(space if exists(space) else MAIN)
    try:
        yield
    finally:
        _current.reset(token)


def find(raw: str | None) -> str | None:
    """The id of a space named by id or display name, or None."""
    sid = _slug(raw or "")
    if not sid:
        return None
    if sid in _all():
        return sid
    return next((k for k, n in _all().items() if _slug(n) == sid), None)


def pick(raw: str | None) -> str:
    """The space a client asked for. Ids and names both work; unknown or empty means the main space."""
    return find(raw) or MAIN


# --- settings ---

def _env() -> dict[str, str]:
    """.env and the process environment (which wins), keys upper-cased."""
    out: dict[str, str] = {}
    try:
        from dotenv import dotenv_values
        out.update({k.upper(): v for k, v in dotenv_values(".env").items() if v is not None})
    except Exception:
        pass
    out.update({k.upper(): v for k, v in os.environ.items()})
    return out


def env_for(space: str, prefix: str) -> dict[str, str]:
    """Settings of `space` that start with `prefix`, e.g. WORK_EXAMPLE_TOKEN -> {"token": ...}
    for space "work" and prefix "EXAMPLE_". Field names come back lower-cased."""
    head = f"{space.upper()}_{prefix.upper()}"
    return {k[len(head):].lower(): v for k, v in _env().items() if k.startswith(head) and len(k) > len(head)}


def space_plugins(space: str) -> set[str] | None:
    """Plugins shown in a space (WORK_PLUGINS). None means every loaded plugin."""
    if is_main(space):
        return None
    raw = _env().get(f"{space.upper()}_PLUGINS", "").strip()
    if raw in ("", "all"):
        return None
    return {p.strip() for p in raw.split(",") if p.strip()}


T = TypeVar("T")


def _isolated(cls: type[T]) -> type[T]:
    """A copy of a settings class that reads only what it's given, not .env or the environment."""
    class Isolated(cls):  # type: ignore[misc, valid-type]
        @classmethod
        def settings_customise_sources(cls_, settings_cls, init_settings, **_sources):
            return (init_settings,)
    Isolated.__name__ = Isolated.__qualname__ = f"{cls.__name__}ForSpace"
    return Isolated


def per_space(cls: type[T], other_defaults: dict[str, str] | None = None) -> Callable[[], T]:
    """Settings for the current space. Use it in a plugin's settings.py:

        settings = per_space(ExampleSettings)

    The main space reads .env as before. Another space reads the same names with its id in
    front (WORK_EXAMPLE_TOKEN) and otherwise keeps the defaults. `other_defaults` changes a
    default for other spaces only; "{space}" in it becomes the space id, e.g.
    {"root": "/notes-{space}"} so Work doesn't show the main space's folders.
    The result has cache_clear(), like an lru_cache, for tests."""
    cache: dict[str, T] = {}
    prefix = cls.model_config.get("env_prefix", "") or ""

    def settings() -> T:
        sid = current()
        if sid not in cache:
            if is_main(sid):
                cache[sid] = cls()
            else:
                values = {k: v.replace("{space}", sid) for k, v in (other_defaults or {}).items()}
                fields = set(cls.model_fields)
                values.update({k: v for k, v in env_for(sid, prefix).items() if k in fields})
                cache[sid] = _isolated(cls)(**values)
        return cache[sid]

    settings.cache_clear = cache.clear  # type: ignore[attr-defined]
    return settings


def local(factory: Callable[[], T]) -> Callable[[], T]:
    """A value kept apart per space, for a plugin's in-memory caches:

        _projects = spaces.local(dict)   # then _projects()["id"] = ...

    The result has clear() to drop every space's copy."""
    store: dict[str, T] = {}

    def get() -> T:
        sid = current()
        if sid not in store:
            store[sid] = factory()
        return store[sid]

    get.clear = store.clear  # type: ignore[attr-defined]
    return get


def reset() -> None:
    """Forget the parsed space list (tests change SPACES)."""
    _all.cache_clear()


def info() -> list[dict]:
    return [{"id": sid, "name": n, "main": is_main(sid)} for sid, n in _all().items()]


class Middleware:
    """Sets the space of each request from the X-KMS-Space header or ?space=."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        raw = None
        for k, v in scope.get("headers") or []:
            if k.decode("latin-1").lower() == HEADER:
                raw = v.decode("latin-1")
                break
        if raw is None:
            from urllib.parse import parse_qs
            raw = (parse_qs((scope.get("query_string") or b"").decode("latin-1")).get("space") or [None])[0]
        with use(pick(raw)):
            await self.app(scope, receive, send)
