"""Core plugin registry tests. These must pass with any set of plugins installed,
so they never import a plugin directly (see tests/conftest.py)."""

import pkgutil

from fastapi.testclient import TestClient

from app import plugins as plugins_pkg
from app.core import plugin as plugin_mod
from app.core.brain import brain
from app.core.brain import tools as brain_tools
from app.core.plugin import Plugin, ToolSpec, drop_unmet
from app.main import app

INSTALLED = {m.name for m in pkgutil.iter_modules(plugins_pkg.__path__) if m.ispkg}


def test_plugins_discovered_and_listed():
    with TestClient(app) as c:
        listed = c.get("/api/plugins").json()
        ids = {p["id"] for p in listed}
        assert ids == set(plugin_mod.load_plugins())
        assert ids <= INSTALLED
        assert set(c.get("/health").json()["plugins"]) == ids
        for p in listed:
            assert set(p["requires"]) <= ids


def test_brain_gets_core_and_plugin_tools():
    names = set(brain_tools.toolbox())
    assert {"remember", "recall"} <= names
    assert {t.name for t in plugin_mod.all_tools()} <= names


def test_tool_names_are_unique_and_prefixed():
    seen = set()
    for p in plugin_mod.load_plugins().values():
        for t in p.tools:
            assert t.name not in seen, f"two plugins define {t.name}"
            seen.add(t.name)


def test_missing_dependencies_drop_the_whole_chain():
    async def noop(_):
        return None

    def mk(pid, requires=()):
        return Plugin(id=pid, name=pid, description="", requires=list(requires),
                      tools=[ToolSpec(f"{pid}_x", "", {}, noop)])

    # Order matters for a single pass: the dependent comes first.
    found = {"c": mk("c", ["b"]), "b": mk("b", ["a"]), "d": mk("d")}
    assert set(drop_unmet(found)) == {"d"}


def test_system_prompt_lists_only_loaded_plugins_rules(monkeypatch):
    rule = "Bird sightings: birds_log."
    fake = Plugin(id="birds", name="Birds", description="", guidance=[rule])
    monkeypatch.setattr(plugin_mod, "_loaded", {"birds": fake})
    try:
        text = brain.system_prompt()
        assert rule in text and "remember" in text
        assert "calendar_add" not in text
    finally:
        plugin_mod._loaded = None


def test_owner_and_currency_fill_prompts(monkeypatch):
    from app.core import config
    monkeypatch.setenv("OWNER_NAME", "Alex")
    monkeypatch.setenv("CURRENCY", "EUR")
    config.get_settings.cache_clear()
    try:
        assert config.personalize("{owner}'s brief. Amounts in {currency}.") == "Alex's brief. Amounts in EUR (€)."
        assert config.money(-1234.5, 2) == "-€1,234.50" and config.money(30, sign=True) == "+€30"
        monkeypatch.setenv("OWNER_NAME", "")
        config.get_settings.cache_clear()
        assert config.owner() == "the user"
    finally:
        config.get_settings.cache_clear()


def test_extra_plugins_load_like_built_in_ones(tmp_path, monkeypatch):
    """A folder in extra-plugins/ (here a temp folder) loads as app.plugins.<id>, with the same
    relative imports as a built-in plugin, and can't take over a built-in plugin's id."""
    import sys

    hello = tmp_path / "hello_extra"
    hello.mkdir()
    (hello / "__init__.py").write_text(
        "from ...core.plugin import Plugin\n"
        "plugin = Plugin(id='hello_extra', name='Hello', description='An extra plugin.')\n")
    builtins = sorted(m.name for m in pkgutil.iter_modules(plugins_pkg.__path__) if m.ispkg)
    if builtins:  # a fork with every built-in plugin removed has nothing to clash with
        clash = tmp_path / builtins[0]
        clash.mkdir()
        (clash / "__init__.py").write_text("raise RuntimeError('the built-in plugin should win')\n")

    monkeypatch.setattr(plugins_pkg, "__path__", [*plugins_pkg.__path__, str(tmp_path)])
    monkeypatch.setattr(plugin_mod, "_loaded", None)
    try:
        loaded = plugin_mod.load_plugins()
        assert loaded["hello_extra"].name == "Hello"
        assert all(b in loaded for b in builtins[:1])
        assert sys.modules["app.plugins.hello_extra"].__file__ == str(hello / "__init__.py")
    finally:
        plugin_mod._loaded = None
        sys.modules.pop("app.plugins.hello_extra", None)


def test_guidance_can_be_worked_out_when_the_prompt_is_built(monkeypatch):
    def broken():
        raise RuntimeError("boom")
    fake = Plugin(id="birds", name="Birds", description="",
                  guidance=["Bird sightings: birds_log.", lambda: "Nests: birds_nest (the default).", lambda: None, broken])
    monkeypatch.setattr(plugin_mod, "_loaded", {"birds": fake})
    try:
        assert plugin_mod.all_guidance() == ["Bird sightings: birds_log.", "Nests: birds_nest (the default)."]
    finally:
        plugin_mod._loaded = None


def test_a_list_from_before_a_split_keeps_the_new_plugin():
    """google_calendar was part of calendar once: a list naming only the old plugin keeps both."""
    old, new, other = (Plugin(id="old", name="Old", description=""), Plugin(id="new", name="New", description="", split_from="old"),
                       Plugin(id="other", name="Other", description=""))
    found = {p.id: p for p in (old, new, other)}
    assert plugin_mod.with_split({"old"}, found) == {"old", "new"}
    assert plugin_mod.with_split({"other"}, found) == {"other"}
    assert plugin_mod.with_split({"old", "-new"}, found) == {"old"}
    assert plugin_mod.listing({"old", "other"}, found) == "old,other,-new"
    assert plugin_mod.listing({"other"}, found) == "other"
    assert plugin_mod.listing(set(found), found) == "all" and plugin_mod.listing(set(), found) == "none"
    for on in ({"old"}, {"old", "new"}, {"other"}):
        assert plugin_mod.with_split(set(plugin_mod.listing(on, found).split(",")), found) == on
