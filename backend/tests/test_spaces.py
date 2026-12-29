"""Spaces (core/spaces.py): separate settings, databases, plugins and brain behaviour per space."""

import asyncio
import json

import pytest
from fastapi.testclient import TestClient
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core import config, db, spaces
from app.core.brain import brain, tools
from app.core.plugin import active_plugins, load_plugins


@pytest.fixture
def work(monkeypatch):
    monkeypatch.setenv("SPACES", "Work")
    config.get_settings.cache_clear()
    spaces.reset()
    yield
    monkeypatch.delenv("SPACES")
    config.get_settings.cache_clear()
    spaces.reset()


class DemoSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="DEMO_", extra="ignore")
    token: str = ""
    folder: str = "/notes"
    every: int = 5


def test_space_list_and_names(work):
    assert spaces.ids() == ["personal", "work"]
    assert spaces.several()
    assert spaces.find("Work") == "work" and spaces.find("personal") == "personal" and spaces.find("Home") is None
    assert spaces.pick("nope") == "personal"


def test_only_the_main_space_without_spaces():
    assert spaces.ids() == ["personal"] and not spaces.several()
    assert brain.system_prompt().find("Spaces:") == -1
    assert "other_space" not in tools.toolbox()


def test_settings_per_space_never_inherit_the_main_one(work, monkeypatch):
    monkeypatch.setenv("DEMO_TOKEN", "main-token")
    monkeypatch.setenv("DEMO_EVERY", "9")
    monkeypatch.setenv("WORK_DEMO_TOKEN", "work-token")
    settings = spaces.per_space(DemoSettings, {"folder": "/notes-{space}"})
    assert settings().token == "main-token" and settings().every == 9 and settings().folder == "/notes"
    with spaces.use("work"):
        s = settings()
        assert s.token == "work-token"
        assert s.every == 5               # the default, not the main space's 9
        assert s.folder == "/notes-work"  # a default just for other spaces
    monkeypatch.setenv("WORK_DEMO_EVERY", "2")
    settings.cache_clear()
    with spaces.use("work"):
        assert settings().every == 2      # strings from .env are converted


def test_each_space_has_its_own_database(work):
    db.add_memory("The quarterly review is in March", "event")
    with spaces.use("work"):
        assert db.path().parent.name == "work"
        db.add_memory("The client kickoff is on Monday", "event")
        assert [m["text"] for m in db.search_memories("kickoff")] == ["The client kickoff is on Monday"]
        assert db.search_memories("quarterly") == []
    assert db.search_memories("kickoff") == []


def test_plugins_per_space(work, monkeypatch):
    every = set(load_plugins())
    if not every:
        pytest.skip("no plugins installed")
    one = sorted(every)[0]
    monkeypatch.setenv("WORK_PLUGINS", one)
    assert set(active_plugins()) == every
    with spaces.use("work"):
        assert set(active_plugins()) <= {one}


def test_brain_works_in_its_space_first_and_can_reach_the_other(work):
    db.add_memory("Pat's dentist is Dr. Reyes", "person")
    with spaces.use("work"):
        prompt = brain.system_prompt()
        assert "You are in the Work space" in prompt and "other_space" in prompt
        assert 'Personal (space "personal")' in brain.build_context()
        box = tools.toolbox()
        run = tools.executor(box)
        here = json.loads(asyncio.run(run("recall", {"query": "dentist Reyes"})))
        assert "Reyes" not in json.dumps(here)
        there = asyncio.run(run("other_space", {"space": "Personal", "tool": "recall", "input": {"query": "dentist Reyes"}}))
        assert there.startswith("[From the Personal space]") and "Reyes" in there
        assert "no space called" in asyncio.run(run("other_space", {"space": "Home", "tool": "recall"}))
        assert "already in" in asyncio.run(run("other_space", {"space": "work", "tool": "recall"}))
        assert "has no tool" in asyncio.run(run("other_space", {"space": "personal", "tool": "other_space"}))


def test_requests_pick_their_space(work):
    from app.main import app
    with TestClient(app) as c:
        assert c.get("/api/spaces").json() == {"current": "personal", "spaces": [
            {"id": "personal", "name": "Personal", "main": True}, {"id": "work", "name": "Work", "main": False}]}
        assert c.get("/api/spaces", headers={"X-KMS-Space": "work"}).json()["current"] == "work"
        assert c.get("/api/spaces", params={"space": "Work"}).json()["current"] == "work"
        c.post("/api/brain/memories", json={"text": "Standup is at 9:30", "kind": "event"}, headers={"X-KMS-Space": "work"})
        assert c.get("/api/brain/memories", params={"q": "standup"}, headers={"X-KMS-Space": "work"}).json()
        assert not c.get("/api/brain/memories", params={"q": "standup"}).json()
