"""Anthropic Claude client — used when LLM_PROVIDER=anthropic.

The SDK is imported lazily so the mock path works without the package
installed. The API key comes from LLM_API_KEY (env only, never committed).
"""

from ..config import get_settings
from .base import LLMClient, LLMMessage, LLMResponse


class AnthropicLLM(LLMClient):
    name = "anthropic"

    def __init__(self, api_key: str, model: str) -> None:
        from anthropic import AsyncAnthropic  # lazy: only needed in live mode

        self._client = AsyncAnthropic(api_key=api_key)
        self.model = model

    async def complete(
        self,
        *,
        system: str,
        messages: list[LLMMessage],
        max_tokens: int = 1024,
    ) -> LLMResponse:
        settings = get_settings()
        resp = await self._client.messages.create(
            model=self.model or settings.llm_model,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": m.role, "content": m.content} for m in messages],
        )
        text = "".join(
            block.text for block in resp.content if getattr(block, "type", "") == "text"
        )
        usage = getattr(resp, "usage", None)
        return LLMResponse(
            text=text,
            input_tokens=getattr(usage, "input_tokens", 0) or 0,
            output_tokens=getattr(usage, "output_tokens", 0) or 0,
            model=self.model or settings.llm_model,
        )
