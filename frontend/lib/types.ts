/**
 * Types mirroring contracts/events.schema.json and backend/app/schemas.py.
 * Every SSE frame is `event: <type>` + `data: <json payload of one of these>`.
 * P0 governance: agents SOMA/SOMA-OPS/SOMA-SERVICE/SOMA-GUARD, risk levels,
 * confidence thresholds, structured plan, chained audit, ROI metrics.
 */

export type AgentName = "SOMA" | "SOMA-OPS" | "SOMA-SERVICE" | "SOMA-GUARD";
export type RiskLevel = "read" | "reversible" | "irreversible";
export type StepStatus =
  | "pending"
  | "running"
  | "awaiting_approval"
  | "done"
  | "blocked"
  | "rejected"
  | "failed";
export type HitlKind = "confirm" | "action";

export interface PlanStep {
  step_id: string;
  agent: AgentName;
  tool: string;
  title: string;
  risk_level: RiskLevel;
  depends_on: string[];
  status: StepStatus;
}

export interface RoiMetrics {
  tasks_completed: number;
  tasks_total: number;
  hours_saved: number;
  aed_saved: number;
  mttr_minutes: number;
  ai_cost_usd: number;
  baseline_comparison: Record<string, number | string>;
}

export interface GuardCheckResult {
  checked_by: "SOMA-GUARD";
  result: "pass" | "warn" | "block";
  findings: string[];
  policies: string[];
}

export interface HumanDecision {
  validator: string;
  decision: "approved" | "rejected";
  comment: string | null;
}

export interface AuditEntry {
  index: number;
  timestamp: string;
  agent: AgentName;
  tool: string;
  params_summary: Record<string, string>;
  rationale: string;
  evidence: string[];
  confidence_score: number;
  confidence_rationale: string;
  human_decision: HumanDecision | null;
  prev_hash: string;
  hash: string;
}

interface EventBase<T extends string, P> {
  type: T;
  run_id: string;
  payload: P;
}

export interface PlanEvent extends EventBase<
  "plan",
  { version: number; replan: boolean; steps: PlanStep[] }
> {}

export interface ToolCallEvent extends EventBase<
  "tool_call",
  {
    step_id: string;
    agent: AgentName;
    tool: string;
    params_summary?: Record<string, string>;
    description?: string;
  }
> {}

export interface ToolResultEvent extends EventBase<
  "tool_result",
  {
    step_id: string;
    agent: AgentName;
    tool: string;
    summary: string;
    confidence_score: number;
    confidence_rationale?: string;
    rationale?: string;
    evidence?: string[];
    risk_level?: RiskLevel;
    reversible?: boolean;
    rollback_tool?: string | null;
    requires_approval?: boolean;
    rejected?: boolean;
    blocked?: boolean;
    failed?: boolean;
    block_reason?: string | null;
    guard_check?: GuardCheckResult | null;
    roi_metrics?: RoiMetrics | null;
  }
> {}

export interface HitlRequiredEvent extends EventBase<
  "hitl_required",
  {
    approval_id: string;
    kind: HitlKind;
    reason: string;
    action_summary: string;
    impact_summary?: string;
    risk_level?: RiskLevel;
    reversible?: boolean;
    rollback_tool?: string | null;
    confidence_score: number;
    confidence_rationale?: string;
    guard_check?: GuardCheckResult | null;
    roi_metrics?: RoiMetrics | null;
    saved_state?: Record<string, unknown>;
  }
> {}

export interface ClarificationEvent extends EventBase<
  "clarification",
  {
    question: string;
    reason?: "incomplete" | "cannot_do" | "invalid_plan";
    missing?: string[];
  }
> {}

export interface FinalAnswerEvent extends EventBase<
  "final_answer",
  {
    answer: string;
    sources?: string[];
    audit_trail?: AuditEntry[];
    roi_metrics?: RoiMetrics | null;
  }
> {}

export interface DeliverableEvent extends EventBase<
  "deliverable",
  {
    id: string;
    run_id: string;
    kind?: string;
    filename: string;
    content_type?: string;
    version?: number;
    size?: number;
  }
> {}

export interface DeliverableSummary {
  id: string;
  run_id: string;
  kind: string;
  filename: string;
  content_type: string;
  version: number;
  size: number;
  created_by: string;
  created_at: string | null;
}

export type SomaEvent =
  | PlanEvent
  | ToolCallEvent
  | ToolResultEvent
  | HitlRequiredEvent
  | ClarificationEvent
  | FinalAnswerEvent
  | DeliverableEvent;

export interface PlanOverrides {
  exclude_step_ids?: string[];
  order?: string[] | null;
}

export interface ScenarioStep {
  step_id: string;
  agent: AgentName;
  tool: string;
  title: string;
  risk_level: RiskLevel;
  depends_on: string[];
}

export interface ChatMessage {
  role: "user" | "assistant";
  content: string;
}

export interface RunRequestBody {
  prompt: string;
  language?: "fr" | "en" | "ar";
  scenario?: "nominal" | "risky" | null;
  scenario_id?: string | null;
  plan_overrides?: PlanOverrides | null;
  history?: ChatMessage[];
  parent_run_id?: string | null;
  document_ids?: string[];
}

export interface ApproveRequest {
  approval_id: string;
  approved: boolean;
  comment?: string | null;
  modified_plan?: PlanOverrides | null;
  action_params?: Record<string, unknown> | null;
}

export interface ScenarioInfo {
  id: string;
  title: string;
  description: string;
  steps: ScenarioStep[];
  fallback_steps: ScenarioStep[];
}
