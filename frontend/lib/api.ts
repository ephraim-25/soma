import type {
  ApproveRequest,
  DeliverableSummary,
  RunRequestBody,
  ScenarioInfo,
  SomaEvent,
} from "./types";

export const API_URL =
  process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

// Lot 03: session cookie auth — every call sends credentials.
const FETCH_OPTS: RequestInit = { credentials: "include" };

export type UserRole = "admin" | "manager" | "employee";
export type AuthUser = {
  id: string;
  org_id: string;
  org_name: string;
  name: string;
  email: string;
  role: UserRole;
};

/** Lightweight wake-up probe — retries silently while a free-tier backend sleeps. */
export async function checkHealth(timeoutMs = 4000): Promise<boolean> {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);
  try {
    const res = await fetch(`${API_URL}/health`, {
      signal: ctrl.signal,
      cache: "no-store",
    });
    return res.ok;
  } catch {
    return false;
  } finally {
    clearTimeout(timer);
  }
}

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

async function postJson<T>(path: string, body: unknown): Promise<Response> {
  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      ...FETCH_OPTS,
    });
  } catch {
    throw new ApiError(0, `Backend injoignable (${API_URL}). Démarrez-le avec uvicorn.`);
  }
  if (!res.ok || !res.body) {
    let detail = res.statusText;
    try {
      const json = (await res.json()) as { detail?: string };
      if (json.detail) detail = json.detail;
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(res.status, `HTTP ${res.status} — ${detail}`);
  }
  return res;
}

/**
 * Consume an SSE stream from a POST endpoint.
 * POST is required (EventSource only supports GET), so we parse the
 * `event:`/`data:` frames manually off the fetch ReadableStream.
 */
export async function consumeSse(
  res: Response,
  onEvent: (event: SomaEvent) => void,
): Promise<void> {
  const reader = res.body!.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  const handleFrame = (frame: string) => {
    let type = "";
    const dataLines: string[] = [];
    for (const line of frame.split(/\r?\n/)) {
      if (line.startsWith("event:")) type = line.slice(6).trim();
      else if (line.startsWith("data:")) dataLines.push(line.slice(5).trimStart());
    }
    if (!type || dataLines.length === 0) return;
    try {
      const parsed = JSON.parse(dataLines.join("\n")) as SomaEvent;
      if (parsed.type === type) onEvent(parsed);
    } catch {
      /* ignore malformed frames */
    }
  };

  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let idx: number;
      while ((idx = buffer.indexOf("\n\n")) !== -1) {
        const frame = buffer.slice(0, idx);
        buffer = buffer.slice(idx + 2);
        if (frame.trim()) handleFrame(frame);
      }
    }
    if (buffer.trim()) handleFrame(buffer);
  } finally {
    reader.releaseLock();
  }
}

export async function listScenarios(): Promise<ScenarioInfo[]> {
  try {
    const res = await fetch(`${API_URL}/scenarios`, {
      cache: "no-store",
      ...FETCH_OPTS,
    });
    if (!res.ok) {
      console.warn(`[soma] GET /scenarios -> HTTP ${res.status}`);
      return [];
    }
    const json = (await res.json()) as { scenarios: ScenarioInfo[] };
    return json.scenarios ?? [];
  } catch (err) {
    console.warn("[soma] GET /scenarios failed:", err);
    return [];
  }
}

export async function startRun(
  body: RunRequestBody,
  onEvent: (event: SomaEvent) => void,
): Promise<void> {
  const res = await postJson("/run", body);
  await consumeSse(res, onEvent);
}

export async function approveRun(
  body: ApproveRequest,
  onEvent: (event: SomaEvent) => void,
): Promise<void> {
  const res = await postJson("/approve", body);
  await consumeSse(res, onEvent);
}

// ---------------------------------------------------------------------------
// Auth (lot 03)
// ---------------------------------------------------------------------------

