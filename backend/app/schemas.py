"""Pydantic v2 schemas for the SSE event contract shared with the frontend.

The discriminated union `SomaEvent` mirrors contracts/events.schema.json.
Every SSE frame is `event: <type>` + `data: <SomaEvent JSON>`.

P0 governance model (SOMA-01 doc):
- Agents: SOMA (orchestrator), SOMA-OPS, SOMA-SERVICE, SOMA-GUARD.
- Confidence thresholds: <0.60 blocked, 0.60-0.80 (or requires_approval /
  risk_level=irreversible) -> HITL, >=0.80 automatic.
- Structured editable plan, chained SHA-256 audit trail, live ROI metrics.
"""

from typing import Annotated, Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field

AgentName = Literal["SOMA", "SOMA-OPS", "SOMA-SERVICE", "SOMA-GUARD"]
RiskLevel = Literal["read", "reversible", "irreversible"]
StepStatus = Literal[
    "pending", "running", "awaiting_approval", "done", "blocked", "rejected", "failed"
]
HitlKind = Literal["confirm", "action"]
GuardVerdict = Literal["pass", "warn", "block"]


def _run_id() -> str:
    return uuid4().hex


# ---------------------------------------------------------------------------
# Shared blocks
# ---------------------------------------------------------------------------


class RoiMetrics(BaseModel):
    """Live ROI snapshot (F05). Hypotheses are parametric per scenario."""

    tasks_completed: int = 0
    tasks_total: int = 0
    hours_saved: float = 0.0
    aed_saved: float = 0.0
    mttr_minutes: float = 0.0
    ai_cost_usd: float = 0.0
    baseline_comparison: dict[str, float | int | str] = Field(default_factory=dict)


class GuardCheckResult(BaseModel):
    """Outcome of the SOMA-GUARD policy check on a step/action."""

    checked_by: Literal["SOMA-GUARD"] = "SOMA-GUARD"
    result: GuardVerdict = "pass"
    findings: list[str] = Field(default_factory=list)
    policies: list[str] = Field(default_factory=list)


class HumanDecision(BaseModel):
    validator: str = "human"
    decision: Literal["approved", "rejected"]
    comment: str | None = None


class AuditEntryOut(BaseModel):
    """One chained audit entry (F03). `hash` = SHA-256 of the canonical entry
    + `prev_hash` (`"GENESIS"` for index 0)."""

    index: int
    timestamp: str
    agent: AgentName
    tool: str
    params_summary: dict[str, str] = Field(default_factory=dict)
    rationale: str = ""
    evidence: list[str] = Field(default_factory=list)
    confidence_score: float = Field(ge=0.0, le=1.0)
    confidence_rationale: str = ""
    human_decision: HumanDecision | None = None
    prev_hash: str
    hash: str


# ---------------------------------------------------------------------------
# Payloads
# ---------------------------------------------------------------------------


class PlanStepOut(BaseModel):
    step_id: str
    agent: AgentName
    tool: str
    title: str
    risk_level: RiskLevel = "read"
    depends_on: list[str] = Field(default_factory=list)
    status: StepStatus = "pending"


class PlanPayload(BaseModel):
    version: int = 1
    replan: bool = False
    steps: list[PlanStepOut]


class ToolCallPayload(BaseModel):
    step_id: str
    agent: AgentName
    tool: str
    params_summary: dict[str, str] = Field(default_factory=dict)
    description: str = ""


class ToolResultPayload(BaseModel):
    step_id: str
    agent: AgentName
    tool: str
    summary: str
    confidence_score: float = Field(ge=0.0, le=1.0)
    confidence_rationale: str = ""
    rationale: str = ""
    evidence: list[str] = Field(default_factory=list)
    risk_level: RiskLevel = "read"
    reversible: bool = True
    rollback_tool: str | None = None
    requires_approval: bool = False
    rejected: bool = False
    blocked: bool = False
    # Tool raised / could not run — step marked "failed", stream continues.
    failed: bool = False
    block_reason: str | None = None
    guard_check: GuardCheckResult | None = None
    roi_metrics: RoiMetrics | None = None


class HitlRequiredPayload(BaseModel):
    approval_id: str
    kind: HitlKind
    reason: str
    action_summary: str
    impact_summary: str = ""
    risk_level: RiskLevel = "reversible"
    reversible: bool = True
    rollback_tool: str | None = None
    confidence_score: float = Field(ge=0.0, le=1.0)
    confidence_rationale: str = ""
    guard_check: GuardCheckResult | None = None
    roi_metrics: RoiMetrics | None = None
    # Snapshot of the paused run, persisted in memory until /approve.
    saved_state: dict[str, Any] = Field(default_factory=dict)


class ClarificationPayload(BaseModel):
    """Planner needs more input, refuses the request, or produced an
    invalid plan — the run stops here with a readable question (lot 02)."""

    question: str
    reason: Literal["incomplete", "cannot_do", "invalid_plan"] = "incomplete"
    missing: list[str] = Field(default_factory=list)


class FinalAnswerPayload(BaseModel):
    answer: str
    sources: list[str] = Field(default_factory=list)
    audit_trail: list[AuditEntryOut] = Field(default_factory=list)
    roi_metrics: RoiMetrics | None = None


class DeliverablePayload(BaseModel):
    """A downloadable, versioned mission output (lot 04 — point 3)."""

    id: str
    run_id: str
    kind: str = "report"
    filename: str
    content_type: str = "text/markdown"
    version: int = 1
    size: int = 0


