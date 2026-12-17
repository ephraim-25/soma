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


@lru_cache
def get_settings() -> Settings:
    return Settings()
