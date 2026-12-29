"""Brain replies streamed as they are written: the providers' streaming paths, the brain's
events and the /api/brain/chat/stream route. No network: every model is a mocked transport."""

import asyncio
import json

import anthropic
import httpx2
import httpx
from fastapi.testclient import TestClient

from app.core.brain import brain
from app.core.brain.providers.anthropic_provider import AnthropicProvider
from app.core.brain.providers.base import LocalFailed, Tool, TurnResult
from app.core.brain.providers.ollama import OllamaProvider, _visible
from app.core.brain.providers.openai_compat import OpenAICompatProvider
from app.main import app

RECALL = [Tool("recall", "search memory", {"type": "object", "properties": {"query": {"type": "string"}}})]


def _sse(events: list[dict]) -> bytes:
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode()


def _claude_turn(blocks: list[dict], stop: str) -> bytes:
    """A streamed Messages API reply: text blocks arrive in pieces, tool_use blocks as JSON."""
    ev = [{"type": "message_start", "message": {"id": "msg_1", "type": "message", "role": "assistant",
                                                "model": "claude-opus-5-5", "content": [], "stop_reason": None,
                                                "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 0}}}]
    for i, b in enumerate(blocks):
        if b["type"] == "text":
            ev.append({"type": "content_block_start", "index": i, "content_block": {"type": "text", "text": ""}})
            for piece in b["pieces"]:
                ev.append({"type": "content_block_delta", "index": i, "delta": {"type": "text_delta", "text": piece}})
        else:
            ev.append({"type": "content_block_start", "index": i,
                       "content_block": {"type": "tool_use", "id": b["id"], "name": b["name"], "input": {}}})
            ev.append({"type": "content_block_delta", "index": i,
                       "delta": {"type": "input_json_delta", "partial_json": json.dumps(b["input"])}})
        ev.append({"type": "content_block_stop", "index": i})
    ev.append({"type": "message_delta", "delta": {"stop_reason": stop, "stop_sequence": None}, "usage": {"output_tokens": 5}})
    ev.append({"type": "message_stop"})
    return _sse(ev)


def test_anthropic_streams_text_and_runs_tools():
    replies = iter([
        _claude_turn([{"type": "tool_use", "id": "tu_1", "name": "recall", "input": {"query": "Bea"}}], "tool_use"),
        _claude_turn([{"type": "text", "pieces": ["Bea is ", "your sister."]}], "end_turn"),
    ])
    sent = []

    def handler(request: httpx2.Request):
        sent.append(json.loads(request.content))
        return httpx2.Response(200, content=next(replies), headers={"content-type": "text/event-stream"})

    p = AnthropicProvider()
    p.client = anthropic.AsyncAnthropic(api_key="test", http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler)))
    pieces = []

    async def emit(text):
        pieces.append(text)

    async def execute(name, args):
        return "memory: My sister is Bea"

    res = asyncio.run(p.run("sys", "ctx", [{"role": "user", "content": "who is Bea?"}], RECALL, execute, emit=emit))
    assert pieces == ["Bea is ", "your sister."]
    assert res.text == "Bea is your sister."
    assert res.tool_calls[0]["input"] == {"query": "Bea"}
    assert all(s["stream"] for s in sent) and sent[0]["fallbacks"] == "default"
    assert sent[1]["messages"][-1]["content"][0]["type"] == "tool_result"


def _openai_chunks(*deltas: dict) -> bytes:
    lines = [f"data: {json.dumps({'choices': [{'index': 0, 'delta': d}]})}\n\n" for d in deltas]
    return ("".join(lines) + "data: [DONE]\n\n").encode()


def test_openai_compat_streams_and_pieces_tool_calls_together():
    replies = iter([
        _openai_chunks({"role": "assistant", "tool_calls": [{"index": 0, "id": "c1", "type": "function",
                                                             "function": {"name": "recall", "arguments": ""}}]},
                       {"tool_calls": [{"index": 0, "function": {"arguments": "{\"query\": "}}]},
                       {"tool_calls": [{"index": 0, "function": {"arguments": "\"Bea\"}"}}]}),
        _openai_chunks({"role": "assistant", "content": "Bea is "}, {"content": "your sister."}),
    ])
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        return httpx.Response(200, content=next(replies), headers={"content-type": "text/event-stream"})

    p = OpenAICompatProvider(base_url="http://llm.test/v1", api_key="", model="m")
    p.transport = httpx.MockTransport(handler)
    pieces, ran = [], []

    async def emit(text):
        pieces.append(text)

    async def execute(name, args):
        ran.append((name, args))
        return "memory: My sister is Bea"

    res = asyncio.run(p.run("sys", "ctx", [{"role": "user", "content": "who is Bea?"}], RECALL, execute, emit=emit))
    assert ran == [("recall", {"query": "Bea"})]
    assert pieces == ["Bea is ", "your sister."] and res.text == "Bea is your sister."
    assert sent[0]["stream"] is True
    assert sent[1]["messages"][-2]["tool_calls"][0]["function"]["arguments"] == "{\"query\": \"Bea\"}"


def test_ollama_streams_without_think_blocks(monkeypatch):
    from app.core.config import get_settings
    s = get_settings()
    monkeypatch.setattr(s, "llm_local_model", "qwen3:8b")
    lines = [{"message": {"role": "assistant", "content": c}, "done": False}
             for c in ["<thi", "nk>hmm</think>", "Lunch ", "<", "logged."]] + [{"message": {"content": ""}, "done": True}]
    body = "".join(json.dumps(x) + "\n" for x in lines).encode()
    p = OllamaProvider()
    p.transport = httpx.MockTransport(lambda r: httpx.Response(200, content=body))
    pieces = []

    async def emit(text):
        pieces.append(text)

    async def execute(name, args):
        return ""

    res = asyncio.run(p.run("sys", "ctx", [{"role": "user", "content": "lunch 250"}], [], execute, emit=emit))
    assert "".join(pieces) == "Lunch <logged." == res.text
    assert all("think" not in x for x in pieces)


def test_visible_holds_back_think():
    assert _visible("<think>a") == ""
    assert _visible("Hi <th") == "Hi "
    assert _visible("<think>a</think> Hi") == "Hi"


class Streamer:
    """A provider that writes its reply in two pieces after one tool call."""
    name = "fake"
    model = "fake-1"

    def user_message(self, text, images=None):
        return {"role": "user", "content": text}

    async def run(self, system, context, messages, tools, execute, max_steps=12, emit=None):
        out = await execute("remember", {"text": "My sister is Bea", "kind": "person"})
        for piece in ["Noted, ", "Bea."]:
            if emit:
                await emit(piece)
        messages.append({"role": "assistant", "content": "Noted, Bea."})
        return TurnResult(text="Noted, Bea.", messages=messages, tool_calls=[{"name": "remember", "input": {}, "result": out}])


def _events(response) -> list[dict]:
    return [json.loads(line[5:]) for line in response.text.split("\n") if line.startswith("data:")]


def test_stream_route_sends_events_and_saves_the_chat(monkeypatch):
    monkeypatch.setattr(brain, "get_provider", lambda: Streamer())
    with TestClient(app) as c:
        r = c.post("/api/brain/chat/stream", json={"message": "My sister is Bea"})
        assert r.headers["content-type"].startswith("text/event-stream")
        assert r.headers["x-accel-buffering"] == "no"
        ev = _events(r)
        assert [e["type"] for e in ev] == ["start", "model", "tool", "tool_done", "text", "text", "done"]
        assert ev[2]["name"] == "remember" and ev[3]["ok"] is True
        done = ev[-1]
        assert done["reply"] == "Noted, Bea." and done["conversation_id"] == ev[0]["conversation_id"]
        chat = c.get(f"/api/brain/chats/{done['conversation_id']}").json()
        assert chat["messages"][-1]["text"] == "Noted, Bea."


def test_stream_route_reports_errors(monkeypatch):
    class Broken(Streamer):
        async def run(self, *a, **k):
            raise RuntimeError("no key")

    monkeypatch.setattr(brain, "get_provider", lambda: Broken())
    with TestClient(app) as c:
        ev = _events(c.post("/api/brain/chat/stream", json={"message": "hi"}))
    assert ev[-1]["type"] == "error" and "no key" in ev[-1]["error"]


def test_restart_when_the_easy_tier_hands_over(monkeypatch):
    class Quitter(Streamer):
        async def run(self, system, context, messages, tools, execute, max_steps=12, emit=None):
            await emit("Half an ans")
            raise LocalFailed("gave up")

    from app.core.config import get_settings
    monkeypatch.setattr(get_settings(), "llm_local_model", "small")
    monkeypatch.setattr(brain, "local_provider", lambda: Quitter())
    monkeypatch.setattr(brain, "get_provider", lambda: Streamer())
    events = []

    async def on_event(ev):
        events.append(ev)

    out = asyncio.run(brain.chat("note this", persist=False, task="capture", tier="local", on_event=on_event))
    assert out["reply"] == "Noted, Bea."
    assert [e["type"] for e in events] == ["model", "text", "restart", "model", "tool", "tool_done", "text", "text"]
    assert events[2]["reason"] == "gave up" and out["handoffs"][0]["reason"] == "gave up"