async function authJson<T>(path: string, body?: unknown, method = "POST"): Promise<T> {
  const res = await fetch(`${API_URL}${path}`, {
    method,
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
    ...FETCH_OPTS,
  });
  if (res.status === 401) return null as T;
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const json = (await res.json()) as { detail?: string };
      if (json.detail) detail = json.detail;
    } catch {
      /* non-JSON */
    }
    throw new ApiError(res.status, detail);
  }
  return (await res.json()) as T;
}

/** Current session user, or null when unauthenticated/expired. */
export async function getMe(): Promise<AuthUser | null> {
  try {
    return await authJson<AuthUser>("/auth/me", undefined, "GET");
  } catch {
    return null;
  }
}

export function login(email: string, password: string): Promise<AuthUser | null> {
  return authJson<AuthUser>("/auth/login", { email, password });
}

export function register(
  orgName: string,
  name: string,
  email: string,
  password: string,
): Promise<AuthUser | null> {
  return authJson<AuthUser>("/auth/register", {
    org_name: orgName,
    name,
    email,
    password,
  });
}

export async function logout(): Promise<void> {
  try {
    await authJson<{ status: string }>("/auth/logout", {});
  } catch {
    /* best effort */
  }
}

// ---------------------------------------------------------------------------
// Workspace missions (lot 04 — point 1)
// ---------------------------------------------------------------------------

export type MissionApproval = {
  approval_id: string;
  kind: string | null;
  step_id: string | null;
  action_summary: string;
  risk_level: string | null;
  expires_at: string | null;
};

export type MissionSummary = {
  run_id: string;
  prompt: string;
  scenario_id: string;
  status: "running" | "awaiting_approval" | "done" | string;
  steps_done: number;
  steps_total: number;
  approval: MissionApproval | null;
  created_at: string | null;
  updated_at: string | null;
};

export type MissionStep = {
  step_id: string;
  status: string;
  defn: {
    step_id: string;
    agent: string;
    tool: string;
    title: string;
    risk_level: string;
    depends_on: string[];
    params: Record<string, unknown>;
  };
};

export type MissionDetail = {
  run_id: string;
  prompt: string;
  scenario_id: string;
  language: string;
  status: string;
  created_at: string | null;
  steps: MissionStep[];
  pending: Record<string, unknown> | null;
  approval_id: string | null;
  approval_expires_at: string | null;
  decision: string | null;
  decision_comment: string | null;
  rejected: boolean;
  plan_version: number;
};

export async function listMissions(): Promise<MissionSummary[]> {
  try {
    const res = await fetch(`${API_URL}/missions?limit=50`, FETCH_OPTS);
    if (!res.ok) return [];
    const json = (await res.json()) as { missions: MissionSummary[] };
    return json.missions ?? [];
  } catch {
    return [];
  }
}

export async function getMission(runId: string): Promise<MissionDetail | null> {
  try {
    const res = await fetch(`${API_URL}/missions/${runId}`, FETCH_OPTS);
    if (!res.ok) return null;
    return (await res.json()) as MissionDetail;
  } catch {
    return null;
  }
}

// ---------------------------------------------------------------------------
// Documents (lot 04 — point 2)
// ---------------------------------------------------------------------------

export type DocumentSummary = {
  id: string;
  filename: string;
  content_type: string;
  size: number;
  uploaded_by: string;
  created_at: string | null;
  extracted_chars: number;
};

export async function listDocuments(): Promise<DocumentSummary[]> {
  try {
    const res = await fetch(`${API_URL}/documents`, FETCH_OPTS);
    if (!res.ok) return [];
    const json = (await res.json()) as { documents: DocumentSummary[] };
    return json.documents ?? [];
  } catch {
    return [];
  }
}

export async function uploadDocument(file: File): Promise<DocumentSummary> {
  const form = new FormData();
  form.append("file", file);
  const res = await fetch(`${API_URL}/documents`, {
    method: "POST",
    body: form,
    ...FETCH_OPTS,
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const json = (await res.json()) as { detail?: string };
      if (json.detail) detail = json.detail;
    } catch {
      /* non-JSON */
    }
    throw new ApiError(res.status, detail);
  }
  return (await res.json()) as DocumentSummary;
}

