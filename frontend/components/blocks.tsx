"use client";

import { useEffect, useRef, useState } from "react";
import { useI18n } from "@/lib/i18n";
import { exportAuditJson, exportAuditPdf } from "@/lib/export";
import type {
  AgentName,
  AuditEntry,
  HitlRequiredEvent,
  PlanOverrides,
  PlanStep,
  RiskLevel,
  RoiMetrics,
  StepStatus,
  ToolCallEvent,
  ToolResultEvent,
} from "@/lib/types";

/* ------------------------------------------------------------------ */
/* Shared bits                                                         */
/* ------------------------------------------------------------------ */

const AGENT_CLASS: Record<AgentName, string> = {
  SOMA: "decide",
  "SOMA-OPS": "ops",
  "SOMA-SERVICE": "service",
  "SOMA-GUARD": "guard",
};

const RISK_LABEL_KEY = {
  read: "riskRead",
  reversible: "riskReversible",
  irreversible: "riskIrreversible",
} as const;

const STATUS_LABEL_KEY = {
  pending: "pendingStatus",
  running: "runningStatus",
  awaiting_approval: "awaitingStatus",
  done: "doneStatus",
  blocked: "blockedStatus",
  rejected: "rejectedStatus",
  failed: "failedStatus",
} as const;

function AgentTag({ agent }: { agent: AgentName }) {
  return <span className={`tag ${AGENT_CLASS[agent]} ltr`}>{agent}</span>;
}

function RiskTag({ risk }: { risk?: RiskLevel }) {
  const { t } = useI18n();
  if (!risk || risk === "read") return null;
  return (
    <span className={`tag risk-${risk}`}>
      {t(RISK_LABEL_KEY[risk])}
    </span>
  );
}

function Chevron() {
  return <span className="chev">▸</span>;
}

function confidenceClass(
  score: number,
  rejected?: boolean,
  blocked?: boolean,
  failed?: boolean,
): string {
  if (rejected || blocked || failed) return "conf rejected";
  if (score >= 0.8) return "conf high";
  if (score >= 0.6) return "conf mid";
  return "conf low";
}

function ConfidenceBadge({
  score,
  rejected,
  blocked,
  failed,
}: {
  score: number;
  rejected?: boolean;
  blocked?: boolean;
  failed?: boolean;
}) {
  const { t } = useI18n();
  const label = failed
    ? t("toolFailed")
    : blocked
      ? t("confidenceBlocked")
      : rejected
        ? t("confidenceRejected")
        : `${Math.round(score * 100)}%`;
  return <span className={confidenceClass(score, rejected, blocked, failed)}>{label}</span>;
}

/* ------------------------------------------------------------------ */
/* Plan block                                                          */
/* ------------------------------------------------------------------ */

export function PlanBlock({
  steps,
  version,
  replan,
}: {
  steps: PlanStep[];
  version?: number;
  replan?: boolean;
}) {
  const { t } = useI18n();
  const done = steps.filter((s) => s.status === "done" || s.status === "blocked").length;
  return (
    <details className="block">
      <summary className="block-head">
        <Chevron />
        <span className={`tag plan${replan ? " replan" : ""}`}>
          {replan ? t("planB") : t("plan")}
        </span>
        {version !== undefined && version > 1 && (
          <span className="conf ltr">
            {t("version")}
            {version}
          </span>
        )}
        <span>
          {steps.length} {t("stepsDone")} · {done}/{steps.length}
        </span>
      </summary>
      <div className="block-body">
        <ol style={{ margin: 0, paddingInlineStart: 18 }}>
          {steps.map((s) => (
            <li key={s.step_id} style={{ marginBottom: 6 }}>
              <span className="mono ltr" style={{ fontSize: 11, color: "var(--muted)" }}>
                {s.step_id}
              </span>{" "}
              <AgentTag agent={s.agent} /> <RiskTag risk={s.risk_level} />{" "}
              <span className="mono ltr" style={{ fontSize: 11, color: "var(--accent)" }}>
                {s.tool}
              </span>{" "}
              {s.title}{" "}
              <span className={`step-status ${s.status}`}>
                · {t(STATUS_LABEL_KEY[s.status] ?? "pendingStatus")}
              </span>
            </li>
          ))}
        </ol>
      </div>
    </details>
  );
}

