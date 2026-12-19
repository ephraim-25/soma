"""LLM factory — picks the provider from settings."""

from functools import lru_cache

from ..config import get_settings
from .base import LLMClient
from .mock import MockLLM


@lru_cache
def get_llm() -> LLMClient:
    settings = get_settings()
    if settings.llm_provider == "anthropic":
        if not settings.llm_api_key:
            raise RuntimeError(
                "LLM_PROVIDER=anthropic requires LLM_API_KEY in the environment."
            )
        from .anthropic import AnthropicLLM

        return AnthropicLLM(api_key=settings.llm_api_key, model=settings.llm_model)
    return MockLLM()
