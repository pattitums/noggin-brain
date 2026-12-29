"""Runs the Claude tool loop against a mocked HTTP transport (no network, no key)."""

import asyncio
import json

import anthropic
import httpx2 as httpx

from app.core.brain.providers.anthropic_provider import AnthropicProvider
from app.core.brain.providers.base import Tool


def _msg(content, stop):
    return {"id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-6",
            "content": content, "stop_reason": stop, "stop_sequence": None,
            "usage": {"input_tokens": 1, "output_tokens": 1}}


def test_tool_loop():
    replies = iter([
        _msg([{"type": "tool_use", "id": "tu_1", "name": "recall", "input": {"query": "Bea"}}], "tool_use"),
        _msg([{"type": "text", "text": "Bea is your sister."}], "end_turn"),
    ])
    sent = []

    def handler(request: httpx.Request):
        sent.append(json.loads(request.content))
        return httpx.Response(200, json=next(replies))

    p = AnthropicProvider()
    p.client = anthropic.AsyncAnthropic(api_key="test", http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))

    async def execute(name, args):
        return "memory: My sister is Bea"

    tools = [Tool("recall", "search memory", {"type": "object", "properties": {"query": {"type": "string"}}})]
    res = asyncio.run(p.run("sys", "ctx", [{"role": "user", "content": "who is Bea?"}], tools, execute))

    assert res.text == "Bea is your sister."
    assert res.tool_calls[0]["name"] == "recall"
    assert sent[0]["model"] == "claude-opus-5-6" and sent[0]["fallbacks"] == "default"
    assert sent[1]["messages"][-1]["content"][0]["type"] == "tool_result"


def test_system_prompt_stays_fixed_and_context_goes_in_the_turn():
    """Thinking blocks are bound to the system prompt, so the per-turn context must not change it."""
    sent, betas = [], []

    def handler(request: httpx.Request):
        sent.append(json.loads(request.content))
        betas.append(request.headers.get("anthropic-beta", ""))
        return httpx.Response(200, json=_msg([{"type": "text", "text": "ok"}], "end_turn"))

    p = AnthropicProvider()
    p.client = anthropic.AsyncAnthropic(api_key="test", http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))

    async def execute(name, args):
        return ""

    history = [{"role": "user", "content": "hi"}]
    res = asyncio.run(p.run("sys", "Current time: 09:00", history, [], execute))
    history = res.messages + [{"role": "user", "content": "again"}]
    asyncio.run(p.run("sys", "Current time: 09:05", history, [], execute))

    assert sent[0]["system"] == sent[1]["system"] == [{"type": "text", "text": "sys", "cache_control": {"type": "ephemeral"}}]
    first, second = sent[1]["messages"][0], sent[1]["messages"][2]
    assert first["content"][0]["text"] == "<context>\nCurrent time: 09:00\n</context>"  # earlier turn unchanged
    assert second["content"][0]["text"] == "<context>\nCurrent time: 09:05\n</context>"
    assert second["content"][1] == {"type": "text", "text": "again"}
    assert sent[0]["thinking"]["block_binding"] == {"prefix_mismatch_behavior": "drop_block"}
    assert "thinking-binding-controls-2026-08-01" in betas[0] and "server-side-fallback-2026-07-01" in betas[0]


def _provider(replies):
    def handler(request: httpx.Request):
        return httpx.Response(200, json=next(replies))
    p = AnthropicProvider()
    p.client = anthropic.AsyncAnthropic(api_key="test", http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    return p


def test_failed_tool_is_marked_and_the_model_hears_why():
    replies = iter([
        _msg([{"type": "tool_use", "id": "tu_1", "name": "todoist_update", "input": {"task_id": "1"}}], "tool_use"),
        _msg([{"type": "text", "text": "That didn't go through."}], "end_turn"),
    ])

    async def execute(name, args):
        raise RuntimeError("Todoist 404: task not found")

    res = asyncio.run(_provider(replies).run("sys", "", [{"role": "user", "content": "move it"}], [], execute))
    call = res.tool_calls[0]
    assert call["ok"] is False and "404" in call["error"] and res.stopped is None
    assert res.messages[2]["content"][0]["is_error"] is True


def test_running_out_of_steps_is_reported():
    step = _msg([{"type": "tool_use", "id": "tu_1", "name": "todoist_complete", "input": {"task_id": "1"}}], "tool_use")
    replies = iter([step, step])

    async def execute(name, args):
        return "ok"

    res = asyncio.run(_provider(replies).run("sys", "", [{"role": "user", "content": "do all"}], [], execute, max_steps=2))
    assert res.stopped == "steps" and [c["ok"] for c in res.tool_calls] == [True, True]
