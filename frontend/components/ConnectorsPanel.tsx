"use client";

import { useCallback, useEffect, useState } from "react";
import {
  connectProvider,
  disconnectProvider,
  listConnectors,
  type ConnectorInfo,
  type ConnectorsResponse,
} from "@/lib/api";
import { useI18n } from "@/lib/i18n";

const CATEGORY_LABEL: Record<string, string> = {
  email: "E-mail",
  calendar: "Agenda",
  storage: "Stockage",
  chat: "Chat",
};

/** Lot 04 — point 4: OAuth connector grants (mock consent in demo mode). */
export default function ConnectorsPanel({ refreshKey }: { refreshKey: number }) {
  const { t } = useI18n();
  const [data, setData] = useState<ConnectorsResponse>({
    catalog: [],
    connected: [],
    mode: "mock",
  });
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const reload = useCallback(async () => {
    setData(await listConnectors());
  }, []);

  useEffect(() => {
    void reload();
  }, [reload, refreshKey]);

  const connectedProviders = new Set(data.connected.map((c) => c.provider));

  async function onConnect(provider: string) {
    setBusy(provider);
    setErr(null);
    try {
      await connectProvider(provider);
      await reload();
    } catch (ex) {
      setErr(ex instanceof Error ? ex.message : String(ex));
    } finally {
      setBusy(null);
    }
  }

  async function onDisconnect(c: ConnectorInfo) {
    setBusy(c.id);
    setErr(null);
    try {
      await disconnectProvider(c.id);
      await reload();
    } catch (ex) {
      setErr(ex instanceof Error ? ex.message : String(ex));
    } finally {
      setBusy(null);
    }
  }

  if (data.catalog.length === 0) return null;

  return (
    <section className="panel docs-panel">
      <div className="panel-head">
        <h2>{t("connectors")}</h2>
        {data.mode === "mock" && (
          <span className="mission-status st-running">{t("connectorMock")}</span>
        )}
      </div>
      {err && <p className="doc-err">{err}</p>}
      <ul className="doc-list">
        {data.catalog.map((p) => {
          const isConnected = connectedProviders.has(p.provider);
          const grant = data.connected.find((c) => c.provider === p.provider);
          return (
            <li key={p.provider} className="doc-item">
              <span className="doc-name">
                {p.label}
                <span className="doc-meta muted" style={{ marginInlineStart: 8 }}>
                  {CATEGORY_LABEL[p.category ?? ""] ?? p.category}
                </span>
              </span>
              {isConnected ? (
                <>
                  <span className="mission-status st-done">{t("connected")}</span>
                  <button
                    className="btn ghost small"
                    disabled={busy === grant?.id}
                    onClick={() => grant && void onDisconnect(grant)}
                  >
                    {t("disconnect")}
                  </button>
                </>
              ) : (
                <button
                  className="btn ghost small"
                  disabled={busy === p.provider}
                  onClick={() => void onConnect(p.provider ?? "")}
                >
                  {busy === p.provider ? "…" : t("connect")}
                </button>
              )}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
