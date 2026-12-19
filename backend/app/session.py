"""In-memory session store for paused (HITL) runs.

Sessions survive across HTTP requests so `POST /approve` can resume a run that
was paused by `hitl_required`. This is deliberately process-local — swap for
Redis/a DB when deploying multi-instance.
"""

import threading
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from .schemas import AuditEntryOut, PlanOverrides
from .scenarios import StepDef


class SessionStatus(str, Enum):
    RUNNING = "running"
    AWAITING_APPROVAL = "awaiting_approval"
    DONE = "done"


@dataclass
class StepRuntime:
    """A plan step plus its live execution status."""

    defn: StepDef
    status: str = "pending"  # pending|running|awaiting_approval|done|blocked|rejected|failed

    @property
    def step_id(self) -> str:
        return self.defn.step_id


@dataclass
class PendingApproval:
    """State captured when a run pauses for human approval."""

    # "action" (requires_approval/irreversible), "confirm" (0.60-0.80),
    # "blocked" (<0.60 or hard block — HITL emitted as kind="confirm").
    kind: str
    step_index: int
    step_id: str
    tool: str
    action_summary: str
    impact_summary: str
    risk_level: str
    reversible: bool
    rollback_tool: str | None
    confidence_score: float
    confidence_rationale: str
    guard: dict[str, Any] | None


@dataclass
class RunSession:
    run_id: str
    prompt: str
    scenario_id: str
    language: str = "fr"
    status: SessionStatus = SessionStatus.RUNNING
    cursor: int = 0
    plan_version: int = 1
    plan_sent: bool = False
    steps: list[StepRuntime] = field(default_factory=list)
    pending: PendingApproval | None = None
    decision: str | None = None  # "approved" | "rejected"
    decision_comment: str | None = None
    modified_plan: PlanOverrides | None = None
    # Parameter overrides supplied with /approve, merged into the approved action.
    action_params: dict[str, Any] | None = None
    # Lot 02: planner clarification/cannot_do payload (emitted instead of a plan).
    clarification: dict[str, Any] | None = None
    # Conversation support.
    history: list[dict[str, str]] = field(default_factory=list)
    parent_run_id: str | None = None
    # Real LLM usage accumulated by the planner (drives ai_cost_usd).
    llm_model: str = ""
    llm_input_tokens: int = 0
    llm_output_tokens: int = 0
    audit: list[AuditEntryOut] = field(default_factory=list)
    rejected: bool = False
    # Set by _resolve_pending when the run must abort (rejected, no Plan B).
    abort_run: bool = False

    def done_count(self) -> int:
        return sum(1 for s in self.steps if s.status == "done")

    def snapshot(self) -> dict[str, Any]:
        "JSON-safe snapshot embedded in the hitl_required event."""
        return {
            "run_id": self.run_id,
            "prompt": self.prompt,
            "scenario_id": self.scenario_id,
            "plan_version": self.plan_version,
            "cursor": self.cursor,
            "steps": [
                {
                    "step_id": s.step_id,
                    "agent": s.defn.agent,
                    "tool": s.defn.tool,
                    "title": s.defn.title,
                    "risk_level": s.defn.risk_level,
                    "status": s.status,
                }
                for s in self.steps
            ],
            "pending": {
                "kind": self.pending.kind,
                "step_index": self.pending.step_index,
                "step_id": self.pending.step_id,
                "tool": self.pending.tool,
                "action_summary": self.pending.action_summary,
                "risk_level": self.pending.risk_level,
                "confidence_score": self.pending.confidence_score,
            }
            if self.pending
            else None,
            "audit_trail": [e.model_dump() for e in self.audit],
        }


class SessionStore:
    def __init__(self) -> None:
        self._sessions: dict[str, RunSession] = {}
        self._lock = threading.Lock()

    def create(self, session: RunSession) -> RunSession:
        with self._lock:
            self._sessions[session.run_id] = session
        return session

    def get(self, run_id: str) -> RunSession | None:
        with self._lock:
            return self._sessions.get(run_id)

    def resolve(
        self,
        run_id: str,
        approved: bool,
        comment: str | None,
        modified_plan: PlanOverrides | None = None,
        action_params: dict[str, Any] | None = None,
    ) -> RunSession | None:
        """Mark a paused session as approved/rejected. Returns None if unknown."""
        with self._lock:
            session = self._sessions.get(run_id)
            if session is None:
                return None
            session.decision = "approved" if approved else "rejected"
            session.decision_comment = comment
            if modified_plan is not None:
                session.modified_plan = modified_plan
            if action_params is not None:
                session.action_params = action_params
            session.status = SessionStatus.RUNNING
            return session


store = SessionStore()
