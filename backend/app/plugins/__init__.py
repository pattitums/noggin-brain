"""Built-in plugins live in this folder, one package each (see docs/plugins.md).

Plugins from other people live outside the repo's code, in extra-plugins/<id>/ at the
repo root (mounted at /extra-plugins in Docker), or in the folder EXTRA_PLUGINS_DIR names.
Adding that folder to this package's path makes each of them load, import and test exactly
like a built-in plugin: as app.plugins.<id>, with the same relative imports
(`from ...core.plugin import Plugin`). A built-in plugin wins over an extra one with the same id.
"""

import os
from pathlib import Path


def _extra_dir() -> Path:
    named = os.environ.get("EXTRA_PLUGINS_DIR", "").strip()
    # backend/app/plugins -> repo root (or / in the Docker image, where it is mounted).
    return Path(named) if named else Path(__file__).resolve().parents[3] / "extra-plugins"


EXTRA_DIR = _extra_dir()
if EXTRA_DIR.is_dir():
    __path__.append(str(EXTRA_DIR))  # noqa: F821 (set by the import system for packages)