/* ------------------------------------------------------------------ */
/* Tool call/result pair                                               */
/* ------------------------------------------------------------------ */

export interface ToolItem {
  kind: "tool";
  id: number;
  call: ToolCallEvent["payload"];
  result?: ToolResultEvent["payload"];
}

export function ToolBlock({ item }: { item: ToolItem }) {
  const { t } = useI18n();
  const { call, result } = item;
  const pending = !result;
  const autoReversible =
    result &&
    !result.rejected &&
    !result.blocked &&
    !result.requires_approval &&
    result.risk_level === "reversible";
  return (
    <details className="block">
      <summary className="block-head">
        <Chevron />
        <AgentTag agent={call.agent} />
        <span className="mono ltr" style={{ fontSize: 12 }}>
          {call.tool}
        </span>
        {result && (
          <>
            <RiskTag risk={result.risk_level} />
            <ConfidenceBadge
              score={result.confidence_score}
              rejected={result.rejected}
              blocked={result.blocked}
              failed={result.failed}
            />
          </>
        )}
        {pending && <span className="conf">…</span>}
      </summary>
      <div className="block-body">
        {call.description && <div className="summary-line">{call.description}</div>}
        {result && <div className="summary-line">{result.summary}</div>}
        {autoReversible && (
          <div className="summary-line" style={{ color: "var(--status-ok)" }}>
            ↩ {t("autoReversible")}
            {result.rollback_tool && (
              <span className="ltr"> · rollback: {result.rollback_tool}</span>
            )}
          </div>
        )}
        {result?.block_reason && (
          <div className="summary-line" style={{ color: "var(--red)" }}>
            {result.block_reason}
          </div>
        )}
        {result?.failed && (
          <div className="summary-line" style={{ color: "var(--red)" }}>
            {t("toolFailed")} — {result.summary}
          </div>
        )}
        {result?.guard_check && result.guard_check.result !== "pass" && (
          <div className="summary-line" style={{ color: "var(--amber)" }}>
            SOMA-GUARD · {result.guard_check.result} —{" "}
            {result.guard_check.findings.slice(0, 2).join(" ; ")}
          </div>
        )}
        {call.params_summary && Object.keys(call.params_summary).length > 0 && (
          <pre className="ltr">{JSON.stringify(call.params_summary, null, 2)}</pre>
        )}
        {result && (
          <pre className="ltr">
            {JSON.stringify(
              {
                confidence_score: result.confidence_score,
                confidence_rationale: result.confidence_rationale,
                risk_level: result.risk_level,
                reversible: result.reversible,
                rollback_tool: result.rollback_tool,
                requires_approval: result.requires_approval,
                rejected: result.rejected,
                blocked: result.blocked,
                evidence: result.evidence,
              },
              null,
              2,
            )}
          </pre>
        )}
      </div>
    </details>
  );
}

/* ------------------------------------------------------------------ */
/* HITL card — Approuver / Modifier / Refuser + raccourcis A/M/R       */
/* ------------------------------------------------------------------ */

export type HitlStatus = "pending" | "approved" | "rejected";

export interface HitlItem {
  kind: "hitl";
  id: number;
  payload: HitlRequiredEvent["payload"];
  status: HitlStatus;
}

function isEditableTarget(el: EventTarget | null): boolean {
  if (!(el instanceof HTMLElement)) return false;
  const tag = el.tagName;
  return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || el.isContentEditable;
}

interface SavedStep {
  step_id: string;
  agent: AgentName;
  tool: string;
  title: string;
  risk_level?: RiskLevel;
  status?: string;
}

export interface HitlEdits {
  modified_plan?: PlanOverrides | null;
  action_params?: Record<string, unknown> | null;
}

