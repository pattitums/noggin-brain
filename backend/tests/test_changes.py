"""Risky brain changes wait for the owner's OK, and the brain's changes can be undone (core/changes.py)."""

import asyncio
import json

import pytest
from fastapi.testclient import TestClient

from app.core import changes, db
from app.core.brain import brain, tools
from app.core.brain.providers.base import TurnResult
from app.core.config import get_settings
from app.core.errors import ConnectorError
from app.core.plugin import ToolSpec, obj_schema
from app.main import app

S = {"type": "string"}


@pytest.fixture
def items(monkeypatch):
    """A tiny source: add, rename and delete items, each with an undo; plus one write with no undo."""
    store = {"1": "Buy milk", "2": "Call Ana"}
    ran = []

    async def add(a):
        ran.append(("add", a))
        new = str(len(store) + 10)
        store[new] = a["title"]
        return {"id": new, "title": a["title"]}

    async def rename(a):
        ran.append(("rename", a))
        store[a["id"]] = a["title"]
        return {"id": a["id"], "title": a["title"]}

    async def delete(a):
        ran.append(("delete", a))
        return {"deleted": a["id"], "title": store.pop(a["id"])}

    async def before(a):
        if a["id"] not in store:
            raise ConnectorError("gone")
        return {"id": a["id"], "title": store[a["id"]]}

    async def undo_add(c):
        store.pop(c["result"]["id"])
        return "Deleted it again."

    async def undo_rename(c):
        store[c["input"]["id"]] = c["before"]["title"]
        return "Renamed it back."

    async def undo_delete(c):
        store[c["before"]["id"]] = c["before"]["title"]
        return "Put it back."

    async def stamp(a):
        ran.append(("stamp", a))
        return "stamped"

    specs = [
        ToolSpec("item_add", "Add", obj_schema({"title": S}), add, effect="write", undo=undo_add),
        ToolSpec("item_rename", "Rename", obj_schema({"id": S, "title": S}), rename, effect="write",
                 before=before, undo=undo_rename),
        ToolSpec("item_delete", "Delete", obj_schema({"id": S}), delete, effect="delete", before=before,
                 undo=undo_delete),
        ToolSpec("item_stamp", "Stamp, can't be undone", obj_schema({}), stamp, effect="write"),
    ]
    box = {t.name: t for t in tools.CORE_TOOLS + changes.TOOLS + specs}
    monkeypatch.setattr(tools, "toolbox", lambda: box)
    s = get_settings()
    monkeypatch.setattr(s, "brain_confirm_deletes", True)
    monkeypatch.setattr(s, "brain_confirm_over", 5)
    db.execute("DELETE FROM changes")
    return store, ran


class Model:
    """A fake model: makes the scripted tool calls (keeping their answers), then replies."""

    def __init__(self, calls, answers):
        self.name, self.model, self.calls, self.answers = "fake", "claude-opus-5-5", calls, answers

    def user_message(self, text, images=None):
        return {"role": "user", "content": text}

    async def run(self, system, context, messages, tool_defs, execute, max_steps=12, emit=None):
        made = []
        for name, args in self.calls:
            try:
                out = await execute(name, args)
                made.append({"name": name, "input": args, "result": out, "ok": True})
            except Exception as e:
                out = f"error: {e}"
                made.append({"name": name, "input": args, "error": str(e), "ok": False})
            self.answers.append(out)
        return TurnResult(text="ok", messages=messages, tool_calls=made)


def chat(monkeypatch, calls, conv="c1", on_event=None):
    answers = []
    monkeypatch.setattr(brain, "get_provider", lambda: Model(calls, answers))
    out = asyncio.run(brain.chat("do it", conv, persist=False, on_event=on_event))
    return out, answers


def test_a_delete_waits_for_ok_and_runs_when_confirmed(items, monkeypatch):
    store, ran = items
    events = []

    async def sink(ev):
        events.append(ev)
    out, answers = chat(monkeypatch, [("item_delete", {"id": "1"})], on_event=sink)
    assert ran == [] and "1" in store  # nothing deleted yet
    held = json.loads(answers[0])
    assert held["waiting_for_ok"] is True and held["summary"] == "item delete: Buy milk"
    assert "Not done yet" in held["note"] and "{owner}" not in held["note"]
    [c] = out["changes"]
    assert c["status"] == "pending" and c["reason"] == "delete" and c["summary"] == "item delete: Buy milk"
    assert {"type": "tool_done", "name": "item_delete", "ok": True, "held": True} in events

    with TestClient(app) as client:
        done = client.post("/api/brain/changes/confirm", json={"ids": [c["id"]]}).json()
        assert done[0]["status"] == "done" and done[0]["can_undo"] is True
        assert "1" not in store
        undone = client.post("/api/brain/changes/undo", json={"ids": [c["id"]]}).json()
        assert undone[0]["status"] == "undone" and store["1"] == "Buy milk"
        # Undoing twice does nothing and says why.
        again = client.post("/api/brain/changes/undo", json={"ids": [c["id"]]}).json()
        assert again[0]["status"] == "undone" and "nothing to undo" in again[0]["error"]
        listed = client.get("/api/brain/changes").json()
        assert listed[0]["id"] == c["id"]


