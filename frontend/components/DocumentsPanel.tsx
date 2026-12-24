"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  deleteDocument,
  listDocuments,
  uploadDocument,
  type DocumentSummary,
} from "@/lib/api";
import { useI18n } from "@/lib/i18n";

function fmtSize(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

/** Lot 04 — point 2: org document repository, attach to next mission. */
export default function DocumentsPanel({
  selected,
  onToggle,
  refreshKey,
}: {
  selected: Set<string>;
  onToggle: (id: string) => void;
  refreshKey: number;
}) {
  const { t } = useI18n();
  const [docs, setDocs] = useState<DocumentSummary[]>([]);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  const reload = useCallback(async () => {
    setDocs(await listDocuments());
  }, []);

  useEffect(() => {
    void reload();
  }, [reload, refreshKey]);

  async function onFile(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    setBusy(true);
    setErr(null);
    try {
      await uploadDocument(file);
      await reload();
    } catch (ex) {
      setErr(ex instanceof Error ? ex.message : String(ex));
    } finally {
      setBusy(false);
    }
  }

  async function onDelete(id: string) {
    await deleteDocument(id);
    if (selected.has(id)) onToggle(id);
    await reload();
  }

  return (
    <section className="panel docs-panel">
      <div className="panel-head">
        <h2>{t("documents")}</h2>
        <button
          className="btn ghost small"
          onClick={() => inputRef.current?.click()}
          disabled={busy}
        >
          {busy ? "…" : `+ ${t("uploadDoc")}`}
        </button>
        <input
          ref={inputRef}
          type="file"
          accept=".pdf,.docx,.xlsx,.xls,.csv"
          hidden
          onChange={onFile}
        />
      </div>
      {err && <p className="doc-err">{err}</p>}
      {docs.length === 0 ? (
        <p className="muted">{t("noDocuments")}</p>
      ) : (
        <ul className="doc-list">
          {docs.map((d) => (
            <li key={d.id} className="doc-item">
              <label className="doc-pick">
                <input
                  type="checkbox"
                  checked={selected.has(d.id)}
                  onChange={() => onToggle(d.id)}
                />
                <span className="doc-name ltr" title={d.filename}>
                  {d.filename}
                </span>
              </label>
              <span className="doc-meta muted mono">
                {fmtSize(d.size)} · {d.extracted_chars.toLocaleString()} ch
              </span>
              <button
                className="icon-btn"
                title={t("deleteDoc")}
                onClick={() => void onDelete(d.id)}
              >
                ×
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