export function HitlCard({
  item,
  busy,
  onDecide,
}: {
  item: HitlItem;
  busy: boolean;
  onDecide: (approved: boolean, comment: string | null, edits?: HitlEdits) => void;
}) {
  const { t } = useI18n();
  const { payload, status } = item;
  const [comment, setComment] = useState("");
  const [editing, setEditing] = useState(false);
  const [excl, setExcl] = useState<Set<string>>(new Set());
  const [ord, setOrd] = useState<string[] | null>(null);
  const [paramsText, setParamsText] = useState("");
  const [paramsError, setParamsError] = useState(false);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const irreversible = payload.risk_level === "irreversible";
  const cls = `block hitl ${status}${irreversible ? " irreversible" : ""}`;

  /* Remaining steps the human may still edit (status "pending" in the
     saved_state snapshot — everything after the paused step). */
  const savedSteps = (
    (payload.saved_state as { steps?: SavedStep[] } | undefined)?.steps ?? []
  ).filter((s) => s.status === "pending");
  const baseOrder = savedSteps.map((s) => s.step_id);
  const displayOrder = ord ?? baseOrder;
  const stepById = new Map(savedSteps.map((s) => [s.step_id, s]));

  const isBlocked =
    payload.reason?.includes("bloqu") || payload.action_summary?.startsWith("BLOQUÉ");
  const kindLabel =
    payload.kind === "action"
      ? t("hitlApproval")
      : isBlocked
        ? t("hitlBlocked")
        : t("hitlLowConf");

  const toggleExcl = (id: string) =>
    setExcl((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  const moveStep = (id: string, dir: -1 | 1) => {
    const order = [...displayOrder];
    const i = order.indexOf(id);
    const j = i + dir;
    if (i < 0 || j < 0 || j >= order.length) return;
    [order[i], order[j]] = [order[j], order[i]];
    setOrd(order);
  };

  const buildEdits = (): HitlEdits | undefined => {
    const edits: HitlEdits = {};
    const reordered = displayOrder.some((id, i) => id !== baseOrder[i]);
    if (excl.size > 0 || reordered) {
      edits.modified_plan = {
        exclude_step_ids: [...excl],
        order: reordered ? displayOrder : undefined,
      };
    }
    const text = paramsText.trim();
    if (text) {
      try {
        const parsed = JSON.parse(text) as unknown;
        if (parsed === null || typeof parsed !== "object" || Array.isArray(parsed)) {
          setParamsError(true);
          return undefined;
        }
        edits.action_params = parsed as Record<string, unknown>;
      } catch {
        setParamsError(true);
        return undefined;
      }
    }
    setParamsError(false);
    return Object.keys(edits).length ? edits : undefined;
  };

  const decide = (approved: boolean) => {
    if (!approved) {
      onDecide(false, comment.trim() || null);
      return;
    }
    const edits = buildEdits();
    if (paramsError || (paramsText.trim() && edits === undefined)) return;
    onDecide(true, comment.trim() || null, edits);
  };

  /* Keyboard shortcuts A / M / R when no field has focus. */
  useEffect(() => {
    if (status !== "pending" || busy) return;
    const onKey = (e: KeyboardEvent) => {
      if (isEditableTarget(e.target)) return;
      if (e.repeat || e.ctrlKey || e.metaKey || e.altKey) return;
      const key = e.key.toLowerCase();
      if (key === "a") {
        e.preventDefault();
        decide(true);
      } else if (key === "m") {
        e.preventDefault();
        setEditing((v) => !v);
      } else if (key === "r") {
        e.preventDefault();
        decide(false);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [status, busy, comment, excl, ord, paramsText, onDecide]);

  return (
    <div className={cls}>
      <div className="block-head" style={{ cursor: "default" }}>
        <span
          className="tag"
          style={{ color: "var(--status-warn)", borderColor: "var(--status-warn)" }}
        >
          HITL
        </span>
        <span>{kindLabel}</span>
        <RiskTag risk={payload.risk_level} />
        {irreversible && (
          <span className="tag" style={{ color: "var(--accent-deep)", borderColor: "var(--accent)" }}>
            🔒 {t("irreversibleLock")}
          </span>
        )}
        <ConfidenceBadge score={payload.confidence_score} />
      </div>
      <div className="hitl-body">
        {status === "pending" ? (
          <>
            <p className="reason mono ltr" style={{ fontSize: 12 }}>
              {payload.reason}
            </p>
            <p style={{ margin: "0 0 6px" }}>{payload.action_summary}</p>
            <div className="meta-line">
              {payload.risk_level === "irreversible" && `${t("riskIrreversible")} · `}
              {payload.reversible === false ? t("notReversible") : t("reversible")}
              {payload.rollback_tool && (
                <span className="ltr"> · {t("rollback")}: {payload.rollback_tool}</span>
              )}
              {payload.guard_check && payload.guard_check.result !== "pass" && (
                <span>
                  {" "}
                  · {t("guardPrefix")}: {payload.guard_check.findings[0] ?? payload.guard_check.result}
                </span>
              )}
            </div>
            {payload.confidence_rationale && (
              <div className="why">
                {t("whyScore")} {Math.round(payload.confidence_score * 100)} % —{" "}
                {payload.confidence_rationale}
              </div>
            )}
            <textarea
              ref={textareaRef}
              placeholder={t("commentPlaceholder")}
              value={comment}
              onChange={(e) => setComment(e.target.value)}
              disabled={busy}
            />

            {/* Lot 01 — real "Modifier": edit remaining steps / action params */}
            {editing && (
              <div className="plan-editor" style={{ marginTop: 10 }}>
                {savedSteps.length > 0 && (
                  <>
                    <div style={{ fontSize: 11, color: "var(--muted)", marginBottom: 4 }}>
                      {t("planEditableHint")}
                    </div>
                    <ol className="pe-list">
                      {displayOrder.map((stepId, idx) => {
                        const s = stepById.get(stepId);
                        if (!s) return null;
                        const isGuard = s.agent === "SOMA-GUARD";
                        const excluded = excl.has(stepId);
                        return (
                          <li key={stepId} className={`pe-row${excluded ? " excluded" : ""}`}>
                            <input
                              type="checkbox"
                              className="pe-check"
                              checked={!excluded}
                              disabled={isGuard}
                              onChange={() => toggleExcl(stepId)}
                              title={isGuard ? t("guardLocked") : t("excludeStep")}
                              aria-label={t("excludeStep")}
                            />
                            <span className="mono ltr" style={{ fontSize: 10, color: "var(--muted)" }}>
                              {idx + 1}.
                            </span>
                            <span className="mono ltr" style={{ fontSize: 10, color: "var(--accent)" }}>
                              {s.tool}
                            </span>
                            <span className="pe-title">{s.title}</span>
                            <span className="mono ltr" style={{ fontSize: 10, color: "var(--muted)" }}>
                              {s.agent}
                            </span>
                            <span className="pe-tools">
                              <button
                                className="pe-icon"
                                disabled={isGuard || idx === 0}
                                onClick={() => moveStep(stepId, -1)}
                                title={t("moveUp")}
                                aria-label={t("moveUp")}
                              >
                                ↑
                              </button>
                              <button
                                className="pe-icon"
                                disabled={isGuard || idx === displayOrder.length - 1}
                                onClick={() => moveStep(stepId, 1)}
                                title={t("moveDown")}
                                aria-label={t("moveDown")}
                              >
                                ↓
                              </button>
                            </span>
                          </li>
                        );
                      })}
                    </ol>
                  </>
                )}
                {payload.kind === "action" && (
                  <div style={{ marginTop: 8 }}>
                    <div style={{ fontSize: 11, color: "var(--muted)", marginBottom: 4 }}>
                      {t("actionParams")}
                    </div>
                    <textarea
                      className="mono ltr"
                      style={{ minHeight: 48, fontSize: 12 }}
                      placeholder='{"target": "v2.14.1"}'
                      value={paramsText}
                      onChange={(e) => {
                        setParamsText(e.target.value);
                        setParamsError(false);
                      }}
                      disabled={busy}
                    />
                    {paramsError && (
                      <div style={{ fontSize: 11, color: "var(--red)", marginTop: 4 }}>
                        {t("paramsInvalidJson")}
                      </div>
                    )}
                  </div>
                )}
              </div>
            )}

            <div className="actions">
              <button className="btn" disabled={busy} onClick={() => decide(true)}>
                {t("approve")} <kbd>A</kbd>
              </button>
              <button
                className={editing ? "btn secondary" : "btn ghost"}
                disabled={busy}
                onClick={() => setEditing((v) => !v)}
              >
                {t("modify")} <kbd>M</kbd>
              </button>
              <button className="btn danger" disabled={busy} onClick={() => decide(false)}>
                {t("reject")} <kbd>R</kbd>
              </button>
              <span className="keys-hint ltr">{t("keysHint")}</span>
            </div>
          </>
        ) : (
          <p className="status-line">
            {status === "approved" ? `✓ ${t("approved")}` : `✕ ${t("rejected")}`} —{" "}
            {payload.action_summary}
          </p>
        )}
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* ROI strip                                                           */
/* ------------------------------------------------------------------ */

export function RoiStrip({ roi }: { roi: RoiMetrics }) {
  const { t } = useI18n();
  const bc = roi.baseline_comparison;
  return (
    <div className="roi-strip">
      <span className="roi-estimate" title={t("roiBaseline")}>
        {t("roiEstimate")}
      </span>
      <span>
        <strong className="ltr">
          {roi.tasks_completed}/{roi.tasks_total}
        </strong>{" "}
        {t("roiTasks")}
      </span>
      <span>
        <strong className="ltr">{roi.hours_saved.toFixed(1)} h</strong> {t("roiHours")}
      </span>
      <span>
        <strong className="ltr">{Math.round(roi.aed_saved)}</strong> {t("roiAed")}
      </span>
      <span>
        {t("roiMttr")} <strong className="ltr">{roi.mttr_minutes} min</strong>
      </span>
      <span>
        {t("roiAiCost")} <strong className="ltr">${roi.ai_cost_usd.toFixed(2)}</strong>
      </span>
      {typeof bc.improvement_pct === "number" && (
        <span className="ltr" title={t("roiBaseline")}>
          {t("roiBaseline")} : <strong>{bc.improvement_pct}%</strong>
        </span>
      )}
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* Clarification / cannot-do (LLM planner, lot 02)                     */
/* ------------------------------------------------------------------ */

export interface ClarifyItem {
  kind: "clarify";
  id: number;
  question: string;
  reason?: "incomplete" | "cannot_do" | "invalid_plan";
  missing?: string[];
}

export function ClarifyBlock({ item }: { item: ClarifyItem }) {
  const { t } = useI18n();
  const cannot = item.reason === "cannot_do";
  return (
    <div className="block" style={{ borderColor: "var(--status-info)" }}>
      <div className="block-head" style={{ cursor: "default" }}>
        <span
          className="tag"
          style={{ color: "var(--status-info)", borderColor: "var(--status-info)" }}
        >
          {cannot ? "SOMA" : "?"}
        </span>
        <span>{cannot ? t("cannotDoTitle") : t("clarifyTitle")}</span>
      </div>
      <div className="hitl-body">
        <p className="reason" style={{ margin: 0 }}>
          {item.question}
        </p>
        {item.missing && item.missing.length > 0 && (
          <div className="meta-line">
            {t("missingLabel")}: <span className="ltr">{item.missing.join(", ")}</span>
          </div>
        )}
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* Final answer + audit export                                         */
/* ------------------------------------------------------------------ */

export interface FinalItem {
  kind: "final";
  id: number;
  runId?: string;
  payload: {
    answer: string;
    sources?: string[];
    audit_trail?: AuditEntry[];
    roi_metrics?: RoiMetrics | null;
  };
}

export function FinalBlock({ item }: { item: FinalItem }) {
  const { t } = useI18n();
  const { answer, sources = [], audit_trail = [], roi_metrics } = item.payload;
  const [exported, setExported] = useState(false);

  const doExportJson = () => {
    exportAuditJson(audit_trail, item.runId);
    setExported(true);
    setTimeout(() => setExported(false), 2000);
  };
  const doExportPdf = () => {
    exportAuditPdf(audit_trail, { answer, runId: item.runId });
    setExported(true);
    setTimeout(() => setExported(false), 2000);
  };

  return (
    <div className="block final">
      <div className="block-head" style={{ cursor: "default" }}>
        <span
          className="tag"
          style={{ color: "var(--status-ok)", borderColor: "var(--status-ok)" }}
        >
          {t("finalAnswer")}
        </span>
        <span>{t("finalAnswer")}</span>
      </div>
      <div className="answer">
        <p>{answer}</p>
        {roi_metrics && <RoiStrip roi={roi_metrics} />}
        {sources.length > 0 && (
          <div className="sources">
            {sources.map((s) => (
              <span key={s} className="mono ltr">
                {s}
              </span>
            ))}
          </div>
        )}
        {audit_trail.length > 0 && (
          <details style={{ marginTop: 10 }}>
            <summary className="block-head" style={{ padding: "6px 0" }}>
              <Chevron />
              <span style={{ fontSize: 12, color: "var(--muted)" }}>
                {t("auditTrail")} · {audit_trail.length} {t("entries")}
              </span>
            </summary>
            <div className="block-body">
              <div className="export-row">
                <button className="btn secondary" style={{ padding: "6px 12px", fontSize: 12 }} onClick={doExportJson}>
                  {t("exportJson")}
                </button>
                <button className="btn secondary" style={{ padding: "6px 12px", fontSize: 12 }} onClick={doExportPdf}>
                  {t("exportPdf")}
                </button>
                {exported && (
                  <span style={{ fontSize: 11, color: "var(--status-ok)", alignSelf: "center" }}>
                    ✓
                  </span>
                )}
              </div>
              {audit_trail.map((e) => (
                <div key={e.index} style={{ marginTop: 10, fontSize: 12 }}>
                  <div>
                    <span className="mono ltr" style={{ fontSize: 11, color: "var(--accent)" }}>
                      #{e.index}
                    </span>{" "}
                    <AgentTag agent={e.agent} />{" "}
                    <span className="mono ltr" style={{ fontSize: 11 }}>
                      {e.tool}
                    </span>{" "}
                    <span style={{ color: "var(--muted)" }}>
                      {Math.round(e.confidence_score * 100)}%
                      {e.human_decision
                        ? ` · ${t("humanGate")}: ${e.human_decision.validator} — ${e.human_decision.decision === "approved" ? t("approved") : t("rejected")}${e.human_decision.comment ? ` (${e.human_decision.comment})` : ""}`
                        : ""}
                    </span>
                  </div>
                  <div style={{ color: "var(--muted)", marginTop: 2 }}>{e.rationale}</div>
                  {e.evidence.length > 0 && (
                    <div className="mono ltr" style={{ fontSize: 10, color: "var(--muted)" }}>
                      {e.evidence.join(" · ")}
                    </div>
                  )}
                  <div
                    className="mono ltr"
                    style={{ fontSize: 10, color: "var(--muted)", wordBreak: "break-all" }}
                  >
                    hash {e.hash.slice(0, 12)}… ←{" "}
                    {e.prev_hash === "GENESIS" ? "GENESIS" : `${e.prev_hash.slice(0, 12)}…`}
                  </div>
                </div>
              ))}
            </div>
          </details>
        )}
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* Deliverable — versioned downloadable mission output (lot 04)        */
/* ------------------------------------------------------------------ */

export interface DeliverableItem {
  kind: "deliverable";
  id: number;
  payload: {
    id: string;
    run_id: string;
    kind?: string;
    filename: string;
    version?: number;
    size?: number;
  };
}

export function DeliverableBlock({ item }: { item: DeliverableItem }) {
  const { t } = useI18n();
  const p = item.payload;
  const [busy, setBusy] = useState(false);

  const doDownload = async () => {
    setBusy(true);
    try {
      const { downloadDeliverable } = await import("@/lib/api");
      await downloadDeliverable({
        id: p.id,
        filename: p.filename,
        version: p.version ?? 1,
      });
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="block">
      <div className="block-head" style={{ cursor: "default" }}>
        <span
          className="tag"
          style={{ color: "var(--status-ok)", borderColor: "var(--status-ok)" }}
        >
          ↓
        </span>
        <span>{t("deliverable")}</span>
        <span className="mono ltr" style={{ marginInlineStart: "auto", fontSize: 11, color: "var(--muted)" }}>
          {p.filename} · v{p.version ?? 1}
          {p.size ? ` · ${(p.size / 1024).toFixed(1)} KB` : ""}
        </span>
      </div>
      <div className="block-body">
        <button className="btn secondary" style={{ padding: "6px 12px", fontSize: 12 }} onClick={() => void doDownload()} disabled={busy}>
          {busy ? "…" : `⬇ ${t("download")}`}
        </button>
      </div>
    </div>
  );
}
