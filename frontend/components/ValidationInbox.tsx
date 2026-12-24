"use client";

import type { PendingApproval } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

function fmtExpiry(iso: string | null): string {
  if (!iso) return "";
  try {
    return new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  } catch {
    return "";
  }
}

/** Lot 04 — point 7: centralized « À valider » inbox across all missions. */
export default function ValidationInbox({
  approvals,
  busy,
  onApprove,
  onReject,
}: {
  approvals: PendingApproval[];
  busy: boolean;
  onApprove: (approvalId: string) => void;
  onReject: (approvalId: string) => void;
}) {
  const { t } = useI18n();

  return (
    <section className="panel inbox-panel" id="validation-inbox">
      <div className="panel-head">
        <h2>✓ {t("validationInbox")}</h2>
        <span className="mission-status st-awaiting">{approvals.length}</span>
      </div>
      {approvals.length === 0 ? (
        <p className="muted">{t("noPending")}</p>
      ) : (
        <ul className="doc-list">
          {approvals.map((a) => (
            <li key={a.approval_id} className="doc-item">
              <div style={{ flex: 1, minWidth: 0 }}>
                <div className="doc-name" title={a.action_summary}>
                  {a.action_summary || a.step_id || a.run_id.slice(0, 8)}
                </div>
                <div className="doc-meta muted">
                  {a.prompt.length > 70 ? `${a.prompt.slice(0, 70)}…` : a.prompt}
                  {a.expires_at && (
                    <>
                      {" · "}
                      {t("expiresAt")} {fmtExpiry(a.expires_at)}
                    </>
                  )}
                </div>
              </div>
              {a.risk_level === "irreversible" && (
                <span className="mission-status st-awaiting">🔒</span>
              )}
              <button
                className="btn"
                style={{ padding: "3px 10px", fontSize: 11 }}
                disabled={busy}
                onClick={() => onApprove(a.approval_id)}
              >
                {t("approve")}
              </button>
              <button
                className="btn ghost"
                style={{ padding: "3px 10px", fontSize: 11 }}
                disabled={busy}
                onClick={() => onReject(a.approval_id)}
              >
                {t("reject")}
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
