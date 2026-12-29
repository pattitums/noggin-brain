"""The Settings tab: overrides win over .env, secrets are never sent back, changes need API_TOKEN."""

import json
import os

import pytest
from fastapi.testclient import TestClient
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core import overrides, settings_page
from app.core.config import get_settings
from app.main import app

AUTH = {"Authorization": "Bearer test-token"}


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("API_TOKEN", "test-token")
    monkeypatch.setenv("OWNER_NAME", "Sam")
    get_settings.cache_clear()
    yield TestClient(app)
    overrides.update({k: None for k in overrides.load()})
    get_settings.cache_clear()


def field(page: dict, key: str) -> dict:
    return next(f for g in page["groups"] for f in g["fields"] if f["key"] == key)


def test_override_wins_and_reset_brings_back_env(client):
    page = client.get("/api/settings", headers=AUTH).json()
    assert page["editable"] is True
    assert field(page, "OWNER_NAME")["value"] == "Sam" and field(page, "OWNER_NAME")["source"] == "env"

    r = client.put("/api/settings", headers=AUTH, json={"values": {"OWNER_NAME": "Alex", "EMBED_MIN_SCORE": "0.5"}})
    assert r.status_code == 200
    assert field(r.json(), "OWNER_NAME") | {"source": "page", "value": "Alex"} == field(r.json(), "OWNER_NAME")
    assert get_settings().owner_name == "Alex"  # live, no restart
    assert get_settings().embed_min_score == 0.5
    assert json.loads((overrides.path()).read_text())["OWNER_NAME"] == "Alex"
    assert oct(os.stat(overrides.path()).st_mode)[-3:] == "600"

    r = client.put("/api/settings", headers=AUTH, json={"values": {"OWNER_NAME": None}})
    assert field(r.json(), "OWNER_NAME")["source"] == "env"
    assert get_settings().owner_name == "Sam"


def test_secrets_are_write_only(client):
    r = client.put("/api/settings", headers=AUTH, json={"values": {"ANTHROPIC_API_KEY": "sk-made-up"}})
    f = field(r.json(), "ANTHROPIC_API_KEY")
    assert f["secret"] and f["is_set"] and f["value"] is None
    assert "sk-made-up" not in r.text
    assert "sk-made-up" not in client.get("/api/settings", headers=AUTH).text
    assert get_settings().anthropic_api_key == "sk-made-up"


def test_changes_need_api_token(client, monkeypatch):
    monkeypatch.setenv("API_TOKEN", "")
    get_settings.cache_clear()
    page = client.get("/api/settings").json()
    assert page["editable"] is False and "API_TOKEN" in page["locked_reason"]
    r = client.put("/api/settings", json={"values": {"OWNER_NAME": "Alex"}})
    assert r.status_code == 403
    assert client.post("/api/settings/restart").status_code == 403


def test_bad_values_and_env_only_settings_are_refused(client):
    assert client.put("/api/settings", headers=AUTH, json={"values": {"API_TOKEN": "x"}}).status_code == 422
    assert client.put("/api/settings", headers=AUTH, json={"values": {"DATA_DIR": "/tmp"}}).status_code == 422
    assert client.put("/api/settings", headers=AUTH, json={"values": {"NOT_A_SETTING": "x"}}).status_code == 422
    assert client.put("/api/settings", headers=AUTH, json={"values": {"SCHEDULER": "maybe"}}).status_code == 422
    assert client.put("/api/settings", headers=AUTH, json={"values": {"LLM_LOCAL_CONTEXT": "lots"}}).status_code == 422
    assert client.put("/api/settings", headers=AUTH, json={"values": {"OWNER_NAME": "a\nb"}}).status_code == 422
    r = client.put("/api/settings", headers=AUTH, json={"values": {"SCHEDULER": "no"}})
    assert field(r.json(), "SCHEDULER")["value"] == "false"
    assert r.json()["restart_needed"] == ["SCHEDULER"]


def test_overrides_apply_at_start(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("CURRENCY", "EUR")
    (tmp_path / "settings.json").write_text(json.dumps({"CURRENCY": "GBP"}))
    overrides.apply()
    assert os.environ["CURRENCY"] == "GBP" and overrides.base("CURRENCY") == "EUR"
    overrides.update({"CURRENCY": None})
    assert os.environ["CURRENCY"] == "EUR"


class ExampleSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="EXAMPLE_")

    token: str = ""  # EXAMPLE_TOKEN: from the example app's settings
    # --- Sync ---
    # How often to look for changes.
    every: int = 15
    sync_at: str = "03:00"
    enabled: bool = True


# Plain-word help, found by the page in the module that defines the class.
EXPLAIN = {"token": {"label": "Example key", "what": "Lets Noggin read your example account.",
                     "get": "Example app > Settings > API."},
           "EXAMPLE_EVERY": "How often Noggin looks for changes, in minutes."}


