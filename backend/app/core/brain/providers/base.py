"""LLM provider interface. The brain hands a provider a system prompt, the
conversation so far, neutral tool definitions and a function that runs a tool.
The provider runs its own tool loop and returns the final text plus the updated
conversation in its own wire format (stored as-is, tagged with the provider).

A provider can also stream: given `emit`, it calls `await emit(text)` with each piece of reply
text as the model writes it. The brain turns those pieces (and tool calls) into chat events."""

from dataclasses import dataclass
from typing import Awaitable, Callable, Protocol

ToolExecutor = Callable[[str, dict], Awaitable[str]]
# Receives reply text as it is written, one piece at a time.
TextSink = Callable[[str], Awaitable[None]]


@dataclass
class Tool:
    name: str
    description: str
    input_schema: dict


@dataclass
class TurnResult:
    text: str
    messages: list[dict]
    # One entry per tool call: {name, input, result, ok}; a failed call also has `error`.
    tool_calls: list[dict]
    # Set when the model was cut off before it finished, e.g. "steps" when it ran out of tool rounds.
    stopped: str | None = None


@dataclass
class Image:
    media_type: str  # image/jpeg, image/png, image/webp, image/gif
    data: str        # base64, no data: prefix


class Provider(Protocol):
    name: str

    def user_message(self, text: str, images: list[Image] | None = None) -> dict: ...

    async def run(self, system: str, context: str, messages: list[dict], tools: list[Tool],
                  execute: ToolExecutor, max_steps: int = 12, emit: TextSink | None = None) -> TurnResult: ...


class LocalFailed(Exception):
    """The local model could not finish a job. `calls` are the tool calls that already
    succeeded, so the frontier model can be told not to repeat them."""

    def __init__(self, reason: str, calls: list[dict] | None = None) -> None:
        super().__init__(reason)
        self.calls = calls or []