# ---------------------------------------------------------------------------
# SSE events (discriminated by `type`)
# ---------------------------------------------------------------------------


class PlanEvent(BaseModel):
    type: Literal["plan"] = "plan"
    run_id: str = Field(default_factory=_run_id)
    payload: PlanPayload


class ToolCallEvent(BaseModel):
    type: Literal["tool_call"] = "tool_call"
    run_id: str = Field(default_factory=_run_id)
    payload: ToolCallPayload


class ToolResultEvent(BaseModel):
    type: Literal["tool_result"] = "tool_result"
    run_id: str = Field(default_factory=_run_id)
    payload: ToolResultPayload


class HitlRequiredEvent(BaseModel):
    type: Literal["hitl_required"] = "hitl_required"
    run_id: str = Field(default_factory=_run_id)
    payload: HitlRequiredPayload


class ClarificationEvent(BaseModel):
    type: Literal["clarification"] = "clarification"
    run_id: str = Field(default_factory=_run_id)
    payload: ClarificationPayload


class FinalAnswerEvent(BaseModel):
    type: Literal["final_answer"] = "final_answer"
    run_id: str = Field(default_factory=_run_id)
    payload: FinalAnswerPayload


class DeliverableEvent(BaseModel):
    type: Literal["deliverable"] = "deliverable"
    run_id: str = Field(default_factory=_run_id)
    payload: DeliverablePayload


SomaEvent = Annotated[
    PlanEvent
    | ToolCallEvent
    | ToolResultEvent
    | HitlRequiredEvent
    | ClarificationEvent
    | FinalAnswerEvent
    | DeliverableEvent,
    Field(discriminator="type"),
]


# ---------------------------------------------------------------------------
# Request bodies
# ---------------------------------------------------------------------------


class PlanOverrides(BaseModel):
    """Optional human edits to the plan: drop and/or reorder step ids."""

    exclude_step_ids: list[str] = Field(default_factory=list)
    order: list[str] | None = None


class ChatMessage(BaseModel):
    """One turn of conversation history sent by the client (lot 02)."""

    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=8000)


class RunRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=4000)
    # UI language for the final answer (F07). Defaults to French.
    language: Literal["fr", "en", "ar"] = "fr"
    # Legacy scenario selector (kept for backward compatibility).
    scenario: Literal["nominal", "risky"] | None = None
    # Canonical scenario id — see GET /scenarios. When omitted, the LLM
    # planner builds a custom plan from the free prompt (lot 02).
    scenario_id: str | None = None
    # Optional plan edits applied before execution starts.
    plan_overrides: PlanOverrides | None = None
    # Conversation support: previous turns + optional parent mission.
    history: list[ChatMessage] = Field(default_factory=list, max_length=50)
    parent_run_id: str | None = None
    # Uploaded documents to read at the start of the run (lot 04 — point 2).
    document_ids: list[str] = Field(default_factory=list, max_length=10)


class ApproveRequest(BaseModel):
    approval_id: str
    approved: bool
    comment: str | None = None
    # Optional plan edits applied to the remaining steps on resume.
    modified_plan: PlanOverrides | None = None
    # Optional parameter overrides merged into the action being approved
    # (used when the approved step is executed after the pause).
    action_params: dict[str, Any] | None = None


# ---------------------------------------------------------------------------
# Auth & audit (lot 03) — not part of the SSE contract
# ---------------------------------------------------------------------------

class ScheduleCreate(BaseModel):
    """Recurring mission (lot 04 — point 5)."""

    prompt: str = Field(min_length=1, max_length=4000)
    scenario_id: str | None = None
    language: Literal["fr", "en", "ar"] = "fr"
    frequency: Literal["hourly", "daily", "weekly"] = "daily"
    weekday: int | None = Field(default=None, ge=0, le=6)  # weekly only


class SchedulePatch(BaseModel):
    prompt: str | None = Field(default=None, min_length=1, max_length=4000)
    scenario_id: str | None = None
    language: Literal["fr", "en", "ar"] | None = None
    frequency: Literal["hourly", "daily", "weekly"] | None = None
    weekday: int | None = Field(default=None, ge=0, le=6)
    enabled: bool | None = None


class MemoryCreate(BaseModel):
    """Company memory entry (lot 04 — point 6)."""

    category: str = "preference"  # procedure | contact | preference
    title: str = Field(min_length=1, max_length=200)
    content: str = Field(default="", max_length=8000)


class MemoryPatch(BaseModel):
    category: str | None = None
    title: str | None = Field(default=None, min_length=1, max_length=200)
    content: str | None = Field(default=None, max_length=8000)


UserRole = Literal["admin", "manager", "employee"]
_APPROVER_ROLES = ("admin", "manager")


class RegisterRequest(BaseModel):
    """Create a new organisation + its first admin user."""

    org_name: str = Field(min_length=1, max_length=200)
    name: str = Field(min_length=1, max_length=200)
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=8, max_length=200)


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=200)


class MemberCreateRequest(BaseModel):
    """Admin-only: add a user to the caller's organisation."""

    name: str = Field(min_length=1, max_length=200)
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=8, max_length=200)
    role: UserRole = "employee"


class UserOut(BaseModel):
    id: str
    org_id: str
    org_name: str = ""
    name: str
    email: str
    role: UserRole


class AuditVerifyOut(BaseModel):
    run_id: str
    valid: bool
    entries: int
    first_invalid_index: int | None = None
