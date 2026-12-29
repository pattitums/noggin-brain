"""A local model on Ollama, used by the local tier for easy jobs.

Uses Ollama's own /api/chat (not the OpenAI-style /v1) because only it lets each request set
the context length and turn thinking off. Strict by design: a failed or unknown tool call,
an empty reply or running out of steps raises LocalFailed, and the brain hands the job to the
frontier model instead of letting a small model muddle on."""

import json
import re

import httpx

from ...config import get_settings
from .base import Image, LocalFailed, TextSink, Tool, ToolExecutor, TurnResult

THINK = re.compile(r"<think>.*?</think>", re.S)


class OllamaProvider:
    name = "ollama"

    def __init__(self, model: str | None = None) -> None:
        s = get_settings()
        self.url = s.llm_local_url.rstrip("/")
        self.model = model or s.llm_local_model
        self.context = s.llm_local_context
        self.think = s.llm_local_think.strip().lower()
        self.timeout = s.llm_local_timeout
        self.transport: httpx.AsyncBaseTransport | None = None  # tests swap in a mock

    def user_message(self, text: str, images: list[Image] | None = None) -> dict:
        msg = {"role": "user", "content": text or "(see image)"}
        if images:
            msg["images"] = [i.data for i in images]
        return msg

    async def run(self, system: str, context: str, messages: list[dict], tools: list[Tool],
                  execute: ToolExecutor, max_steps: int = 12, emit: TextSink | None = None) -> TurnResult:
        tool_defs = [{"type": "function", "function": {"name": t.name, "description": t.description,
                                                       "parameters": t.input_schema}} for t in tools]
        calls: list[dict] = []
        async with httpx.AsyncClient(timeout=self.timeout, transport=self.transport) as c:
            for _ in range(max_steps):
                body = {
                    "model": self.model,
                    "messages": [{"role": "system", "content": system + "\n\n" + context}] + messages,
                    "stream": bool(emit),
                    "options": {"num_ctx": self.context},
                }
                if self.think in ("true", "false"):
                    body["think"] = self.think == "true"
                if tool_defs:
                    body["tools"] = tool_defs
                if emit:
                    msg = await self._stream(c, body, emit, calls)
                else:
                    r = await c.post(f"{self.url}/api/chat", json=body)
                    if r.status_code >= 400:
                        raise LocalFailed(f"Ollama answered {r.status_code}: {r.text[:200]}", calls)
                    msg = r.json().get("message") or {}
                messages.append({k: v for k, v in msg.items() if k in ("role", "content", "tool_calls")})
                text = THINK.sub("", msg.get("content") or "").strip()
                if not msg.get("tool_calls"):
                    if not text:
                        raise LocalFailed("the local model gave an empty reply", calls)
                    return TurnResult(text=text, messages=messages, tool_calls=calls)
                for tc in msg["tool_calls"]:
                    fn = tc.get("function") or {}
                    name, args = fn.get("name", ""), fn.get("arguments") or {}
                    try:
                        if isinstance(args, str):
                            args = json.loads(args)
                        out = await execute(name, args)
                    except Exception as e:
                        raise LocalFailed(f"tool call {name} failed: {e}", calls) from e
                    calls.append({"name": name, "input": args, "result": out[:2000], "ok": True})
                    messages.append({"role": "tool", "tool_name": name, "content": out})
        raise LocalFailed(f"no answer after {max_steps} steps", calls)


    async def _stream(self, c: httpx.AsyncClient, body: dict, emit: TextSink, calls: list[dict]) -> dict:
        """One streamed request (Ollama sends a JSON line per piece). Text inside <think> tags is
        held back, so only the answer is shown. Returns the whole message."""
        content, tool_calls, shown = "", [], 0
        async with c.stream("POST", f"{self.url}/api/chat", json=body) as r:
            if r.status_code >= 400:
                await r.aread()
                raise LocalFailed(f"Ollama answered {r.status_code}: {r.text[:200]}", calls)
            async for line in r.aiter_lines():
                if not line.strip():
                    continue
                part = json.loads(line)
                if part.get("error"):
                    raise LocalFailed(f"Ollama: {part['error']}"[:300], calls)
                m = part.get("message") or {}
                tool_calls += m.get("tool_calls") or []
                if m.get("content"):
                    content += m["content"]
                    visible = _visible(content)
                    if len(visible) > shown:
                        await emit(visible[shown:])
                        shown = len(visible)
        msg = {"role": "assistant", "content": content}
        if tool_calls:
            msg["tool_calls"] = tool_calls
        return msg


def _visible(text: str) -> str:
    """The part of a reply so far that is safe to show: no finished or still-open <think> block,
    and not a trailing fragment that may be the start of a "<think>" tag."""
    text = THINK.sub("", text).lstrip()
    if "<think>" in text:
        return text[:text.index("<think>")]
    for n in range(len("<think>") - 1, 0, -1):
        if text.endswith("<think>"[:n]):
            return text[:-n]
    return text


async def status() -> dict:
    """The local tier's settings and, for Ollama, whether it is reachable and the model pulled."""
    s = get_settings()
    kind = s.llm_local_provider.strip().lower()
    out = {"provider": kind, "model": s.llm_local_model, "enabled": bool(s.llm_local_model)}
    if kind != "ollama":  # a cloud host: not checked here; last_fallback shows if it fails
        if kind == "openai_compat":
            out["url"] = s.llm_local_url
        return out
    out["url"] = s.llm_local_url
    try:
        async with httpx.AsyncClient(timeout=3) as c:
            r = await c.get(s.llm_local_url.rstrip("/") + "/api/tags")
            r.raise_for_status()
        names = {m.get("name") for m in r.json().get("models", [])}
        want = s.llm_local_model
        out.update(reachable=True, installed=bool(want) and (want in names or f"{want}:latest" in names),
                   models=sorted(n for n in names if n))
    except Exception as e:
        out.update(reachable=False, installed=False, error=str(e)[:200])
    return out
