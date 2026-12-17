"use client";

import { useEffect, useRef, useState } from "react";
import { useI18n } from "@/lib/i18n";
import { exportAuditJson, exportAuditPdf } from "@/lib/export";
import type {
  AgentName,
  AuditEntry,
  HitlRequiredEvent,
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

function confidenceClass(score: number, rejected?: boolean, blocked?: boolean): string {
  if (rejected || blocked) return "conf rejected";
  if (score >= 0.8) return "conf high";
  if (score >= 0.6) return "conf mid";
  return "conf low";
}

function ConfidenceBadge({
  score,
  rejected,
  blocked,
}: {
  score: number;
  rejected?: boolean;
  blocked?: boolean;
}) {
  const { t } = useI18n();
  const label = blocked
    ? t("confidenceBlocked")
    : rejected
      ? t("confidenceRejected")
      : `${Math.round(score * 100)}%`;
  return <span className={confidenceClass(score, rejected, blocked)}>{label}</span>;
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

export function HitlCard({
  item,
  busy,
  onDecide,
}: {
  item: HitlItem;
  busy: boolean;
  onDecide: (approved: boolean, comment: string | null) => void;
}) {
  const { t } = useI18n();
  const { payload, status } = item;
  const [comment, setComment] = useState("");
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const irreversible = payload.risk_level === "irreversible";
  const cls = `block hitl ${status}${irreversible ? " irreversible" : ""}`;

  const isBlocked =
    payload.reason?.includes("bloqu") || payload.action_summary?.startsWith("BLOQUÉ");
  const kindLabel =
    payload.kind === "action"
      ? t("hitlApproval")
      : isBlocked
        ? t("hitlBlocked")
        : t("hitlLowConf");

  /* Keyboard shortcuts A / M / R when no field has focus. */
  useEffect(() => {
    if (status !== "pending" || busy) return;
    const onKey = (e: KeyboardEvent) => {
      if (isEditableTarget(e.target)) return;
      if (e.repeat || e.ctrlKey || e.metaKey || e.altKey) return;
      const key = e.key.toLowerCase();
      if (key === "a") {
        e.preventDefault();
        onDecide(true, comment.trim() || null);
      } else if (key === "m") {
        e.preventDefault();
        textareaRef.current?.focus();
      } else if (key === "r") {
        e.preventDefault();
        onDecide(false, comment.trim() || null);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [status, busy, comment, onDecide]);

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
            <div className="actions">
              <button
                className="btn"
                disabled={busy}
                onClick={() => onDecide(true, comment.trim() || null)}
              >
                {t("approve")} <kbd>A</kbd>
              </button>
              <button
                className="btn secondary"
                disabled={busy}
                onClick={() => textareaRef.current?.focus()}
              >
                {t("modify")} <kbd>M</kbd>
              </button>
              <button
                className="btn danger"
                disabled={busy}
                onClick={() => onDecide(false, comment.trim() || null)}
              >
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
                        ? ` · ${t("humanGate")}: ${e.human_decision.decision === "approved" ? t("approved") : t("rejected")}${e.human_decision.comment ? ` (${e.human_decision.comment})` : ""}`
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