def test_cancel_drops_a_waiting_change(items, monkeypatch):
    store, ran = items
    out, _ = chat(monkeypatch, [("item_delete", {"id": "2"})])
    cid = out["changes"][0]["id"]
    with TestClient(app) as client:
        assert client.post("/api/brain/changes/cancel", json={"ids": [cid]}).json()[0]["status"] == "cancelled"
        assert client.post("/api/brain/changes/confirm", json={"ids": [cid]}).json()[0]["status"] == "cancelled"
    assert ran == [] and store["2"] == "Call Ana"


def test_writes_run_and_can_be_undone(items, monkeypatch):
    store, ran = items
    out, _ = chat(monkeypatch, [("item_rename", {"id": "1", "title": "Buy oat milk"}), ("item_add", {"title": "Pay rent"})])
    assert store["1"] == "Buy oat milk" and "Pay rent" in store.values()
    rename, add = out["changes"]
    assert rename["status"] == add["status"] == "done"
    assert rename["summary"] == "item rename: Buy milk"  # named by what it was
    asyncio.run(changes.undo([rename["id"], add["id"]]))
    assert store == {"1": "Buy milk", "2": "Call Ana"}
    assert [r["status"] for r in changes.get([rename["id"], add["id"]])] == ["undone", "undone"]


def test_a_write_without_undo_says_so(items, monkeypatch):
    out, _ = chat(monkeypatch, [("item_stamp", {})])
    c = out["changes"][0]
    assert c["status"] == "done" and c["can_undo"] is False
    [r] = asyncio.run(changes.undo([c["id"]]))
    assert r["status"] == "done" and "can't be undone" in r["error"]


def test_a_big_batch_waits_after_the_limit(items, monkeypatch):
    store, ran = items
    monkeypatch.setattr(get_settings(), "brain_confirm_over", 2)
    out, answers = chat(monkeypatch, [("item_add", {"title": f"t{i}"}) for i in range(4)])
    assert [c["status"] for c in out["changes"]] == ["done", "done", "pending", "pending"]
    assert [c["reason"] for c in out["changes"][2:]] == ["bulk", "bulk"]
    assert len(ran) == 2 and "More than 2 changes" in json.loads(answers[2])["note"]
    asyncio.run(changes.confirm([c["id"] for c in out["changes"][2:]]))
    assert len(ran) == 4


def test_the_brain_cant_ok_its_own_change_in_the_same_reply(items, monkeypatch):
    store, ran = items
    cid = db.query("SELECT COALESCE(MAX(id), 0) AS m FROM changes")[0]["m"] + 1  # the id the delete will get
    out, answers = chat(monkeypatch, [("item_delete", {"id": "1"}), ("changes_confirm", {"ids": [cid]})])
    assert out["changes"][0]["id"] == cid
    assert "only the owner can OK" in answers[1] and ran == []
    # The owner said yes in their next message: now it runs.
    _, answers = chat(monkeypatch, [("changes_confirm", {"ids": [cid]})])
    assert json.loads(answers[0])[0]["status"] == "done" and "1" not in store


def test_a_change_from_another_chat_isnt_confirmed_from_this_one(items, monkeypatch):
    out, _ = chat(monkeypatch, [("item_delete", {"id": "1"})], conv="first")
    _, answers = chat(monkeypatch, [("changes_confirm", {"ids": [out["changes"][0]["id"]]})], conv="second")
    assert "another chat" in answers[0]


def test_deletes_can_run_without_asking(items, monkeypatch):
    store, ran = items
    monkeypatch.setattr(get_settings(), "brain_confirm_deletes", False)
    out, _ = chat(monkeypatch, [("item_delete", {"id": "1"})])
    assert out["changes"][0]["status"] == "done" and "1" not in store


def test_outside_a_chat_changes_are_recorded_but_not_held(items):
    store, ran = items
    spec = tools.toolbox()["item_delete"]
    asyncio.run(changes.call(spec, {"id": "2"}, via="Claude"))
    assert "2" not in store
    last = changes.recent(1)[0]
    assert last["status"] == "done" and last["via"] == "Claude"


def test_remember_can_be_undone(items, monkeypatch):
    out, _ = chat(monkeypatch, [("remember", {"text": "Ana is my accountant"})])
    mem = db.recent_memories(1)[0]
    assert mem["text"] == "Ana is my accountant"
    asyncio.run(changes.undo([out["changes"][0]["id"]]))
    assert all(m["id"] != mem["id"] for m in db.recent_memories(5))


def test_reopened_chats_keep_the_change_ids(items, monkeypatch):
    out, _ = chat(monkeypatch, [("item_delete", {"id": "1"})], conv="kept")
    db.add_chat_turn("kept", "delete milk", "Want me to delete it?", out["tool_calls"], out["changes"])
    brain_msg = db.get_chat("kept")["messages"][-1]
    assert brain_msg["changes"] == [{"space": "personal", "id": out["changes"][0]["id"]}]


def test_prompt_follows_the_settings(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "brain_confirm_deletes", True)
    monkeypatch.setattr(s, "brain_confirm_over", 5)
    note = changes.prompt_note()
    assert "Deleting anything waits" in note and "first 5" in note and "changes_undo" in note
    monkeypatch.setattr(s, "brain_confirm_deletes", False)
    monkeypatch.setattr(s, "brain_confirm_over", 0)
    note = changes.prompt_note()
    assert "Deleting" not in note and "first 0" not in note and "changes_undo" in note
    assert "keep working after the chat always wait" in note  # tools marked confirm still wait
