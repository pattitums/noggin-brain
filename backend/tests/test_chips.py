"""Core quick-prefix chips: ranked by what the brain did in recent chats, and steering the brain."""

from fastapi.testclient import TestClient

from app.core import brain as brain_pkg, chips, db
from app.core import plugin as plugin_mod
from app.core.plugin import Chip, Plugin, Status
from app.main import app


def _plugins(monkeypatch, off_state="needs_setup"):
    garden = Plugin(id="garden", name="Garden", description="", status=lambda: Status("ready"), chips=[
        Chip("plant", "Plant", "Log it with garden_plant.", ["garden_plant"]),
        Chip("water", "Water", "Log it with garden_water for {owner}.", ["garden_water"]),
    ])
    birds = Plugin(id="birds", name="Birds", description="", status=lambda: Status("ready"), chips=[
        Chip("seen", "Seen", "Log the sighting with birds_add.", ["birds_add"]),
        Chip("plant", "Duplicate", "Never used: garden's plant chip came first.", []),
    ])
    off = Plugin(id="off", name="Off", description="", status=lambda: Status(off_state),
                 chips=[Chip("hidden", "Hidden", "Not set up.", [])])
    monkeypatch.setattr(plugin_mod, "_loaded", {p.id: p for p in (garden, birds, off)})
    db.execute("DELETE FROM chats")


def test_defaults_in_plugin_order_when_nothing_used(monkeypatch):
    _plugins(monkeypatch)
    assert [c["prefix"] for c in chips.ranked()] == ["plant", "water", "seen", "remember"]
    assert chips.ranked()[0] == {"prefix": "plant", "label": "Plant", "uses": 0, "last_used": None}


def test_most_used_first(monkeypatch):
    _plugins(monkeypatch)
    db.add_chat_turn("c1", "seen: a heron by the pond", "Logged.", [{"name": "birds_add", "input": {}}])
    db.add_chat_turn("c1", "Two kingfishers today", "Logged both.", [{"name": "birds_add", "input": {}},
                                                                     {"name": "birds_add", "input": {}}])
    db.add_chat_turn("c2", "water: the tomatoes", "Done.", [])
    out = chips.ranked()
    assert [c["prefix"] for c in out] == ["seen", "water", "plant", "remember"]
    assert out[0]["uses"] == 2 and out[1]["uses"] == 1
    assert [c["prefix"] for c in chips.ranked(limit=2)] == ["seen", "water"]


def test_old_chats_do_not_count(monkeypatch):
    _plugins(monkeypatch)
    db.add_chat_turn("old", "seen: a heron", "Logged.", [{"name": "birds_add", "input": {}}])
    db.execute("UPDATE chats SET updated_at = '2020-01-01T00:00:00+00:00' WHERE id = 'old'")
    assert chips.ranked()[0]["prefix"] == "plant"


def test_steer_only_for_known_prefixes(monkeypatch):
    _plugins(monkeypatch)
    note = chips.steer("Water:  the basil")
    assert 'quick prefix "water:"' in note and "garden_water" in note and "{owner}" not in note
    assert chips.steer("hidden: x") is None  # its plugin isn't set up
    assert chips.steer("note to self: buy soil") is None
    assert chips.steer("just a question") is None
    assert chips.steer("remember: I like basil") is not None


def test_chat_route_passes_the_hint(monkeypatch):
    _plugins(monkeypatch)
    seen = {}

    async def fake_chat(message, conversation_id=None, instructions=None, **kw):
        seen["instructions"] = instructions
        return {"conversation_id": "c9", "reply": "Planted.", "tool_calls": [{"name": "garden_plant", "input": {}}]}

    monkeypatch.setattr(brain_pkg.brain, "chat", fake_chat)
    client = TestClient(app)
    assert client.post("/api/brain/chat", json={"message": "plant: three basil"}).status_code == 200
    assert "garden_plant" in seen["instructions"]
    r = client.get("/api/brain/chips")
    assert r.status_code == 200 and r.json()[0]["prefix"] == "plant" and r.json()[0]["uses"] == 1
