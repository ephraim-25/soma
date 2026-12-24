"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  ApiError,
  approveRun,
  checkHealth,
  getMe,
  listMissions,
  listPendingApprovals,
  listScenarios,
  prepareDemo,
  logout,
  startRun,
  type AuthUser,
  type MissionSummary,
  type PendingApproval,
} from "@/lib/api";
import { I18nProvider, SCENARIO_I18N, useI18n, type Lang } from "@/lib/i18n";
import type {
  AgentName,
  ChatMessage,
  ClarificationEvent,
  DeliverableEvent,
  HitlRequiredEvent,
  PlanEvent,
  PlanOverrides,
  PlanStep,
  RoiMetrics,
  ScenarioInfo,
  SomaEvent,
  StepStatus,
  ToolCallEvent,
  ToolResultEvent,
} from "@/lib/types";
import AuthScreen from "./Auth";
import MissionsPanel from "./Missions";
import DocumentsPanel from "./DocumentsPanel";
import ConnectorsPanel from "./ConnectorsPanel";
import SchedulesPanel from "./SchedulesPanel";
import MemoryPanel from "./MemoryPanel";
import ValidationInbox from "./ValidationInbox";
import {
  ClarifyBlock,
  DeliverableBlock,
  FinalBlock,
  HitlCard,
  PlanBlock,
  RoiStrip,
  ToolBlock,
  type ClarifyItem,
  type DeliverableItem,
  type FinalItem,
  type HitlItem,
  type HitlStatus,
  type ToolItem,
} from "./blocks";

type PlanItem = {
  kind: "plan";
  id: number;
  steps: PlanStep[];
  version: number;
  replan: boolean;
};
type ConsoleItem =
  | PlanItem
  | ToolItem
  | HitlItem
  | ClarifyItem
  | FinalItem
  | DeliverableItem;

type RunStatus = "idle" | "running" | "awaiting" | "done";
type ServerStatus = "checking" | "ready" | "down";

const HEALTH_POLL_MS = 2500;
const HEALTH_MAX_ATTEMPTS = 24; // ~1 min of wake-up retries for free-tier backends

const AGENTS: { name: AgentName; descKey: "agentOps" | "agentService" | "agentGuard"; color: string }[] = [
  { name: "SOMA-OPS", descKey: "agentOps", color: "#7c3aed" },
  { name: "SOMA-SERVICE", descKey: "agentService", color: "#2563eb" },
  { name: "SOMA-GUARD", descKey: "agentGuard", color: "#c2410c" },
];

export default function RunConsole() {
  return (
    <I18nProvider>
      <Shell />
    </I18nProvider>
  );
}

