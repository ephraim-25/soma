"""Base classes for SOMA tools.

A tool is a stateless callable returning a `ToolResult`. The orchestrator is
responsible for emitting `tool_call` / `tool_result` SSE events around it and
for applying the confidence/risk thresholds (F04).
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from ..schemas import GuardCheckResult, RiskLevel


@dataclass
class ToolResult:
    """Outcome of a tool execution.

    Governance fields consumed by the orchestrator:
    - `confidence_score` + `confidence_rationale`: calibrated score (F04).
    - `risk_level` / `reversible` / `rollback_tool`: risk classification (F01).
    - `requires_approval`: forces a HITL pause regardless of confidence.
    - `guard`: optional SOMA-GUARD verdict attached to the result.
    - `blocked`/`block_reason`: hard block (e.g. policy violation).
    """

    summary: str
    confidence_score: float
    requires_approval: bool = False
    risk_level: RiskLevel = "read"
    reversible: bool = True
    rollback_tool: str | None = None
    confidence_rationale: str = ""
    rationale: str = ""
    evidence: list[str] = field(default_factory=list)
    guard: GuardCheckResult | None = None
    blocked: bool = False
    block_reason: str | None = None
    # Unexpected tool failure (exception, missing implementation).
    failed: bool = False
    data: dict[str, Any] = field(default_factory=dict)


class Tool(ABC):
    """Abstract tool. Subclasses set `name`/`description` and implement `run`.

    `agent` and `risk_level` are server-side declarations — the LLM planner
    can pick a tool but can never choose its agent or risk level (lot 02).
    """

    name: str = ""
    description: str = ""
    agent: str = "SOMA-OPS"
    risk_level: str = "read"  # "read" | "reversible" | "irreversible"

    @abstractmethod
    async def run(self, **params: Any) -> ToolResult:
        """Execute the tool. Must never raise for expected failures — encode
        them in the returned summary/confidence instead."""
        raise NotImplementedError

    def params_summary(self, params: dict[str, Any]) -> dict[str, str]:
        """Short stringified view of params, safe to stream to the frontend."""
        skip = {"prompt", "scenario", "scenario_id", "plan_overrides"}
        return {k: str(v)[:120] for k, v in params.items() if k not in skip and v is not None}
