import os
import re
import tempfile
from pathlib import Path

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
os.environ.setdefault("SCHEDULER", "false")  # tests run jobs explicitly
# Money fixtures are in pesos; this also checks that CURRENCY drives formatting.
os.environ.setdefault("CURRENCY", "PHP")
os.environ.setdefault("TIMEZONE", "Asia/Manila")
# Tests never download the built-in embedding model; test_semantic.py swaps in a fake one.
os.environ.setdefault("EMBED_BUILTIN", "false")
# Most tests call the API with no password; test_security.py checks the locked default.
os.environ.setdefault("ALLOW_NO_PASSWORD", "true")


# A test file that imports a plugin which isn't in app/plugins/ any more (because the
# owner removed it) is skipped instead of failing, so removing a plugin never breaks
# the suite. Name plugin tests test_<plugin id>*.py and keep core tests free of plugin imports.
PLUGINS_DIR = Path(__file__).resolve().parent.parent / "app" / "plugins"
PLUGIN_IMPORT = re.compile(r"^\s*(?:from|import)\s+app\.plugins\.(\w+)", re.M)


# Extra plugins (extra-plugins/<id>/, see app/plugins/__init__.py) keep their tests in
# extra-plugins/<id>/tests/; run them with `pytest -p tests.conftest ../extra-plugins/<id>/tests`.
# pytest imports a test's parent package under its folder name, so point that name at the
# same module the backend loads (app.plugins.<id>), where relative imports work.
def _alias_extra_plugins():
    import importlib
    import sys

    import app.plugins as pkg

    if not pkg.EXTRA_DIR.is_dir():
        return
    for d in pkg.EXTRA_DIR.iterdir():
        if (d / "__init__.py").exists() and not (PLUGINS_DIR / d.name).exists() and d.name not in sys.modules:
            try:
                sys.modules[d.name] = importlib.import_module(f"app.plugins.{d.name}")
            except Exception:  # a broken plugin shows up as a test error, not here
                pass


_alias_extra_plugins()


def pytest_ignore_collect(collection_path, config):
    if collection_path.suffix != ".py" or not collection_path.name.startswith("test_"):
        return None
    used = set(PLUGIN_IMPORT.findall(collection_path.read_text(encoding="utf-8")))
    import app.plugins as pkg

    if any(not (PLUGINS_DIR / p).is_dir() and not (pkg.EXTRA_DIR / p).is_dir() for p in used):
        return True
    return None
