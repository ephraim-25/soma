"""LLM provider layer (lot 02) — independent of the vendor.

`get_llm()` returns a client selected by settings (`LLM_PROVIDER`):
- "mock"      : deterministic offline client for dev, demos and tests.
- "anthropic" : real Claude calls, requires LLM_API_KEY in the environment.
"""

from .base import LLMClient, LLMMessage, LLMResponse, Usage
from .factory import get_llm

__all__ = ["LLMClient", "LLMMessage", "LLMResponse", "Usage", "get_llm"]