export async function deleteDocument(id: string): Promise<void> {
  await fetch(`${API_URL}/documents/${id}`, { method: "DELETE", ...FETCH_OPTS });
}

// ---------------------------------------------------------------------------
// Deliverables (lot 04 — point 3)
// ---------------------------------------------------------------------------

export async function listDeliverables(runId: string): Promise<DeliverableSummary[]> {
  try {
    const res = await fetch(`${API_URL}/missions/${runId}/deliverables`, FETCH_OPTS);
    if (!res.ok) return [];
    const json = (await res.json()) as { deliverables: DeliverableSummary[] };
    return json.deliverables ?? [];
  } catch {
    return [];
  }
}

export async function downloadDeliverable(
  d: Pick<DeliverableSummary, "id" | "filename" | "version">,
): Promise<void> {
  const res = await fetch(`${API_URL}/deliverables/${d.id}`, FETCH_OPTS);
  if (!res.ok) return;
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  const stem = d.filename.replace(/\.[^.]+$/, "");
  a.href = url;
  a.download = `${stem}-v${d.version}`;
  a.click();
  URL.revokeObjectURL(url);
}

// ---------------------------------------------------------------------------
// Connectors (lot 04 — point 4)
// ---------------------------------------------------------------------------

export type ConnectorInfo = {
  id: string;
  provider?: string;
  label: string;
  category?: string;
  scopes: string[];
  status?: string;
  mode?: string;
  created_at?: string | null;
};

export type ConnectorsResponse = {
  catalog: ConnectorInfo[];
  connected: ConnectorInfo[];
  mode: string;
};

export async function listConnectors(): Promise<ConnectorsResponse> {
  try {
    const res = await fetch(`${API_URL}/connectors`, FETCH_OPTS);
    if (!res.ok) return { catalog: [], connected: [], mode: "mock" };
    return (await res.json()) as ConnectorsResponse;
  } catch {
    return { catalog: [], connected: [], mode: "mock" };
  }
}

export async function connectProvider(provider: string): Promise<ConnectorInfo> {
  const res = await fetch(`${API_URL}/connectors/${provider}/connect`, {
    method: "POST",
    ...FETCH_OPTS,
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const json = (await res.json()) as { detail?: string };
      if (json.detail) detail = json.detail;
    } catch {
      /* non-JSON */
    }
    throw new ApiError(res.status, detail);
  }
  return (await res.json()) as ConnectorInfo;
}

export async function disconnectProvider(id: string): Promise<void> {
  await fetch(`${API_URL}/connectors/${id}`, { method: "DELETE", ...FETCH_OPTS });
}

// ---------------------------------------------------------------------------
// Schedules (lot 04 — point 5)
// ---------------------------------------------------------------------------

export type ScheduleInfo = {
  id: string;
  prompt: string;
  scenario_id: string | null;
  language: string;
  frequency: "hourly" | "daily" | "weekly";
  weekday: number | null;
  enabled: boolean;
  next_run_at: string | null;
  last_run_at: string | null;
  last_run_id: string | null;
  created_by: string;
  created_at: string | null;
};

export async function listSchedules(): Promise<ScheduleInfo[]> {
  try {
    const res = await fetch(`${API_URL}/schedules`, FETCH_OPTS);
    if (!res.ok) return [];
    const json = (await res.json()) as { schedules: ScheduleInfo[] };
    return json.schedules ?? [];
  } catch {
    return [];
  }
}

export async function createSchedule(body: {
  prompt: string;
  scenario_id?: string | null;
  language?: string;
  frequency?: string;
  weekday?: number | null;
}): Promise<ScheduleInfo> {
  const res = await fetch(`${API_URL}/schedules`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    ...FETCH_OPTS,
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const json = (await res.json()) as { detail?: string };
      if (json.detail) detail = json.detail;
    } catch {
      /* non-JSON */
    }
    throw new ApiError(res.status, detail);
  }
  return (await res.json()) as ScheduleInfo;
}

