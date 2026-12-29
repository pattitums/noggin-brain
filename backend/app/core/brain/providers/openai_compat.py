"""Any OpenAI-style /chat/completions server: OpenAI, Ollama, LM Studio,
OpenRouter, vLLM... Lets the brain run on a non-Claude or fully local model."""

import json

import httpx

from ...config import get_settings
from .base import Image, LocalFailed, TextSink, Tool, ToolExecutor, TurnResult


class OpenAICompatProvider:
    name = "openai_compat"

    def __init__(self, base_url: str | None = None, api_key: str | None = None, model: str | None = None,
                 strict: bool = False) -> None:
        s = get_settings()
        self.base_url = (base_url or s.openai_compat_base_url).rstrip("/")
        self.api_key = s.openai_compat_api_key if api_key is None else api_key
        self.model = model or s.llm_model
        # Strict (the easy tier): errors and failed tool calls raise LocalFailed so the frontier takes over.
        self.strict = strict
        self.timeout = s.llm_local_timeout if strict else 180
        self.transport: httpx.AsyncBaseTransport | None = None  # tests swap in a mock

    def user_message(self, text: str, images: list[Image] | None = None) -> dict:
        if not images:
            return {"role": "user", "content": text}
        parts = [{"type": "image_url", "image_url": {"url": f"data:{i.media_type};base64,{i.data}"}} for i in images]
        return {"role": "user", "content": [{"type": "text", "text": text or "(see image)"}] + parts}

    async def run(self, system: str, context: str, messages: list[dict], tools: list[Tool],
                  execute: ToolExecutor, max_steps: int = 12, emit: TextSink | None = None) -> TurnResult:
        tool_defs = [{"type": "function", "function": {"name": t.name, "description": t.description,
                                                       "parameters": t.input_schema}} for t in tools]
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        calls: list[dict] = []
        text, finished = "", False
        async with httpx.AsyncClient(timeout=self.timeout, headers=headers, transport=self.transport) as c:
            for _ in range(max_steps):
                body = {
                    "model": self.model,
                    "messages": [{"role": "system", "content": system + "\n\n" + context}] + messages,
                }
                if tool_defs:
                    body["tools"] = tool_defs
                if emit:
                    msg = await self._stream(c, body, emit, calls)
                else:
                    r = await c.post(f"{self.base_url}/chat/completions", json=body)
                    self._check(r, calls)
                    msg = r.json()["choices"][0]["message"]
                messages.append({k: v for k, v in msg.items() if k in ("role", "content", "tool_calls")})
                text = msg.get("content") or ""
                if not msg.get("tool_calls"):
                    finished = True
                    break
                for tc in msg["tool_calls"]:
                    fn = tc["function"]
                    args, call = {}, {"ok": True}
                    try:
                        args = json.loads(fn.get("arguments") or "{}")
                        out = await execute(fn["name"], args)
                    except Exception as e:
                        if self.strict:
                            raise LocalFailed(f"tool call {fn.get('name')} failed: {e}", calls) from e
                        out = f"Error: {e}"
                        call = {"ok": False, "error": str(e)[:500]}
                    calls.append({"name": fn["name"], "input": args, "result": out[:2000], **call})
                    messages.append({"role": "tool", "tool_call_id": tc["id"], "content": out})
        if self.strict and not finished:
            raise LocalFailed(f"no answer after {max_steps} steps", calls)
        if self.strict and not text.strip():
            raise LocalFailed("empty reply", calls)
        return TurnResult(text=text, messages=messages, tool_calls=calls, stopped=None if finished else "steps")

    def _check(self, r: httpx.Response, calls: list[dict]) -> None:
        if self.strict and r.status_code >= 400:
            raise LocalFailed(f"{self.base_url} answered {r.status_code}: {r.text[:200]}", calls)
        r.raise_for_status()

    async def _stream(self, c: httpx.AsyncClient, body: dict, emit: TextSink, calls: list[dict]) -> dict:
        """One streamed request: reply text goes to `emit` as it comes, tool calls are pieced
        together from their fragments. Returns the whole message, as a non-streamed call would."""
        text, tool_calls = "", {}
        async with c.stream("POST", f"{self.base_url}/chat/completions", json={**body, "stream": True}) as r:
            if r.status_code >= 400:
                await r.aread()
                self._check(r, calls)
            async for line in r.aiter_lines():
                data = line.removeprefix("data:").strip()
                if not line.startswith("data:") or not data or data == "[DONE]":
                    continue
                choices = json.loads(data).get("choices") or []
                delta = (choices[0].get("delta") or {}) if choices else {}
                if delta.get("content"):
                    text += delta["content"]
                    await emit(delta["content"])
                for tc in delta.get("tool_calls") or []:
                    slot = tool_calls.setdefault(tc.get("index", len(tool_calls)),
                                                 {"id": "", "type": "function", "function": {"name": "", "arguments": ""}})
                    slot["id"] = tc.get("id") or slot["id"]
                    fn = tc.get("function") or {}
                    slot["function"]["name"] += fn.get("name") or ""
                    args = fn.get("arguments") or ""
                    slot["function"]["arguments"] += args if isinstance(args, str) else json.dumps(args)
        msg = {"role": "assistant", "content": text or None}
        if tool_calls:
            msg["tool_calls"] = [tool_calls[i] for i in sorted(tool_calls)]
        else:
            msg["content"] = text
        return msg
