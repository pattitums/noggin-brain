"""Claude via the official Anthropic SDK (Messages API, manual tool loop)."""

import anthropic

from ...config import get_settings
from .base import Image, LocalFailed, TextSink, Tool, ToolExecutor, TurnResult


CONTEXT = "<context>\n{}\n</context>"


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, model: str | None = None, effort: str | None = None, strict: bool = False) -> None:
        s = get_settings()
        # With no key set, the SDK falls back to ANTHROPIC_AUTH_TOKEN or an `ant auth login` profile.
        self.client = anthropic.AsyncAnthropic(api_key=s.anthropic_api_key or None)
        self.model = model or s.llm_model
        self.effort = effort or s.llm_effort
        # Strict (the easy tier): a failed tool call raises LocalFailed so the frontier model takes over.
        self.strict = strict

    def user_message(self, text: str, images: list[Image] | None = None) -> dict:
        if not images:
            return {"role": "user", "content": text}
        blocks = [{"type": "image", "source": {"type": "base64", "media_type": i.media_type, "data": i.data}} for i in images]
        return {"role": "user", "content": blocks + [{"type": "text", "text": text or "(see image)"}]}

    async def run(self, system: str, context: str, messages: list[dict], tools: list[Tool],
                  execute: ToolExecutor, max_steps: int = 12, emit: TextSink | None = None) -> TurnResult:
        tool_defs = [{"name": t.name, "description": t.description, "input_schema": t.input_schema} for t in tools]
        # The system prompt must stay byte-identical across a conversation: Claude's thinking blocks
        # are bound to it, and replaying them under a changed system prompt is a 400. So the context
        # that changes each turn (time, memories, activity) goes into this turn's user message, where
        # it becomes part of the stored history instead of rewriting what came before.
        system_blocks = [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]
        if context and messages and messages[-1].get("role") == "user":
            content = messages[-1]["content"]
            if isinstance(content, str):
                content = [{"type": "text", "text": content}]
            messages[-1] = {**messages[-1], "content": [{"type": "text", "text": CONTEXT.format(context)}] + content}
        calls: list[dict] = []
        resp = None
        for _ in range(max_steps):
            extra = {"tools": tool_defs} if tool_defs else {}
            # If a stored conversation still fails the thinking-block check (one saved before the
            # fix above, or after a model change), drop the stale thinking instead of failing.
            betas = ["thinking-binding-controls-2026-08-01"]
            if "haiku" not in self.model:
                # Server-side fallback: if a safety classifier declines, the API
                # re-runs the request on a fallback model inside the same call. Haiku has none.
                betas.append("server-side-fallback-2026-07-01")
                extra["fallbacks"] = "default"
            params = dict(
                model=self.model,
                max_tokens=16000,
                system=system_blocks,
                messages=messages,
                **extra,
                betas=betas,
                thinking={"type": "adaptive", "block_binding": {"prefix_mismatch_behavior": "drop_block"}},
                output_config={"effort": self.effort},
            )
            resp = await (self._stream(params, emit) if emit else self.client.beta.messages.create(**params))
            content = [b.model_dump(mode="json", by_alias=True, exclude_none=True) for b in resp.content]
            messages.append({"role": "assistant", "content": content})

            if resp.stop_reason == "pause_turn":
                continue
            if resp.stop_reason != "tool_use":
                break

            results = []
            for block in resp.content:
                if block.type != "tool_use":
                    continue
                call = {"name": block.name, "input": dict(block.input), "ok": True}
                try:
                    out = await execute(block.name, dict(block.input))
                    results.append({"type": "tool_result", "tool_use_id": block.id, "content": out})
                except Exception as e:  # report the failure to the model rather than dropping it
                    if self.strict:
                        raise LocalFailed(f"tool call {block.name} failed: {e}", calls) from e
                    out = f"Error: {e}"
                    call.update(ok=False, error=str(e)[:500])
                    results.append({"type": "tool_result", "tool_use_id": block.id, "content": out, "is_error": True})
                calls.append({**call, "result": out[:2000]})
            messages.append({"role": "user", "content": results})

        if self.strict and (resp is None or resp.stop_reason in ("refusal", "tool_use", "max_tokens")):
            raise LocalFailed(f"stopped with {resp.stop_reason if resp else 'no reply'}", calls)
        if resp is not None and resp.stop_reason == "refusal":
            text = "I can't help with that request."
        else:
            text = "".join(b.text for b in (resp.content if resp else []) if b.type == "text")
        stopped = None
        if resp is not None and resp.stop_reason == "tool_use":
            stopped = "steps"  # its last tools ran, but it had no round left to go on or answer
        elif resp is not None and resp.stop_reason == "max_tokens":
            stopped = "length"
        return TurnResult(text=text, messages=messages, tool_calls=calls, stopped=stopped)

    async def _stream(self, params: dict, emit: TextSink):
        """The same request, streamed: each piece of reply text goes to `emit` as it arrives.
        If a server-side fallback takes over mid-reply, the new model carries on from the text
        already shown, so nothing has to be taken back."""
        async with self.client.beta.messages.stream(**params) as stream:
            async for event in stream:
                if event.type == "content_block_delta" and event.delta.type == "text_delta" and event.delta.text:
                    await emit(event.delta.text)
            return await stream.get_final_message()