def test_plain_words_from_explain():
    fields = {f["key"]: f for f in settings_page._fields(ExampleSettings)}
    assert fields["EXAMPLE_TOKEN"] | {"label": "Example key", "what": "Lets Noggin read your example account.",
                                      "example": "", "get": "Example app > Settings > API."} == fields["EXAMPLE_TOKEN"]
    assert fields["EXAMPLE_EVERY"]["what"].startswith("How often") and fields["EXAMPLE_EVERY"]["label"] == ""
    assert fields["EXAMPLE_ENABLED"]["what"] == ""  # no entry: the page shows the comment instead


def test_every_setting_on_the_page_is_explained(client):
    """Core and every plugin in this repo: a plain name and what it does, so the page reads without .env knowledge.
    (Plugins from extra-plugins/ are only warned about by kms_plugins.py check.)"""
    from pathlib import Path
    here = Path(settings_page.__file__).parents[1] / "plugins"
    page = client.get("/api/settings", headers=AUTH).json()
    missing = [f["key"] for g in page["groups"] if not g["plugin"] or (here / g["id"]).is_dir()
               for f in g["fields"] if not (f["label"] and f["what"])]
    assert not missing, f"add these to EXPLAIN in their settings module: {missing}"


def test_search_finds_settings_by_their_plain_words():
    from app.core import settings_search
    groups = [{"id": "example", "name": "Example", "fields": settings_page._fields(ExampleSettings)}]
    assert next(iter(settings_search.by_words("read my account", groups))) == "EXAMPLE_TOKEN"


def test_fields_from_a_settings_class():
    fields = {f["key"]: f for f in settings_page._fields(ExampleSettings)}
    assert fields["EXAMPLE_TOKEN"]["secret"] and fields["EXAMPLE_TOKEN"]["help"] == "from the example app's settings"
    assert fields["EXAMPLE_EVERY"] | {"type": "int", "help": "How often to look for changes."} == fields["EXAMPLE_EVERY"]
    assert fields["EXAMPLE_SYNC_AT"]["restart"] and fields["EXAMPLE_SYNC_AT"]["help"] == ""
    assert fields["EXAMPLE_ENABLED"]["type"] == "bool" and fields["EXAMPLE_ENABLED"]["default"] == "true"


# --- copy between spaces, export, plugins per space, tooltips ---

@pytest.fixture
def work(client, monkeypatch):
    from app.core import spaces
    monkeypatch.setenv("SPACES", "Work")
    get_settings.cache_clear()
    spaces.reset()
    yield client
    get_settings.cache_clear()
    spaces.reset()


def _first_plugin_fields(client):
    """A plugin text setting and a plugin secret, from whatever plugins this install has."""
    page = client.get("/api/settings", headers=AUTH).json()
    plugin = [f for g in page["groups"] if g["plugin"] for f in g["fields"]]
    if not plugin:
        pytest.skip("no plugin settings in this install")
    text = next((f for f in plugin if f["type"] == "text" and not f["secret"]), None)
    secret = next((f for f in plugin if f["secret"]), None)
    if not text or not secret:
        pytest.skip("needs a plugin with a text setting and a secret")
    return text["key"], secret["key"]


def test_copy_between_spaces_is_per_setting(work):
    text, secret = _first_plugin_fields(work)
    work.put("/api/settings", headers=AUTH, json={"values": {text: "made-up-value", secret: "tok-made-up"}})

    prev = work.get("/api/settings/copy", headers=AUTH, params={"source": "personal", "target": "work"})
    assert prev.status_code == 200
    items = {i["key"]: i for i in prev.json()["items"]}
    assert items[text]["value"] == "made-up-value" and items[text]["target"] == "empty"
    assert items[secret]["secret"] and items[secret]["value"] is None
    assert "tok-made-up" not in prev.text
    assert "OWNER_NAME" not in items  # core settings are shared, not per space

    r = work.post("/api/settings/copy", headers=AUTH, json={"source": "personal", "target": "work", "keys": [text]})
    assert r.json()["copied"] == [text]
    saved = overrides.load()
    assert saved["WORK_" + text] == "made-up-value" and "WORK_" + secret not in saved  # only what was picked

    work.post("/api/settings/copy", headers=AUTH, json={"source": "personal", "target": "work", "keys": [secret]})
    assert overrides.load()["WORK_" + secret] == "tok-made-up"
    items = {i["key"]: i for i in work.get("/api/settings/copy", headers=AUTH,
                                            params={"source": "personal", "target": "work"}).json()["items"]}
    assert items[text]["target"] == "same" and items[secret]["target"] == "same"


def test_copy_needs_token_and_two_spaces(work, monkeypatch):
    assert work.get("/api/settings/copy", headers=AUTH, params={"source": "work", "target": "work"}).status_code == 422
    assert work.get("/api/settings/copy", headers=AUTH, params={"source": "home", "target": "work"}).status_code == 404
    monkeypatch.setenv("API_TOKEN", "")
    get_settings.cache_clear()
    assert work.post("/api/settings/copy", json={"source": "personal", "target": "work", "keys": []}).status_code == 403


