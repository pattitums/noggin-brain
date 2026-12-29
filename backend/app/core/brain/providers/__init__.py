from ...config import get_settings
from .base import Provider


def get_provider() -> Provider:
    name = get_settings().llm_provider
    if name == "anthropic":
        from .anthropic_provider import AnthropicProvider
        return AnthropicProvider()
    if name == "openai_compat":
        from .openai_compat import OpenAICompatProvider
        return OpenAICompatProvider()
    raise ValueError(f"Unknown LLM_PROVIDER: {name}")
