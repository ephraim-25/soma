import type { AuditEntry } from "./types";

/** Download the chained audit trail as JSON (F03). */
export function exportAuditJson(audit: AuditEntry[], runId?: string): void {
  const payload = {
    exported_at: new Date().toISOString(),
    run_id: runId ?? null,
    chain: "sha256",
    genesis: "GENESIS",
    entries: audit,
  };
  const blob = new Blob([JSON.stringify(payload, null, 2)], {
    type: "application/json",
  });
  download(blob, `soma-audit-${runId ?? Date.now()}.json`);
}

/**
 * Export a clean printable report; the user saves it as PDF via the print
 * dialog — no heavy PDF dependency, works offline.
 */
export function exportAuditPdf(
  audit: AuditEntry[],
  meta: { answer?: string; runId?: string },
): void {
  const rows = audit
    .map(
      (e) => `<tr>
        <td>${e.index}</td>
        <td>${escapeHtml(e.timestamp)}</td>
        <td>${escapeHtml(e.agent)}</td>
        <td class="mono">${escapeHtml(e.tool)}</td>
        <td>${escapeHtml(e.rationale)}</td>
        <td class="num">${Math.round(e.confidence_score * 100)}%</td>
        <td>${e.human_decision ? `${escapeHtml(e.human_decision.decision)}${e.human_decision.comment ? " — " + escapeHtml(e.human_decision.comment) : ""}` : "—"}</td>
        <td class="mono small">${e.hash.slice(0, 16)}…</td>
        <td class="mono small">${e.prev_hash === "GENESIS" ? "GENESIS" : e.prev_hash.slice(0, 16) + "…"}</td>
      </tr>`,
    )
    .join("");

  const html = `<!doctype html><html><head><meta charset="utf-8"><title>SOMA Audit — ${escapeHtml(meta.runId ?? "")}</title>
<style>
  body{font-family:Inter,system-ui,sans-serif;margin:32px;color:#141414;font-size:12px}
  h1{font-size:18px;margin:0 0 4px} .sub{color:#6B6560;margin-bottom:16px}
  table{border-collapse:collapse;width:100%} th,td{border:1px solid #EDE4DB;padding:5px 7px;text-align:left;vertical-align:top}
  th{background:#FFF8F2} .mono{font-family:'JetBrains Mono',monospace;font-size:10px}
  .small{font-size:9px;word-break:break-all} .num{font-variant-numeric:tabular-nums}
  .answer{background:#FFF8F2;border:1px solid #EDE4DB;border-radius:8px;padding:10px;margin-bottom:16px}
  @media print{body{margin:12mm}}
</style></head><body>
<h1>SOMA — Audit trail</h1>
<div class="sub">Run ${escapeHtml(meta.runId ?? "—")} · exporté le ${escapeHtml(new Date().toLocaleString("fr-FR"))} · chaîne SHA-256 (${audit.length} entrées)</div>
${meta.answer ? `<div class="answer"><strong>Décision finale :</strong> ${escapeHtml(meta.answer)}</div>` : ""}
<table><thead><tr><th>#</th><th>Horodatage</th><th>Agent</th><th>Outil</th><th>Rationale</th><th>Confiance</th><th>Décision humaine</th><th>Hash</th><th>Prev hash</th></tr></thead>
<tbody>${rows}</tbody></table>
</body></html>`;

  const win = window.open("", "_blank", "width=900,height=700");
  if (!win) return; // popup blocked — caller may fall back
  win.document.write(html);
  win.document.close();
  win.focus();
  setTimeout(() => win.print(), 300);
}

function escapeHtml(s: string): string {
  return s
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function download(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}
