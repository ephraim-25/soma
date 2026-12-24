"use client";

import { useCallback, useEffect, useState } from "react";
import {
  createSchedule,
  deleteSchedule,
  listSchedules,
  patchSchedule,
  runScheduleNow,
  type ScheduleInfo,
} from "@/lib/api";
import { useI18n } from "@/lib/i18n";

const WEEKDAYS = ["Lun", "Mar", "Mer", "Jeu", "Ven", "Sam", "Dim"];

function fmtDate(iso: string | null): string {
  if (!iso) return "—";
  try {
    return new Date(iso).toLocaleString();
  } catch {
    return iso;
  }
}

/** Lot 04 — point 5: recurring missions; HITL pauses surface in "À valider". */
export default function SchedulesPanel({ refreshKey }: { refreshKey: number }) {
  const { t } = useI18n();
  const [items, setItems] = useState<ScheduleInfo[]>([]);
  const [prompt, setPrompt] = useState("");
  const [frequency, setFrequency] = useState<"hourly" | "daily" | "weekly">("daily");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const reload = useCallback(async () => {
    setItems(await listSchedules());
  }, []);

  useEffect(() => {
    void reload();
  }, [reload, refreshKey]);

  async function onCreate() {
    const text = prompt.trim();
    if (!text || busy) return;
    setBusy(true);
    setErr(null);
    try {
      await createSchedule({ prompt: text, frequency });
      setPrompt("");
      await reload();
    } catch (ex) {
      setErr(ex instanceof Error ? ex.message : String(ex));
    } finally {
      setBusy(false);
    }
  }

  async function onToggle(s: ScheduleInfo) {
    await patchSchedule(s.id, { enabled: !s.enabled });
    await reload();
  }

  async function onDelete(id: string) {
    await deleteSchedule(id);
    await reload();
  }

  async function onRunNow(id: string) {
    setBusy(true);
    setErr(null);
    try {
      await runScheduleNow(id);
      await reload();
    } catch (ex) {
      setErr(ex instanceof Error ? ex.message : String(ex));
    } finally {
      setBusy(false);
    }
  }

  const freqLabel = (f: string) =>
    f === "hourly" ? t("freqHourly") : f === "weekly" ? t("freqWeekly") : t("freqDaily");

  return (
    <section className="panel docs-panel">
      <div className="panel-head">
        <h2>{t("schedules")}</h2>
      </div>
      {err && <p className="doc-err">{err}</p>}
      <div className="sched-create">
        <input
          className="sched-input"
          value={prompt}
          onChange={(e) => setPrompt(e.target.value)}
          placeholder={t("schedulePrompt")}
          disabled={busy}
        />
        <select
          className="scenario-select"
          value={frequency}
          onChange={(e) => setFrequency(e.target.value as typeof frequency)}
          disabled={busy}
        >
          <option value="hourly">{t("freqHourly")}</option>
          <option value="daily">{t("freqDaily")}</option>
          <option value="weekly">{t("freqWeekly")}</option>
        </select>
        <button className="btn ghost small" onClick={() => void onCreate()} disabled={busy || !prompt.trim()}>
          + {t("newSchedule")}
        </button>
      </div>
      {items.length === 0 ? (
        <p className="muted">{t("noSchedules")}</p>
      ) : (
        <ul className="doc-list">
          {items.map((s) => (
            <li key={s.id} className="doc-item">
              <span className="doc-name" title={s.prompt}>
                {s.prompt.length > 60 ? `${s.prompt.slice(0, 60)}…` : s.prompt}
              </span>
              <span className="doc-meta muted">
                {freqLabel(s.frequency)}
                {s.frequency === "weekly" && s.weekday !== null
                  ? ` · ${WEEKDAYS[s.weekday]}`
                  : ""}
                {" · "}
                {t("nextRun")} {fmtDate(s.next_run_at)}
              </span>
              <span className={`mission-status ${s.enabled ? "st-done" : ""}`}>
                {s.enabled ? t("enabled") : t("disabled")}
              </span>
              <button className="btn ghost small" disabled={busy} onClick={() => void onRunNow(s.id)}>
                {t("runNow")}
              </button>
              <button className="btn ghost small" onClick={() => void onToggle(s)}>
                {s.enabled ? "⏸" : "▶"}
              </button>
              <button className="icon-btn" title={t("deleteDoc")} onClick={() => void onDelete(s.id)}>
                ×
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
