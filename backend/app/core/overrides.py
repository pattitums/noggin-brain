"""Settings changed from the dashboard's Settings tab.

They are kept in DATA_DIR/settings.json as {"ENV_NAME": "value"} and win over .env: at start
they go into the process environment before any settings class reads it, and a save puts
them there at once and clears the cached settings so the next read sees the new value.
Removing one brings back what .env says. This module reads only os.environ, never the
settings classes, so config.py can apply it on import."""

import json
import os
import sys
from pathlib import Path

FILE = "settings.json"

# What the environment held for each overridden name before an override replaced it,
# so removing the override restores the .env value (None: it wasn't set).
_base: dict[str, str | None] = {}


def path() -> Path:
    return Path(os.environ.get("DATA_DIR", "/data")) / FILE


def load() -> dict[str, str]:
    try:
        data = json.loads(path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {str(k).upper(): str(v) for k, v in data.items()} if isinstance(data, dict) else {}


def _save(data: dict[str, str]) -> None:
    p = path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(dict(sorted(data.items())), indent=2), encoding="utf-8")
    os.chmod(tmp, 0o600)  # it can hold tokens
    tmp.replace(p)


def _put(key: str, value: str) -> None:
    if key not in _base:
        _base[key] = os.environ.get(key)
    os.environ[key] = value


def _drop(key: str) -> None:
    if key not in _base:
        return
    old = _base.pop(key)
    if old is None:
        os.environ.pop(key, None)
    else:
        os.environ[key] = old


def apply() -> None:
    """Put the saved overrides into the environment. Called once when config.py loads."""
    for key, value in load().items():
        _put(key, value)


def base(key: str) -> str | None:
    """What the environment (.env) says for `key`, ignoring any override."""
    return _base[key] if key in _base else os.environ.get(key)


def update(changes: dict[str, str | None]) -> dict[str, str]:
    """Set (str) or remove (None) overrides, save them and make them live."""
    data = load()
    for key, value in changes.items():
        key = key.upper()
        if value is None:
            data.pop(key, None)
            _drop(key)
        else:
            data[key] = value
            _put(key, value)
    _save(data)
    clear_caches()
    return data


def clear_caches() -> None:
    """Forget cached settings objects (core config, spaces, every plugin's settings.py)
    so the next read builds them from the environment again."""
    for name, mod in list(sys.modules.items()):
        if mod is None or not name.startswith("app."):
            continue
        if not (name.endswith(".settings") or name in ("app.core.config", "app.core.spaces")):
            continue
        for attr in list(vars(mod).values()):
            clear = getattr(attr, "cache_clear", None)
            if callable(clear):
                clear()
