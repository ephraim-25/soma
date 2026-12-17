import type { ApproveRequest, RunRequestBody, ScenarioInfo, SomaEvent } from "./types";

export const API_URL =
  process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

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
    const res = await fetch(`${API_URL}/scenarios`, { cache: "no-store" });
    if (!res.ok) return [];
    const json = (await res.json()) as { scenarios: ScenarioInfo[] };
    return json.scenarios ?? [];
  } catch {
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
