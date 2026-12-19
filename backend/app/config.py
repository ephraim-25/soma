"""Application configuration loaded from environment / .env file."""

from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # mock | live — selects the tool implementations registered at startup.
    tool_mode: Literal["mock", "live"] = "mock"

    # F04 confidence thresholds:
    #   < block_threshold            -> step blocked automatically
    #   [block, hitl)                -> HITL pause (kind="confirm")
    #   >= hitl_threshold            -> automatic execution
    #   (requires_approval / risk_level=irreversible always pause -> kind="action")
    confidence_block_threshold: float = 0.60
    hitl_confidence_threshold: float = 0.80

    # CORS is intentionally permissive for local dev; tighten for production.
    cors_allow_origins: str = (
        "http://localhost:3000,http://127.0.0.1:3000,"
        "http://192.168.1.157:3000,http://192.168.1.157"
    )

    # LLM layer (lot 02): "mock" keeps the demo fully offline and deterministic;
    # "anthropic" calls Claude with LLM_API_KEY (never committed — env only).
    llm_provider: Literal["mock", "anthropic"] = "mock"
    llm_api_key: str | None = None
    llm_model: str = "claude-sonnet-4-5"
    llm_max_tokens: int = 1024


@lru_cache
def get_settings() -> Settings:
    return Settings()
