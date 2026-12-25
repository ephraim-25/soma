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

    # Persistence & auth (lot 03). DATABASE_URL: sqlite:///./soma.db for the
    # local demo, postgresql+psycopg://... for production (Neon/Supabase/self).
    database_url: str = "sqlite:///./soma.db"
    session_ttl_hours: int = 12
    # HITL approvals are single-use and expire (lot 03).
    approval_ttl_minutes: int = 15
    # Per-organisation request throttle on run/approve endpoints.
    rate_limit_per_minute: int = 30
    # Monthly real-LLM spend ceiling per organisation (USD). 0 disables.
    llm_monthly_cost_cap_usd: float = 25.0
    # Set true when serving over HTTPS so the session cookie is Secure.
    auth_cookie_secure: bool = False
    # SameSite for the session cookie. None (default) = auto-detect:
    # cross-site HTTPS front/back (e.g. two *.vercel.app domains) gets
    # "none"+Secure, same-site/local stays "lax". Override with
    # AUTH_COOKIE_SAMESITE=lax|strict|none if needed.
    auth_cookie_samesite: Literal["lax", "strict", "none"] | None = None

    # Connectors (lot 04 — point 4): "mock" simulates OAuth grants with demo
    # data so the demo/tests stay offline; "oauth" requires per-provider app
    # credentials (env) and is not yet wired — connect returns 501.
    connector_mode: Literal["mock", "oauth"] = "mock"


@lru_cache
def get_settings() -> Settings:
    return Settings()