export async function patchSchedule(
  id: string,
  fields: Partial<Pick<ScheduleInfo, "enabled" | "prompt" | "frequency">>,
): Promise<ScheduleInfo> {
  const res = await fetch(`${API_URL}/schedules/${id}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(fields),
    ...FETCH_OPTS,
  });
  if (!res.ok) throw new ApiError(res.status, res.statusText);
  return (await res.json()) as ScheduleInfo;
}

export async function deleteSchedule(id: string): Promise<void> {
  await fetch(`${API_URL}/schedules/${id}`, { method: "DELETE", ...FETCH_OPTS });
}

export async function runScheduleNow(id: string): Promise<string> {
  const res = await fetch(`${API_URL}/schedules/${id}/run-now`, {
    method: "POST",
    ...FETCH_OPTS,
  });
  if (!res.ok) throw new ApiError(res.status, res.statusText);
  const json = (await res.json()) as { run_id: string };
  return json.run_id;
}

// ---------------------------------------------------------------------------
// Company memory (lot 04 — point 6)
// ---------------------------------------------------------------------------

export type MemoryEntry = {
  id: string;
  category: "procedure" | "contact" | "preference" | string;
  title: string;
  content: string;
  created_by: string;
  created_at: string | null;
  updated_at: string | null;
};

export async function listMemory(): Promise<MemoryEntry[]> {
  try {
    const res = await fetch(`${API_URL}/memory`, FETCH_OPTS);
    if (!res.ok) return [];
    const json = (await res.json()) as { memory: MemoryEntry[] };
    return json.memory ?? [];
  } catch {
    return [];
  }
}

export async function createMemory(body: {
  category: string;
  title: string;
  content: string;
}): Promise<MemoryEntry> {
  const res = await fetch(`${API_URL}/memory`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    ...FETCH_OPTS,
  });
  if (!res.ok) throw new ApiError(res.status, res.statusText);
  return (await res.json()) as MemoryEntry;
}

export async function updateMemory(
  id: string,
  fields: Partial<Pick<MemoryEntry, "category" | "title" | "content">>,
): Promise<MemoryEntry> {
  const res = await fetch(`${API_URL}/memory/${id}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(fields),
    ...FETCH_OPTS,
  });
  if (!res.ok) throw new ApiError(res.status, res.statusText);
  return (await res.json()) as MemoryEntry;
}

export async function deleteMemory(id: string): Promise<void> {
  await fetch(`${API_URL}/memory/${id}`, { method: "DELETE", ...FETCH_OPTS });
}

// ---------------------------------------------------------------------------
// Validation inbox (lot 04 — point 7)
// ---------------------------------------------------------------------------

export type PendingApproval = {
  approval_id: string;
  run_id: string;
  prompt: string;
  scenario_id: string;
  kind: string | null;
  step_id: string | null;
  action_summary: string;
  risk_level: string | null;
  reversible: boolean | null;
  confidence_score: number | null;
  expires_at: string | null;
  created_at: string | null;
};

export async function listPendingApprovals(): Promise<PendingApproval[]> {
  try {
    const res = await fetch(`${API_URL}/approvals/pending`, FETCH_OPTS);
    if (!res.ok) return [];
    const json = (await res.json()) as { approvals: PendingApproval[] };
    return json.approvals ?? [];
  } catch {
    return [];
  }
}

/** Connecteurs simulés, mémoire et document de démonstration (admin, mode mock). */
export async function prepareDemo(): Promise<void> {
  const res = await fetch(`${API_URL}/demo/prepare`, { method: "POST", ...FETCH_OPTS });
  if (!res.ok) throw new ApiError(res.status, `HTTP ${res.status}`);
}
