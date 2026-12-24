"use client";

import type { MissionSummary } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

const STATUS_CLASS: Record<string, string> = {
  running: "st-running",
  awaiting_approval: "st-awaiting",
  done: "st-done",
};

function statusLabel(status: string, t: (k: "awaitingStatus" | "doneStatus" | "runningStatus") => string): string {
  if (status === "awaiting_approval") return t("awaitingStatus");
  if (status === "done") return t("doneStatus");
  return t("runningStatus");
}

/** Lot 04 — workspace: durable mission list with status + HITL resume. */
export default function MissionsPanel({
  missions,
  busy,
  onApprove,
  onReject,
}: {
  missions: MissionSummary[];
  busy: boolean;
  onApprove: (approvalId: string) => void;
  onReject: (approvalId: string) => void;
}) {
  const { t } = useI18n();
  if (missions.length === 0) return null;

  return (
    <section className="missions-panel">
      <div className="missions-head">
        <span className="tag plan">{t("navMissions")}</span>
        <span style={{ color: "var(--muted)", fontSize: 11 }}>{missions.length}</span>
      </div>
      <ul className="missions-list">
        {missions.map((m) => (
          <li key={m.run_id} className="mission-row">
            <div className="mission-main">
              <span className={`mission-status ${STATUS_CLASS[m.status] ?? ""}`}>
                {statusLabel(m.status, t)}
              </span>
              <span className="mission-prompt" title={m.prompt}>
                {m.prompt}
              </span>
              <span className="mono ltr mission-meta">
                {m.scenario_id} · {m.steps_done}/{m.steps_total}
              </span>
            </div>
            {m.approval && (
              <div className="mission-actions">
                <span className="mission-approval ltr" title={m.approval.action_summary}>
                  {m.approval.action_summary.slice(0, 60)}
                </span>
                <button
                  className="btn"
                  style={{ padding: "3px 10px", fontSize: 11 }}
                  disabled={busy}
                  onClick={() => onApprove(m.approval!.approval_id)}
                >
                  {t("approve")}
                </button>
                <button
                  className="btn ghost"
                  style={{ padding: "3px 10px", fontSize: 11 }}
                  disabled={busy}
                  onClick={() => onReject(m.approval!.approval_id)}
                >
                  {t("reject")}
                </button>
              </div>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
