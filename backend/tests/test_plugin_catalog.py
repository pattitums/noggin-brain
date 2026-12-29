"""The Plugins page: every plugin there is, manifests of extra plugins, and switching plugins
on and off with what they require or what requires them. Uses made-up extra plugins only."""

import json
import sys

import pytest
from fastapi.testclient import TestClient

import app.plugins as plugins_pkg
from app.core import overrides, plugin as plugin_mod, spaces
from app.core.config import get_settings
from app.main import app

AUTH = {"Authorization": "Bearer test-token"}
FAKE = ["zz_alpha", "zz_beta", "zz_gamma", "zz_broken"]


def _plugin(folder, pid, name, requires=(), manifest=None):
    d = folder / pid
    d.mkdir()
    (d / "__init__.py").write_text(
        "from ...core.plugin import Plugin\n"
        f"plugin = Plugin(id={pid!r}, name={name!r}, description='Made up.', requires={list(requires)!r})\n")
    if manifest is not None:
        (d / "kms-plugin.json").write_text(json.dumps(manifest))


@pytest.fixture
def client(monkeypatch, tmp_path):
    extra = tmp_path / "extra"
    extra.mkdir()
    _plugin(extra, "zz_alpha", "Alpha", manifest={"id": "zz_alpha", "version": "1.2.0", "kms": 1, "author": "Ana"})
    _plugin(extra, "zz_beta", "Beta", requires=["zz_alpha"])
    _plugin(extra, "zz_gamma", "Gamma", manifest={"id": "zz_gamma", "version": "0.1.0", "kms": 99})
    (extra / "zz_broken").mkdir()
    (extra / "zz_broken" / "__init__.py").write_text("raise RuntimeError('made-up failure')\n")
    monkeypatch.setattr(plugins_pkg, "__path__", [*plugins_pkg.__path__, str(extra)])
    data = tmp_path / "data"
    monkeypatch.setenv("DATA_DIR", str(data))
    monkeypatch.setenv("API_TOKEN", "test-token")
    monkeypatch.setenv("SPACES", "Work")
    get_settings.cache_clear()
    spaces._all.cache_clear()
    plugin_mod._loaded = None
    plugin_mod.load_plugins()  # loaded at "start": every plugin, the made-up ones included
    yield TestClient(app)
    overrides.update({k: None for k in overrides.load()})
    plugin_mod._loaded = None
    for pid in FAKE:
        sys.modules.pop(f"app.plugins.{pid}", None)
    monkeypatch.delenv("SPACES")
    get_settings.cache_clear()
    spaces._all.cache_clear()


def row(page, pid):
    return next(r for r in page["plugins"] if r["id"] == pid)


def test_lists_extras_with_manifest_dependencies_and_broken_ones(client):
    page = client.get("/api/plugins/catalog", headers=AUTH).json()
    a, b, g = row(page, "zz_alpha"), row(page, "zz_beta"), row(page, "zz_gamma")
    assert a["source"] == "extra" and a["version"] == "1.2.0" and a["author"] == "Ana" and a["problem"] is None
    assert a["needed_by"] == ["zz_beta"] and b["requires"] == ["zz_alpha"]
    assert a["on"] and a["loaded"] and a["status"] == "ready"
    assert not b["manifest"] and b["version"] is None
    assert "newer Noggin" in g["problem"]
    assert page["broken"] == [{"id": "zz_broken", "error": "RuntimeError: made-up failure"}]
    assert page["restart_needed"] is False and page["plugin_api"] == plugin_mod.PLUGIN_API
    # Built-in plugins come first.
    sources = [r["source"] for r in page["plugins"]]
    assert sources == sorted(sources, key=lambda s: s != "built-in")


def test_main_space_off_takes_dependents_and_needs_a_restart(client):
    r = client.put("/api/plugins/switch", headers=AUTH, json={"id": "zz_alpha", "on": False}).json()
    assert r["changed"] == ["zz_alpha", "zz_beta"]
    saved = overrides.load()["PLUGINS"].split(",")
    assert "zz_alpha" not in saved and "zz_beta" not in saved and "zz_gamma" in saved
    assert r["restart_needed"] and r["pending"] == {"on": [], "off": ["zz_alpha", "zz_beta"]}
    # Still running until the restart.
    assert row(r, "zz_alpha")["loaded"]

    r = client.put("/api/plugins/switch", headers=AUTH, json={"id": "zz_beta", "on": True}).json()
    assert r["changed"] == ["zz_alpha", "zz_beta"]  # beta brings back what it requires
    assert overrides.load()["PLUGINS"] == "all" and not r["restart_needed"]


def test_other_space_switches_live(client):
    r = client.put("/api/plugins/switch", headers=AUTH, json={"space": "work", "id": "zz_alpha", "on": False}).json()
    assert r["changed"] == ["zz_alpha", "zz_beta"]
    assert not row(r, "zz_alpha")["on"] and not row(r, "zz_beta")["on"] and row(r, "zz_gamma")["on"]
    assert "zz_alpha" not in overrides.load()["WORK_PLUGINS"]
    assert not r["restart_needed"]
    assert "zz_alpha" not in plugin_mod.active_plugins("work")  # at once, no restart
    main = client.get("/api/plugins/catalog", headers=AUTH).json()
    assert row(main, "zz_alpha")["on"]  # the main space keeps it

    r = client.put("/api/plugins/switch", headers=AUTH, json={"space": "work", "id": "zz_beta", "on": True}).json()
    assert row(r, "zz_alpha")["on"] and row(r, "zz_beta")["on"]


def test_other_space_cant_turn_on_what_the_main_space_doesnt_run(client):
    client.put("/api/plugins/switch", headers=AUTH, json={"id": "zz_gamma", "on": False})
    plugin_mod._loaded = None  # as after the restart
    r = client.put("/api/plugins/switch", headers=AUTH, json={"space": "work", "id": "zz_gamma", "on": True})
    assert r.status_code == 409 and "Personal first" in r.json()["detail"]


def test_switching_needs_a_password(client, monkeypatch):
    monkeypatch.setenv("API_TOKEN", "")
    get_settings.cache_clear()
    r = client.put("/api/plugins/switch", json={"id": "zz_alpha", "on": False})
    assert r.status_code == 403
    assert client.get("/api/plugins/catalog").json()["editable"] is False
