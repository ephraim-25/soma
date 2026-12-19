"""LLM client contract — vendor independent."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field


@dataclass
class LLMMessage:
    role: str  # "user" | "assistant"
    content: str


@dataclass
class LLMResponse:
    text: str
    input_tokens: int = 0
    output_tokens: int = 0
    model: str = ""


class LLMClient(ABC):
    """Minimal chat-completion interface used by the planner."""

    name: str = "base"
    model: str = ""

    @abstractmethod
    async def complete(
        self,
        *,
        system: str,
        messages: list[LLMMessage],
        max_tokens: int = 1024,
    ) -> LLMResponse:
        """Return the model's text reply plus real token usage."""
        raise NotImplementedError


# USD per million tokens — used to turn real usage into ai_cost_usd.
MODEL_PRICING: dict[str, tuple[float, float]] = {
    # model -> (input $/MTok, output $/MTok)
    "claude-sonnet-4-5": (3.0, 15.0),
    "claude-haiku-4-5": (1.0, 5.0),
    "claude-opus-4-1": (15.0, 75.0),
    "mock-planner": (0.0, 0.0),
}


def cost_usd(model: str, input_tokens: int, output_tokens: int) -> float:
    in_price, out_price = MODEL_PRICING.get(model, MODEL_PRICING["claude-sonnet-4-5"])
    return round(
        (input_tokens * in_price + output_tokens * out_price) / 1_000_000, 6
    )


@dataclass
class Usage:
    """Accumulated real LLM usage for a run (drives ai_cost_usd)."""

    model: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    extra: dict = field(default_factory=dict)

    def add(self, response: LLMResponse) -> None:
        self.model = response.model or self.model
        self.input_tokens += response.input_tokens
        self.output_tokens += response.output_tokens

    @property
    def cost_usd(self) -> float:
        return cost_usd(self.model or "mock-planner", self.input_tokens, self.output_tokens)
