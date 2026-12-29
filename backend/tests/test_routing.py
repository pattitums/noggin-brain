"""Local and frontier tiers: which model a job uses, the Ollama tool loop, and falling back."""

import asyncio
import json

import httpx
import pytest

from app.core.brain import brain, routing
from app.core.brain.providers.base import Tool, TurnResult
from app.core.brain.providers.ollama import OllamaProvider
from app.core.config import get_settings


@pytest.fixture
def local(monkeypatch):
    """Turns the local tier on with a made-up model."""
    s = get_settings()
    monkeypatch.setattr(s, "llm_local_model", "small:1b")
    monkeypatch.setattr(s, "llm_local_think", "false")
    monkeypatch.setattr(s, "llm_routes", "")
    monkeypatch.setattr(routing, "last_fallback", None)
    return s


class Frontier:
    name, model = "fake", "frontier-model"

    def __init__(self):
        self.systems = []

    def user_message(self, text, images=None):
        return {"role": "user", "content": text}

    async def run(self, system, context, messages, tools, execute, max_steps=12):
        self.systems.append(system + context)
        return TurnResult(text="done by frontier", messages=messages, tool_calls=[])


def ollama_with(replies, sent):
    def handler(request):
        sent.append(json.loads(request.content))
        r = next(replies)
        return r if isinstance(r, httpx.Response) else httpx.Response(200, json={"message": r})

    p = OllamaProvider()
    p.transport = httpx.MockTransport(handler)
    return p


def test_pick(local, monkeypatch):
    assert routing.pick("capture", "local") == "local"
    assert routing.pick("chat") == "frontier"
    assert routing.pick("capture", "local", has_images=True) == "frontier"  # small model can't read images
    monkeypatch.setattr(local, "llm_routes", "capture=frontier, chat=local, bad=nowhere")
    assert routing.pick("capture", "local") == "frontier" and routing.pick("chat") == "local"
    assert routing.routes() == {"capture": "frontier", "chat": "local"}
    monkeypatch.setattr(local, "llm_local_model", "")
    assert routing.pick("chat") == "frontier"  # no local model: everything on the frontier


def test_ollama_tool_loop(local):
    sent = []
    p = ollama_with(iter([
        {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "recall", "arguments": {"query": "Bea"}}}]},
        {"role": "assistant", "content": "<think>hmm</think>Bea is your sister."},
    ]), sent)

    async def execute(name, args):
        return "memory: My sister is Bea"

    tools = [Tool("recall", "search memory", {"type": "object", "properties": {"query": {"type": "string"}}})]
    res = asyncio.run(p.run("sys", "ctx", [p.user_message("who is Bea?")], tools, execute))
    assert res.text == "Bea is your sister."
    assert res.tool_calls[0]["name"] == "recall"
    assert sent[0]["model"] == "small:1b" and sent[0]["options"]["num_ctx"] == 16384 and sent[0]["think"] is False
    assert sent[1]["messages"][-1] == {"role": "tool", "tool_name": "recall", "content": "memory: My sister is Bea"}


def test_falls_back_when_ollama_is_down(local, monkeypatch):
    frontier = Frontier()

    class Down(OllamaProvider):
        async def run(self, *a, **k):
            raise httpx.ConnectError("All connection attempts failed")

    monkeypatch.setattr(brain, "local_provider", Down)
    monkeypatch.setattr(brain, "get_provider", lambda: frontier)
    out = asyncio.run(brain.chat("lunch 250", persist=False, task="capture", tier="local"))
    assert out["reply"] == "done by frontier" and out["model"] == "frontier-model"
    assert routing.last_fallback["task"] == "capture" and "connection" in routing.last_fallback["reason"]


def test_falls_back_after_a_bad_tool_call_without_repeating_work(local, monkeypatch):
    frontier = Frontier()
    p = ollama_with(iter([
        {"role": "assistant", "content": "", "tool_calls": [
            {"function": {"name": "remember", "arguments": {"text": "Lunch was 250"}}},
            {"function": {"name": "no_such_tool", "arguments": {}}},
        ]},
    ]), [])
    monkeypatch.setattr(brain, "local_provider", lambda: p)
    monkeypatch.setattr(brain, "get_provider", lambda: frontier)
    out = asyncio.run(brain.chat("lunch 250", persist=False, task="capture", tier="local"))
    assert out["model"] == "frontier-model"
    assert "no_such_tool" in routing.last_fallback["reason"]
    assert "Do not repeat them" in frontier.systems[0] and "remember" in frontier.systems[0]