def test_export_leaves_secrets_out_unless_asked(client):
    client.put("/api/settings", headers=AUTH, json={"values": {"CURRENCY": "EUR", "ANTHROPIC_API_KEY": "sk-made-up"}})
    data = client.get("/api/settings/export", headers=AUTH).json()
    assert data["kms_settings"] == 1 and data["values"]["CURRENCY"] == "EUR" and data["values"]["OWNER_NAME"] == "Sam"
    assert "ANTHROPIC_API_KEY" not in data["values"] and data["secrets"] is False
    data = client.get("/api/settings/export", headers=AUTH, params={"secrets": "true"}).json()
    assert data["values"]["ANTHROPIC_API_KEY"] == "sk-made-up"


def test_plugins_on_and_off_per_space(work):
    page = work.get("/api/settings", headers=AUTH).json()
    assert page["plugins"] is None  # the main space uses PLUGINS
    page = work.get("/api/settings", headers=AUTH, params={"space": "work"}).json()
    ids = [p["id"] for p in page["plugins"]]
    if len(ids) < 2:
        pytest.skip("needs two plugins")
    r = work.put("/api/settings/plugins", headers=AUTH, json={"space": "work", "on": ids[1:]})
    assert overrides.load()["WORK_PLUGINS"] == ",".join(ids[1:])
    assert [p["on"] for p in r.json()["plugins"]] == [False] + [True] * (len(ids) - 1)
    assert all(g["id"] != ids[0] for g in r.json()["groups"])
    work.put("/api/settings/plugins", headers=AUTH, json={"space": "work", "on": ids})
    assert overrides.load()["WORK_PLUGINS"] == "all"
    assert work.put("/api/settings/plugins", headers=AUTH, json={"space": "personal", "on": ids}).status_code == 422


def test_every_setting_says_how_to_fill_it_in():
    fields = {f["key"]: f for f in settings_page._fields(ExampleSettings)}
    assert "never shown" in fields["EXAMPLE_TOKEN"]["how"]
    assert fields["EXAMPLE_ENABLED"]["how"] == "Pick On or Off."
    assert "24-hour" in fields["EXAMPLE_SYNC_AT"]["how"]
    assert "whole number" in fields["EXAMPLE_EVERY"]["how"]


# --- search by context, lists to pick from ---

def test_search_finds_a_setting_by_what_it_is_for(client):
    r = client.get("/api/settings/search", headers=AUTH, params={"q": "time zone"}).json()
    assert r["results"][0]["key"] == "TIMEZONE" and r["meaning"] is False
    keys = [x["key"] for x in client.get("/api/settings/search", headers=AUTH, params={"q": "password"}).json()["results"]]
    assert "ANTHROPIC_API_KEY" in keys[:5]  # a synonym, not a word in the name
    keys = [x["key"] for x in client.get("/api/settings/search", headers=AUTH, params={"q": "which model answers"}).json()["results"]]
    assert keys[0] == "LLM_MODEL"
    assert client.get("/api/settings/search", headers=AUTH, params={"q": "zzzz"}).json()["results"] == []


def test_search_uses_keywords_and_the_group():
    from app.core import settings_search
    groups = [{"id": "example", "name": "Example app", "fields": [
        {"key": "EXAMPLE_CLIENT_ID", "name": "client_id", "help": "from the developer console", "keywords": "sign in"},
        {"key": "EXAMPLE_COLORS", "name": "colors", "help": "colours per list"},
    ]}, {"id": "other", "name": "Other", "fields": [{"key": "OTHER_TOKEN", "name": "token", "help": ""}]}]
    scores = settings_search.by_words("example sign in", groups)
    assert max(scores, key=scores.get) == "EXAMPLE_CLIENT_ID"
    assert "EXAMPLE_COLORS" in settings_search.by_words("color", groups)


def test_lists_to_pick_from(client):
    page = client.get("/api/settings", headers=AUTH).json()
    tz = field(page, "TIMEZONE")
    assert tz["strict"] and "Asia/Manila" in tz["choices"] and "Europe/Berlin" in tz["choices"]
    assert "PHP" in field(page, "CURRENCY")["choices"] and not field(page, "CURRENCY")["strict"]
    assert field(page, "LLM_EFFORT")["choices"][0] == "low"
    assert field(page, "LLM_MODEL")["live"]
    assert client.put("/api/settings", headers=AUTH, json={"values": {"TIMEZONE": "Mars/Base"}}).status_code == 422
    assert client.put("/api/settings", headers=AUTH, json={"values": {"TIMEZONE": "Asia/Manila"}}).status_code == 200
    assert client.put("/api/settings", headers=AUTH, json={"values": {"CURRENCY": "XAU"}}).status_code == 200  # not strict


def test_live_list(client, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    get_settings.cache_clear()
    r = client.get("/api/settings/choices", headers=AUTH, params={"key": "LLM_MODEL"}).json()
    assert "claude-opus-5-5" in r["choices"] and r["error"] is None
    assert client.get("/api/settings/choices", headers=AUTH, params={"key": "OWNER_NAME"}).status_code == 404
