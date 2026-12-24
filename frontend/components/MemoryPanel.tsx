"use client";

import { useCallback, useEffect, useState } from "react";
import {
  createMemory,
  deleteMemory,
  listMemory,
  updateMemory,
  type MemoryEntry,
} from "@/lib/api";
import { useI18n } from "@/lib/i18n";

const CATEGORIES = ["procedure", "contact", "preference"] as const;

function catLabel(
  t: (k: "memProcedure" | "memContact" | "memPreference") => string,
  c: string,
): string {
  if (c === "procedure") return t("memProcedure");
  if (c === "contact") return t("memContact");
  return t("memPreference");
}

/** Lot 04 — point 6: editable company memory (procedures, contacts, prefs). */
export default function MemoryPanel({ refreshKey }: { refreshKey: number }) {
  const { t } = useI18n();
  const [items, setItems] = useState<MemoryEntry[]>([]);
  const [editing, setEditing] = useState<string | null>(null);
  const [draft, setDraft] = useState({ category: "preference", title: "", content: "" });
  const [adding, setAdding] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const reload = useCallback(async () => {
    setItems(await listMemory());
  }, []);

  useEffect(() => {
    void reload();
  }, [reload, refreshKey]);

  function startEdit(m: MemoryEntry) {
    setEditing(m.id);
    setDraft({ category: m.category, title: m.title, content: m.content });
    setAdding(false);
  }

  async function save() {
    setErr(null);
    try {
      if (editing) {
        await updateMemory(editing, draft);
        setEditing(null);
      } else {
        await createMemory(draft);
        setAdding(false);
        setDraft({ category: "preference", title: "", content: "" });
      }
      await reload();
    } catch (ex) {
      setErr(ex instanceof Error ? ex.message : String(ex));
    }
  }

  async function onDelete(id: string) {
    await deleteMemory(id);
    await reload();
  }

  const form = (
    <div className="mem-form">
      <select
        className="scenario-select"
        value={draft.category}
        onChange={(e) => setDraft({ ...draft, category: e.target.value })}
      >
        {CATEGORIES.map((c) => (
          <option key={c} value={c}>{catLabel(t, c)}</option>
        ))}
      </select>
      <input
        className="sched-input"
        placeholder={t("memTitle")}
        value={draft.title}
        onChange={(e) => setDraft({ ...draft, title: e.target.value })}
      />
      <textarea
        className="sched-input mem-textarea"
        placeholder={t("memContent")}
        value={draft.content}
        onChange={(e) => setDraft({ ...draft, content: e.target.value })}
      />
      <div className="mem-actions">
        <button className="btn ghost small" onClick={() => void save()} disabled={!draft.title.trim()}>
          {t("memSave")}
        </button>
        <button
          className="btn ghost small"
          onClick={() => {
            setEditing(null);
            setAdding(false);
            setDraft({ category: "preference", title: "", content: "" });
          }}
        >
          {t("memCancel")}
        </button>
      </div>
    </div>
  );

  return (
    <section className="panel docs-panel">
      <div className="panel-head">
        <h2>{t("memory")}</h2>
        <button className="btn ghost small" onClick={() => { setAdding(true); setEditing(null); }}>
          + {t("memAdd")}
        </button>
      </div>
      {err && <p className="doc-err">{err}</p>}
      {adding && form}
      {items.length === 0 && !adding ? (
        <p className="muted">{t("noMemory")}</p>
      ) : (
        <ul className="doc-list">
          {items.map((m) => (
            <li key={m.id} className="doc-item" style={{ alignItems: "flex-start" }}>
              {editing === m.id ? (
                <div style={{ flex: 1 }}>{form}</div>
              ) : (
                <>
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <div className="doc-name">
                      <span className="mission-status st-running" style={{ marginInlineEnd: 6 }}>
                        {catLabel(t, m.category)}
                      </span>
                      {m.title}
                    </div>
                    {m.content && (
                      <div className="doc-meta muted" style={{ whiteSpace: "pre-wrap" }}>
                        {m.content}
                      </div>
                    )}
                  </div>
                  <button className="btn ghost small" onClick={() => startEdit(m)}>
                    {t("memEdit")}
                  </button>
                  <button className="icon-btn" title={t("deleteDoc")} onClick={() => void onDelete(m.id)}>
                    ×
                  </button>
                </>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