function Shell() {
  const { t, lang, setLang, theme, setTheme, dir } = useI18n();
  // Lot 03: session auth — undefined while probing, null = show login.
  const [user, setUser] = useState<AuthUser | null | undefined>(undefined);
  const [prompt, setPrompt] = useState("");
  const [scenarioId, setScenarioId] = useState<string>("__free__");
  const [scenarios, setScenarios] = useState<ScenarioInfo[]>([]);
  const [items, setItems] = useState<ConsoleItem[]>([]);
  const [status, setStatus] = useState<RunStatus>("idle");
  const [server, setServer] = useState<ServerStatus>("checking");
  const [error, setError] = useState<string | null>(null);
  const [liveRoi, setLiveRoi] = useState<RoiMetrics | null>(null);
  const [planOrder, setPlanOrder] = useState<string[] | null>(null);
  const [planExcluded, setPlanExcluded] = useState<Set<string>>(new Set());
  const [lastRun, setLastRun] = useState<{
    prompt: string;
    scenarioId: string;
  } | null>(null);
  // Lot 04: durable workspace — mission list survives page reloads.
  const [missions, setMissions] = useState<MissionSummary[]>([]);
  const [pendingApprovals, setPendingApprovals] = useState<PendingApproval[]>([]);
  const [selectedDocs, setSelectedDocs] = useState<Set<string>>(new Set());
  const [docRefresh, setDocRefresh] = useState(0);

  const [demoReady, setDemoReady] = useState(false);
  const setupDemo = async () => {
    setError(null);
    try {
      await prepareDemo();
      setDemoReady(true);
      setDocRefresh((n) => n + 1);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Erreur inattendue");
    }
  };

  const idRef = useRef(0);
  const nextId = () => ++idRef.current;
  // Conversation support (lot 02): turns sent to the planner + parent mission.
  const historyRef = useRef<ChatMessage[]>([]);
  const lastRunIdRef = useRef<string | null>(null);
  const busy = status === "running" || status === "awaiting";

  /* Resolve the session cookie once on mount (lot 03). */
  useEffect(() => {
    let cancelled = false;
    getMe().then((u) => {
      if (!cancelled) setUser(u);
    });
    return () => {
      cancelled = true;
    };
  }, []);

  /* Silent wake-up ping on mount (free-tier backend cold start). */
  useEffect(() => {
    let cancelled = false;
    let attempts = 0;
    const tick = async () => {
      const ok = await checkHealth();
      if (cancelled) return;
      if (ok) {
        setServer("ready");
        return;
      }
      attempts += 1;
      if (attempts >= HEALTH_MAX_ATTEMPTS) {
        setServer("down");
        return;
      }
      setTimeout(tick, HEALTH_POLL_MS);
    };
    tick();
    return () => {
      cancelled = true;
    };
  }, []);

  /* Load scripted scenarios (GET /scenarios) — requires auth (lot 03). */
  useEffect(() => {
    if (!user) return;
    listScenarios().then((list) => {
      setScenarios(list);
      if (list.length > 0 && !list.some((s) => s.id === scenarioId)) {
        setScenarioId(list[0].id);
      }
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user]);

  /* Refresh the durable mission list + validation inbox (lot 04). */
  const refreshMissions = useCallback(() => {
    listMissions().then(setMissions);
    listPendingApprovals().then(setPendingApprovals);
  }, []);
  useEffect(() => {
    if (user) refreshMissions();
  }, [user, status, refreshMissions]);

  /* Reset plan edits when the scenario changes. */
  useEffect(() => {
    setPlanOrder(null);
    setPlanExcluded(new Set());
  }, [scenarioId]);

  const selectedScenario = scenarios.find((s) => s.id === scenarioId) ?? null;
  const origOrder = (selectedScenario?.steps ?? []).map((s) => s.step_id);
  const displayOrder = planOrder ?? origOrder;

  const moveStep = (stepId: string, dir: -1 | 1) => {
    const order = [...displayOrder];
    const i = order.indexOf(stepId);
    const j = i + dir;
    if (i < 0 || j < 0 || j >= order.length) return;
    [order[i], order[j]] = [order[j], order[i]];
    setPlanOrder(order);
  };

  const toggleExclude = (stepId: string) => {
    setPlanExcluded((prev) => {
      const next = new Set(prev);
      if (next.has(stepId)) next.delete(stepId);
      else next.add(stepId);
      return next;
    });
  };

  const buildOverrides = () => {
    if (!selectedScenario) return null;
    const reordered = displayOrder.some((id, i) => id !== origOrder[i]);
    const exclude = [...planExcluded];
    if (!reordered && exclude.length === 0) return null;
    return {
      exclude_step_ids: exclude.length ? exclude : undefined,
      order: reordered ? displayOrder : undefined,
    };
  };

  /* Fold a contract event into the console items. */
  const handleEvent = useCallback((event: SomaEvent) => {
    if (event.type === "hitl_required") setStatus("awaiting");
    if (event.type === "final_answer") {
      setStatus("done");
      lastRunIdRef.current = event.run_id;
      const ans = (event.payload as { answer?: string }).answer;
      if (ans) {
        historyRef.current = [
          ...historyRef.current,
          { role: "assistant" as const, content: ans },
        ].slice(-50);
      }
    }
    if (event.type === "clarification") {
      setStatus("idle");
      const e = event as ClarificationEvent;
      lastRunIdRef.current = event.run_id;
      historyRef.current = [
        ...historyRef.current,
        { role: "assistant" as const, content: e.payload.question },
      ].slice(-50);
    }
    const roi = (event.payload as { roi_metrics?: RoiMetrics | null }).roi_metrics;
    if (roi) setLiveRoi(roi);

    setItems((prev) => {
      const patchStep = (stepId: string, patch: Partial<PlanStep>): ConsoleItem[] =>
        prev.map((i) =>
          i.kind === "plan"
            ? { ...i, steps: i.steps.map((s) => (s.step_id === stepId ? { ...s, ...patch } : s)) }
            : i,
        );

      switch (event.type) {
        case "plan": {
          const e = event as PlanEvent;
          const existing = prev.findIndex((i) => i.kind === "plan");
          const item: PlanItem = {
            kind: "plan",
            id: existing >= 0 ? (prev[existing] as PlanItem).id : nextId(),
            steps: e.payload.steps,
            version: e.payload.version,
            replan: e.payload.replan,
          };
          if (existing >= 0) {
            const next = [...prev];
            next[existing] = item;
            return next;
          }
          return [...prev, item];
        }
        case "tool_call": {
          const e = event as ToolCallEvent;
          const base = patchStep(e.payload.step_id, { status: "running" });
          return [...base, { kind: "tool", id: nextId(), call: e.payload, result: undefined }];
        }
        case "tool_result": {
          const e = event as ToolResultEvent;
          const p = e.payload;
          const stepStatus: StepStatus = p.blocked
            ? "blocked"
            : p.rejected
              ? "rejected"
              : "done";
          const base = patchStep(p.step_id, { status: stepStatus });
          const idx = [...base]
            .reverse()
            .findIndex((i) => i.kind === "tool" && !(i as ToolItem).result);
          if (idx === -1) return base;
          const realIdx = base.length - 1 - idx;
          const next = [...base];
          next[realIdx] = { ...(next[realIdx] as ToolItem), result: p };
          return next;
        }
        case "hitl_required": {
          const e = event as HitlRequiredEvent;
          const stepId = (
            e.payload.saved_state as { pending?: { step_id?: string } } | undefined
          )?.pending?.step_id;
          const base = stepId ? patchStep(stepId, { status: "awaiting_approval" }) : prev;
          return [
            ...base,
            { kind: "hitl", id: nextId(), payload: e.payload, status: "pending" },
          ];
        }
        case "final_answer":
          return [
            ...prev,
            { kind: "final", id: nextId(), runId: event.run_id, payload: event.payload },
          ];
        case "clarification": {
          const e = event as ClarificationEvent;
          return [
            ...prev,
            {
              kind: "clarify",
              id: nextId(),
              question: e.payload.question,
              reason: e.payload.reason,
              missing: e.payload.missing,
            },
          ];
        }
        case "deliverable": {
          const e = event as DeliverableEvent;
          return [
            ...prev,
            { kind: "deliverable", id: nextId(), payload: e.payload },
          ];
        }
        default:
          return prev;
      }
    });
  }, []);

  const launch = async (
    text: string,
    scenario: string,
    overrides: ReturnType<typeof buildOverrides>,
    history: ChatMessage[],
    parentRunId: string | null,
  ) => {
    setError(null);
    setItems([]);
    setLiveRoi(null);
    idRef.current = 0;
    setStatus("running");
    try {
      await startRun(
        {
          prompt: text,
          // "__free__" = no scripted scenario -> LLM planner builds the plan.
          scenario_id: scenario === "__free__" ? null : scenario,
          language: lang,
          plan_overrides: overrides,
          history,
          parent_run_id: parentRunId,
          document_ids: selectedDocs.size ? [...selectedDocs] : undefined,
        },
        handleEvent,
      );
      setStatus((s) => (s === "running" ? "idle" : s));
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        setUser(null); // session expired mid-run -> back to login
        return;
      }
      setError(err instanceof ApiError ? err.message : "Erreur inattendue");
      setStatus("idle");
    }
  };

  const run = () => {
    const text = prompt.trim();
    if (!text || busy) return;
    const history = [...historyRef.current, { role: "user" as const, content: text }].slice(-50);
    historyRef.current = history;
    setLastRun({ prompt: text, scenarioId });
    void launch(text, scenarioId, buildOverrides(), history, lastRunIdRef.current);
  };

  const replay = () => {
    if (!lastRun || busy) return;
    void launch(
      lastRun.prompt,
      lastRun.scenarioId,
      buildOverrides(),
      historyRef.current,
      lastRunIdRef.current,
    );
  };

  const decide = async (
    hitlId: number,
    approved: boolean,
    comment: string | null,
    edits?: { modified_plan?: PlanOverrides | null; action_params?: Record<string, unknown> | null },
  ) => {
    const hitl = items.find((i): i is HitlItem => i.kind === "hitl" && i.id === hitlId);
    if (!hitl || hitl.status !== "pending") return;
    setError(null);
    setItems((prev) =>
      prev.map((i) =>
        i.kind === "hitl" && i.id === hitlId
          ? { ...i, status: approved ? ("approved" as HitlStatus) : ("rejected" as HitlStatus) }
          : i,
      ),
    );
    setStatus("running");
    try {
      await approveRun(
        {
          approval_id: hitl.payload.approval_id,
          approved,
          comment,
          modified_plan: edits?.modified_plan ?? null,
          action_params: edits?.action_params ?? null,
        },
        handleEvent,
      );
      setStatus((s) => (s === "running" ? "idle" : s));
    } catch (err) {
      setItems((prev) =>
        prev.map((i) =>
          i.kind === "hitl" && i.id === hitlId ? { ...i, status: "pending" as HitlStatus } : i,
        ),
      );
      setError(err instanceof ApiError ? err.message : "Erreur inattendue");
      setStatus("awaiting");
      if (err instanceof ApiError && err.status === 401) setUser(null);
    }
  };

  /* Approve/reject straight from the missions list (lot 04 resume). */
  const submitApproval = async (approvalId: string, approved: boolean) => {
    setError(null);
    setStatus("running");
    try {
      await approveRun(
        {
          approval_id: approvalId,
          approved,
          comment: null,
          modified_plan: null,
          action_params: null,
        },
        handleEvent,
      );
      setStatus((s) => (s === "running" ? "idle" : s));
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        setUser(null);
        return;
      }
      setError(err instanceof ApiError ? err.message : "Erreur inattendue");
      setStatus("awaiting");
    } finally {
      refreshMissions();
    }
  };

  const signOut = async () => {
    await logout();
    setUser(null);
    setItems([]);
    setStatus("idle");
    historyRef.current = [];
    lastRunIdRef.current = null;
  };

  const serverLabel =
    server === "ready" ? t("backendReady") : server === "checking" ? t("backendWaking") : t("backendDown");

  const scenarioLabel = (s: ScenarioInfo) => SCENARIO_I18N[s.id]?.[lang]?.title ?? s.title;
  const scenarioDesc = (s: ScenarioInfo) =>
    SCENARIO_I18N[s.id]?.[lang]?.description ?? s.description;

  const pendingHitl = items.filter((i) => i.kind === "hitl" && i.status === "pending").length;
  const pendingCount = Math.max(pendingHitl, pendingApprovals.length);
  const stepById = new Map((selectedScenario?.steps ?? []).map((s) => [s.step_id, s]));

  const scrollTo = (sel: string, openDetails = false) => {
    const el = document.querySelector(sel);
    if (!el) return;
    if (openDetails) {
      const d = el.closest("details") as HTMLDetailsElement | null;
      if (d) d.open = true;
    }
    el.scrollIntoView({ behavior: "smooth", block: "center" });
  };

  if (user === undefined) {
    return (
      <div className="auth-wrap">
        <div className="auth-card" style={{ textAlign: "center", color: "var(--muted)" }}>
          SOMA…
        </div>
      </div>
    );
  }
  if (user === null) {
    return <AuthScreen onAuth={setUser} />;
  }

  return (
    <div className="shell">
      {/* ------------------------- Sidebar ------------------------- */}
      <aside className="sidebar">
        <nav className="nav-list">
          <a className="nav-item" href="#missions" onClick={(e) => { e.preventDefault(); scrollTo("#missions"); }}>
            ◈ {t("navMissions")}
          </a>
          <button
            className="nav-item"
            style={{ background: "none", border: "none", textAlign: "start", cursor: "pointer", font: "inherit" }}
            onClick={() => scrollTo("#validation-inbox")}
          >
            ✓ {t("navValidations")}
            {pendingCount > 0 && <span className="nav-badge">{pendingCount}</span>}
          </button>
          <button
            className="nav-item"
            style={{ background: "none", border: "none", textAlign: "start", cursor: "pointer", font: "inherit" }}
            onClick={() => scrollTo(".final details", true)}
          >
            ≡ {t("navAudit")}
          </button>
        </nav>
        <div>
          <h2>{t("agentsTitle")}</h2>
          {AGENTS.map((a) => (
            <div className="agent-row" key={a.name}>
              <span className="agent-dot" style={{ background: a.color }} />
              <div>
                <div className="agent-name ltr">{a.name}</div>
                <div className="agent-desc">{t(a.descKey)}</div>
              </div>
            </div>
          ))}
          <div className="agent-row">
            <span className="agent-dot" style={{ background: "var(--accent)" }} />
            <div>
              <div className="agent-name ltr">SOMA</div>
              <div className="agent-desc">{t("subtitle").split("—")[0].trim()}</div>
            </div>
          </div>
        </div>
        <div>
          <h2>{t("backendReady")}</h2>
          <span className="server-status" style={{ border: "none", padding: 0, background: "none" }}>
            <span className={`dot ${server === "ready" ? "ready" : server === "checking" ? "waking" : ""}`} />
            {serverLabel}
          </span>
        </div>
        <div className="sidebar-user">
          <div className="agent-name" style={{ fontSize: 12 }}>{user.name}</div>
          <div className="agent-desc ltr" style={{ fontSize: 10 }}>
            {user.org_name} · {user.role}
          </div>
          <button className="btn ghost" style={{ marginTop: 6, padding: "4px 10px", fontSize: 11 }} onClick={signOut}>
            {t("signOut")}
          </button>
        </div>
      </aside>

      {/* -------------------------- Main --------------------------- */}
      <main className="main" dir={dir}>
        <div className="page-inner">
          <header className="header">
            <div className="brand">
              {/* eslint-disable-next-line @next/next/no-img-element -- static local asset, exact ratio preserved */}
              <img
                src="/logo-soma.jpeg"
                alt="SOMA"
                className="brand-logo"
                width={150}
                height={40}
                style={{ height: 34, width: "auto", display: "block" }}
              />
              <div className="sub">{t("subtitle")}</div>
            </div>
            <div className="toolbar">
              <button
                className="icon-btn"
                onClick={() => setTheme(theme === "light" ? "dark" : "light")}
                title={theme === "light" ? "Dark" : "Light"}
              >
                {theme === "light" ? "◐" : "◑"}
              </button>
              <div className="scenario" style={{ display: "inline-flex" }} role="tablist">
                {(["fr", "en", "ar"] as Lang[]).map((l) => (
                  <button
                    key={l}
                    className={lang === l ? "active" : ""}
                    onClick={() => setLang(l)}
                    style={{
                      background: "transparent",
                      border: "none",
                      color: "var(--muted)",
                      padding: "6px 10px",
                      fontSize: 12,
                      cursor: "pointer",
                    }}
                  >
                    {l.toUpperCase()}
                  </button>
                ))}
              </div>
            </div>
          </header>

          {error && <div className="error-banner">{error}</div>}

          {/* Lot 04 — point 7: « À valider » inbox (all pending HITL) */}
          <ValidationInbox
            approvals={pendingApprovals}
            busy={busy}
            onApprove={(id) => void submitApproval(id, true)}
            onReject={(id) => void submitApproval(id, false)}
          />

          {/* Lot 04 — workspace: durable missions, resumable after reload */}
          <MissionsPanel
            missions={missions}
            busy={busy}
            onApprove={(id) => void submitApproval(id, true)}
            onReject={(id) => void submitApproval(id, false)}
          />

          {/* Lot 04 — point 2: documents attachés à la prochaine mission */}
          <DocumentsPanel
            selected={selectedDocs}
            refreshKey={docRefresh}
            onToggle={(id) =>
              setSelectedDocs((prev) => {
                const next = new Set(prev);
                if (next.has(id)) next.delete(id);
                else next.add(id);
                return next;
              })
            }
          />

          {/* Lot 04 — point 4: connecteurs OAuth (mock en démo) */}
          <ConnectorsPanel refreshKey={docRefresh} />

          {/* Lot 04 — point 5: missions récurrentes planifiées */}
          <SchedulesPanel refreshKey={docRefresh} />

          {/* Lot 04 — point 6: mémoire d'entreprise */}
          <MemoryPanel refreshKey={docRefresh} />

          {user.role === "admin" && (
            <button className="btn secondary" style={{ marginBottom: 8 }} onClick={setupDemo} disabled={busy}>
              {demoReady ? `✓ ${t("demoReady")}` : t("prepareDemo")}
            </button>
          )}

          <div className="prompt-bar">
            <select
              className="scenario-select"
              value={scenarioId}
              onChange={(e) => setScenarioId(e.target.value)}
              disabled={busy}
              title={scenarioDesc(scenarios.find((s) => s.id === scenarioId) ?? ({} as ScenarioInfo))}
            >
              <option value="__free__">{t("freeMission")}</option>
              {scenarios.map((s) => (
                <option key={s.id} value={s.id}>
                  {scenarioLabel(s)}
                </option>
              ))}
            </select>
            <input
              type="text"
              placeholder={t("promptPlaceholder")}
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && run()}
              disabled={busy}
            />
            <button className="btn" onClick={run} disabled={busy || !prompt.trim()}>
              {status === "running" ? t("running") : t("run")}
              {status === "running" && <span className="stream-dot" />}
            </button>
            {lastRun && !busy && (
              <button className="btn ghost" onClick={replay} title={t("replaySame")}>
                ↻ {t("replay")}
              </button>
            )}
          </div>

          {/* F02 — plan visible & editable before launch */}
          {selectedScenario && selectedScenario.steps.length > 1 && !busy && (
            <details className="block plan-editor">
              <summary className="block-head">
                <span className="chev">▸</span>
                <span className="tag plan">{t("modifyPlan")}</span>
                <span>
                  {displayOrder.length - planExcluded.size}/{displayOrder.length} {t("planSteps")}
                </span>
              </summary>
              <div className="block-body">
                <div style={{ fontSize: 11, color: "var(--muted)", marginBottom: 4 }}>
                  {t("planEditableHint")}
                </div>
                <ol className="pe-list">
                  {displayOrder.map((stepId, idx) => {
                    const s = stepById.get(stepId);
                    if (!s) return null;
                    const excluded = planExcluded.has(stepId);
                    const isGuard = s.agent === "SOMA-GUARD";
                    return (
                      <li key={stepId} className={`pe-row${excluded ? " excluded" : ""}`}>
                        <input
                          type="checkbox"
                          className="pe-check"
                          checked={!excluded}
                          disabled={isGuard}
                          onChange={() => toggleExclude(stepId)}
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
              </div>
            </details>
          )}

          {liveRoi && status !== "idle" && (
            <div style={{ marginBottom: 12 }}>
              <RoiStrip roi={liveRoi} />
            </div>
          )}

          <div className="console" id="missions">
            {items.length === 0 && !busy && <div className="empty">{t("empty")}</div>}
            {items.map((item) => {
              switch (item.kind) {
                case "plan":
                  return (
                    <PlanBlock
                      key={item.id}
                      steps={item.steps}
                      version={item.version}
                      replan={item.replan}
                    />
                  );
                case "tool":
                  return <ToolBlock key={item.id} item={item} />;
                case "hitl":
                  return (
                    <HitlCard
                      key={item.id}
                      item={item}
                      // Only the resume stream disables the card — while
                      // "awaiting" the human must be able to act (A/M/R).
                      busy={status === "running"}
                      onDecide={(approved, comment, edits) =>
                        decide(item.id, approved, comment, edits)
                      }
                    />
                  );
                case "clarify":
                  return <ClarifyBlock key={item.id} item={item} />;
                case "final":
                  return <FinalBlock key={item.id} item={item} />;
                case "deliverable":
                  return <DeliverableBlock key={item.id} item={item} />;
              }
            })}
          </div>
        </div>
      </main>
    </div>
  );
}
