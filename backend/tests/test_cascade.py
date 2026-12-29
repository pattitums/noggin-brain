"""The model ladder: small first, then bigger models when one fails or asks for help."""

import asyncio

import pytest
from fastapi.testclient import TestClient

from app.core.brain import brain, routing, tools
from app.core.brain.providers.base import LocalFailed, TurnResult
from app.core.config import get_settings
from app.core.plugin import ToolSpec
from app.main import app


@pytest.fixture
def ladder(monkeypatch):
    """Haiku, then Sonnet, then Opus."""
    s = get_settings()
    monkeypatch.setattr(s, "llm_local_provider", "anthropic")
    monkeypatch.setattr(s, "llm_local_model", "claude-haiku-5-5")
    monkeypatch.setattr(s, "llm_middle_models", "claude-sonnet-5-5")
    monkeypatch.setattr(s, "llm_provider", "anthropic")
    monkeypatch.setattr(s, "llm_model", "claude-opus-5-5")
    monkeypatch.setattr(s, "llm_routes", "")
    monkeypatch.setattr(s, "llm_escalate_tool", True)
    monkeypatch.setattr(routing, "last_fallback", None)
    return s


@pytest.fixture
def box(monkeypatch):
    """One tool that adds an expense and counts how often it really ran."""
    ran = []

    async def add(a):
        ran.append(a)
        return f"added {a['what']}"

    spec = ToolSpec("add_expense", "Add an expense", {"type": "object", "properties": {"what": {"type": "string"}}}, add)
    monkeypatch.setattr(tools, "toolbox", lambda: {"add_expense": spec})
    return ran


class Model:
    """A fake model that runs a script: tool calls to make, then a reply (or an exception)."""

    def __init__(self, model, script, seen):
        self.name, self.model, self.script, self.seen = "fake", model, script, seen

    def user_message(self, text, images=None):
        return {"role": "user", "content": text}

    async def run(self, system, context, messages, tools, execute, max_steps=12, emit=None):
        self.seen.append({"model": self.model, "tools": [t.name for t in tools], "context": context})
        calls = []
        for name, args in self.script.get("calls", []):
            calls.append({"name": name, "input": args, "result": await execute(name, args)})
        if "raise" in self.script:
            raise self.script["raise"]
        return TurnResult(text=self.script.get("reply", ""), messages=messages, tool_calls=calls)


def wire(monkeypatch, scripts, seen):
    monkeypatch.setattr(brain, "local_provider", lambda: Model("claude-haiku-5-5", scripts["haiku"], seen))
    monkeypatch.setattr(brain, "middle_provider", lambda rung: Model(rung.model, scripts["sonnet"], seen))
    monkeypatch.setattr(brain, "get_provider", lambda: Model("claude-opus-5-5", scripts["opus"], seen))


def test_plan_is_deterministic(ladder, monkeypatch):
    names = lambda task, tier="frontier", img=False: [r.model for r in routing.plan(task, tier, img)]  # noqa: E731
    assert names("capture", "local") == ["claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5"]
    assert names("chat") == ["claude-opus-5-5"]
    monkeypatch.setattr(ladder, "llm_routes", "chat=local,brief=middle")
    assert names("chat") == ["claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5"]
    assert names("brief", "local") == ["claude-sonnet-5-5", "claude-opus-5-5"]
    # An Ollama model that can't read photos is skipped for a photo, but kept for text.
    monkeypatch.setattr(ladder, "llm_local_provider", "ollama")
    monkeypatch.setattr(ladder, "llm_local_model", "qwen3:8b")
    assert names("chat", img=True) == ["claude-sonnet-5-5", "claude-opus-5-5"]
    assert names("chat")[0] == "qwen3:8b"
    assert routing.parse_model("ollama:qwen3:14b") == ("ollama", "qwen3:14b")
    assert routing.label("claude-sonnet-5-5") == "Sonnet 5.5" and routing.label("qwen3:8b") == "qwen3:8b"


def test_small_model_answers_when_it_can(ladder, box, monkeypatch):
    seen = []
    wire(monkeypatch, {"haiku": {"calls": [("add_expense", {"what": "lunch"})], "reply": "Added lunch."},
                       "sonnet": {}, "opus": {}}, seen)
    out = asyncio.run(brain.chat("lunch 250", persist=False, task="capture", tier="local"))
    assert out["model"] == "claude-haiku-5-5" and out["model_label"] == "Haiku 5.5" and out["handoffs"] == []
    assert [s["model"] for s in seen] == ["claude-haiku-5-5"]
    assert "escalate" in seen[0]["tools"]


