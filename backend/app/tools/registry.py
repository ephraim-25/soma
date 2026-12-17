"""Tool registry.

`TOOL_MODE` (env, see app.config.Settings) selects which implementation set is
registered: deterministic mocks for local dev / demos, or live stubs that are
ready to be wired to real services.
"""

from functools import lru_cache

from ..config import get_settings
from .base import Tool


def _load_tools(mode: str) -> dict[str, Tool]:
    if mode == "live":
        from .live.tools import build_live_tools

        return build_live_tools()
    from .mocks.tools import build_mock_tools

    return build_mock_tools()


@lru_cache
def get_registry() -> dict[str, Tool]:
    return _load_tools(get_settings().tool_mode)


def get_tool(name: str) -> Tool:
    registry = get_registry()
    if name not in registry:
        raise KeyError(f"Unknown tool '{name}'. Registered: {sorted(registry)}")
    return registry[name]