def test_write_uses_local_model(local, monkeypatch):
    p = ollama_with(iter([{"role": "assistant", "content": "Good morning. Two events today."}]), [])
    monkeypatch.setattr(brain, "local_provider", lambda: p)
    monkeypatch.setattr(brain, "get_provider", lambda: pytest.fail("frontier should not be called"))
    assert asyncio.run(brain.write("Write the brief", "{}", task="brief", tier="local")) == "Good morning. Two events today."


def test_missing_model_falls_back(local, monkeypatch):
    p = ollama_with(iter([httpx.Response(404, json={"error": "model 'small:1b' not found"})]), [])
    monkeypatch.setattr(brain, "local_provider", lambda: p)
    monkeypatch.setattr(brain, "get_provider", lambda: Frontier())
    assert asyncio.run(brain.write("Write", "{}", tier="local")) == "done by frontier"
    assert "404" in routing.last_fallback["reason"]


def test_cloud_easy_tier_picks_provider(local, monkeypatch):
    from app.core.brain.providers.anthropic_provider import AnthropicProvider
    from app.core.brain.providers.openai_compat import OpenAICompatProvider

    monkeypatch.setattr(local, "llm_local_provider", "anthropic")
    monkeypatch.setattr(local, "llm_local_model", "claude-haiku-5-5")
    p = brain.local_provider()
    assert isinstance(p, AnthropicProvider) and p.model == "claude-haiku-5-5" and p.effort == "low" and p.strict
    assert routing.pick("capture", "local", has_images=True) == "local"  # Claude reads photos

    monkeypatch.setattr(local, "llm_local_provider", "openai_compat")
    monkeypatch.setattr(local, "llm_local_url", "https://llm.example.com/v1")
    p = brain.local_provider()
    assert isinstance(p, OpenAICompatProvider) and p.base_url == "https://llm.example.com/v1" and p.strict


def test_haiku_easy_tier_falls_back_after_failed_tool(local, monkeypatch):
    import anthropic
    import httpx2

    from app.core.brain.providers.anthropic_provider import AnthropicProvider

    monkeypatch.setattr(local, "llm_local_provider", "anthropic")
    monkeypatch.setattr(local, "llm_local_model", "claude-haiku-5-5")
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        return httpx2.Response(200, json={
            "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-haiku-5-5",
            "content": [{"type": "tool_use", "id": "tu_1", "name": "no_such_tool", "input": {}}],
            "stop_reason": "tool_use", "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}})

    def haiku():
        p = AnthropicProvider(model=local.llm_local_model, effort="low", strict=True)
        p.client = anthropic.AsyncAnthropic(api_key="test", http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler)))
        return p

    monkeypatch.setattr(brain, "local_provider", haiku)
    monkeypatch.setattr(brain, "get_provider", lambda: Frontier())
    out = asyncio.run(brain.chat("lunch 250", persist=False, task="capture", tier="local"))
    assert out["model"] == "frontier-model" and "no_such_tool" in routing.last_fallback["reason"]
    assert sent[0]["model"] == "claude-haiku-5-5" and "fallbacks" not in sent[0]  # Haiku has no server-side fallback
    assert sent[0]["output_config"] == {"effort": "low"}


def test_openai_compat_easy_tier_falls_back_on_error(local, monkeypatch):
    from app.core.brain.providers.openai_compat import OpenAICompatProvider

    monkeypatch.setattr(local, "llm_local_provider", "openai_compat")
    monkeypatch.setattr(local, "llm_local_url", "https://llm.example.com/v1")

    def host():
        p = OpenAICompatProvider(base_url=local.llm_local_url, api_key="k", model="small", strict=True)
        p.transport = httpx.MockTransport(lambda r: httpx.Response(429, json={"error": "rate limited"}))
        return p

    monkeypatch.setattr(brain, "local_provider", host)
    monkeypatch.setattr(brain, "get_provider", lambda: Frontier())
    assert asyncio.run(brain.write("Write", "{}", tier="local")) == "done by frontier"
    assert "429" in routing.last_fallback["reason"]


def test_chat_lists_failed_writes_and_says_when_it_stopped_early(monkeypatch):
    class Cut(Frontier):
        async def run(self, system, context, messages, tools, execute, max_steps=12):
            calls = [{"name": "todoist_add", "input": {}, "result": "{}", "ok": True},
                     {"name": "todoist_update", "input": {}, "result": "Error: Todoist 404", "ok": False,
                      "error": "Todoist 404"}]
            return TurnResult(text="Added one task.", messages=messages, tool_calls=calls, stopped="steps")

    monkeypatch.setattr(brain, "get_provider", lambda: Cut())
    out = asyncio.run(brain.chat("add and move", persist=False))
    assert out["failed"] == [{"name": "todoist_update", "error": "Todoist 404"}]
    assert out["stopped"] == "steps"
    assert out["reply"].startswith("Added one task.\n\n(I stopped before finishing")