def test_escalate_climbs_one_rung_without_repeating_work(ladder, box, monkeypatch):
    seen = []
    wire(monkeypatch, {
        "haiku": {"calls": [("add_expense", {"what": "lunch"}), ("escalate", {"reason": "not sure which card"})]},
        "sonnet": {"calls": [("add_expense", {"what": "lunch"})], "reply": "Added lunch on the blue card."},
        "opus": {}}, seen)
    out = asyncio.run(brain.chat("lunch 250 on the card", persist=False, task="capture", tier="local"))
    assert out["reply"] == "Added lunch on the blue card." and out["model"] == "claude-sonnet-5-5"
    assert out["handoffs"] == [{"model": "claude-haiku-5-5", "label": "Haiku 5.5", "to": "claude-sonnet-5-5",
                                "to_label": "Sonnet 5.5", "reason": "asked for help: not sure which card"}]
    assert box == [{"what": "lunch"}]  # Sonnet's identical call got Haiku's result, not a second expense
    assert "Do not repeat them" in seen[1]["context"] and "add_expense" in seen[1]["context"]
    assert [c["name"] for c in out["tool_calls"]] == ["add_expense"]
    assert routing.last_fallback["from"] == "claude-haiku-5-5" and routing.last_fallback["to"] == "claude-sonnet-5-5"


def test_climbs_to_the_frontier_which_has_no_escalate_tool(ladder, box, monkeypatch):
    seen = []
    wire(monkeypatch, {"haiku": {"raise": LocalFailed("tool call add_expense failed: bad amount")},
                       "sonnet": {"reply": ""},  # an empty reply counts as a failure below the frontier
                       "opus": {"reply": "Done."}}, seen)
    out = asyncio.run(brain.chat("hard one", persist=False, task="capture", tier="local"))
    assert out["model"] == "claude-opus-5-5" and [h["reason"] for h in out["handoffs"]] == [
        "tool call add_expense failed: bad amount", "empty reply"]
    assert "escalate" not in seen[-1]["tools"]


def test_frontier_failure_is_an_error(ladder, box, monkeypatch):
    wire(monkeypatch, {"haiku": {}, "sonnet": {}, "opus": {"raise": RuntimeError("no key")}}, [])
    with pytest.raises(RuntimeError, match="no key"):
        asyncio.run(brain.chat("hi", persist=False))


def test_escalate_tool_can_be_turned_off(ladder, box, monkeypatch):
    monkeypatch.setattr(ladder, "llm_escalate_tool", False)
    seen = []
    wire(monkeypatch, {"haiku": {"reply": "ok"}, "sonnet": {}, "opus": {}}, seen)
    asyncio.run(brain.chat("hi", persist=False, task="capture", tier="local"))
    assert "escalate" not in seen[0]["tools"]


def test_route_preview(ladder, monkeypatch):
    monkeypatch.setattr(ladder, "llm_routes", "chat=local")
    with TestClient(app) as c:
        r = c.get("/api/brain/route", params={"task": "chat"}).json()
        assert [m["label"] for m in r["models"]] == ["Haiku 5.5", "Sonnet 5.5", "Opus 5.5"]
        assert r["escalate_tool"] is True
        models = c.get("/api/brain/models").json()
        assert [m["level"] for m in models["ladder"]] == ["local", "middle", "frontier"]


def test_models_lists_every_model_and_the_last_answer(ladder, box, monkeypatch):
    monkeypatch.setattr(routing, "seen", {})
    monkeypatch.setattr(routing, "last_used", {})
    monkeypatch.setattr(ladder, "llm_routes", "chat=local")
    wire(monkeypatch, {"haiku": {"calls": [("escalate", {"reason": "unsure"})]}, "sonnet": {"reply": "ok"}, "opus": {}}, [])
    asyncio.run(brain.chat("hi", persist=False))
    with TestClient(app) as c:
        m = c.get("/api/brain/models").json()
    assert [r["label"] for r in m["ladder"]] == ["Haiku 5.5", "Sonnet 5.5", "Opus 5.5"]
    chat = next(t for t in m["tasks"] if t["task"] == "chat")
    assert chat["models"] == ["Haiku 5.5", "Sonnet 5.5", "Opus 5.5"]
    assert chat["last"]["label"] == "Sonnet 5.5" and chat["last"]["handoffs"] == 1
    assert m["last_answer"]["task"] == "chat" and "embed" in m
