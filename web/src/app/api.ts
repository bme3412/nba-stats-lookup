// Client for the FastAPI backend (src/api/server.py).

// "" when the UI and API share an origin (deploy/: Caddy routes /api to the API).
export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000";

// ---------------------------------------------------------------- access code

const CODE_KEY = "btb-access-code";

/** Thrown when the API wants an access code (HTTP 401). */
export class AccessError extends Error {}

export function getCode(): string {
  try {
    return localStorage.getItem(CODE_KEY) ?? "";
  } catch {
    return "";
  }
}

export function setCode(code: string): void {
  try {
    if (code) localStorage.setItem(CODE_KEY, code);
    else localStorage.removeItem(CODE_KEY);
  } catch {
    /* storage unavailable: the code lasts for this page only */
  }
}

function authHeaders(extra: Record<string, string> = {}): Record<string, string> {
  const code = getCode();
  return code ? { ...extra, "x-access-code": code } : extra;
}

export type AccessStatus = {
  required: boolean;
  name: string;
  used_today: number;
  limit_per_day: number;
  remaining_today: number | null;
};

/** Who the stored code belongs to and questions left today; AccessError if it is wrong. */
export async function getAccess(): Promise<AccessStatus> {
  const r = await fetch(`${API_URL}/api/access`, { headers: authHeaders() });
  if (r.status === 401) throw new AccessError((await r.json().catch(() => ({}))).detail ?? "");
  if (!r.ok) throw new Error(`access: HTTP ${r.status}`);
  return r.json();
}

async function detail(r: Response): Promise<string> {
  const body = await r.text().catch(() => "");
  try {
    return JSON.parse(body).detail ?? body;
  } catch {
    return body;
  }
}

export type MetricDef = { name: string; label: string; definition: string; caveat?: string | null };

import type { FailReason } from "./analytics";
import type { ShotChartData } from "./shotchart";

export type Answer = {
  session_id: string;
  question: string;
  answer: string;
  columns: string[];
  rows: (string | number | boolean | null)[][];
  truncated: boolean;
  sql: string | null;
  metrics: MetricDef[];
  notes: string[];
  shot_chart: ShotChartData | null;
  sources: {
    kind: "box_score" | "play_by_play";
    total: number;
    games: {
      game_id: string;
      date: string;
      season: string;
      season_type: string;
      home_team: string;
      away_team: string;
      home_pts: number;
      away_pts: number;
      url: string;
    }[];
  };
  all_queries: { sql: string; error: string | null; rows: number }[];
  usage: Record<string, number>;
};

export type Entity = { kind: "team" | "player"; id: string; name: string; detail: string };
export type Mention = { kind: "team" | "player"; id: string; name: string };

/** @ tags a team, # tags a player. */
export const SIGIL = { team: "@", player: "#" } as const;

/** Teams (all 30 for an empty q) or players matching q, for tagging. */
export async function searchEntities(
  q: string,
  kind: Entity["kind"],
  signal?: AbortSignal,
): Promise<Entity[]> {
  const r = await fetch(`${API_URL}/api/entities?q=${encodeURIComponent(q)}&kind=${kind}`,
    { signal, headers: authHeaders() });
  if (!r.ok) return [];
  return r.json();
}

export type Meta = {
  current_season: string;
  sizes: { possessions: number; shots: number; games: number; seasons: number };
  coverage: { season: string; season_type: string; games: number; through: string }[];
  metrics: MetricDef[];
  teams: { team: string; full_name: string; city: string; nickname: string }[];
};

export async function getMeta(): Promise<Meta> {
  const r = await fetch(`${API_URL}/api/meta`, { headers: authHeaders() });
  if (r.status === 401) throw new AccessError(await detail(r));
  if (!r.ok) throw new Error(`meta: HTTP ${r.status}`);
  return r.json();
}

export async function resetSession(sessionId: string): Promise<void> {
  await fetch(`${API_URL}/api/session/reset`, {
    method: "POST",
    headers: authHeaders({ "content-type": "application/json" }),
    body: JSON.stringify({ session_id: sessionId }),
  }).catch(() => undefined);
}

type Handlers = {
  onSession: (id: string) => void;
  onStep: (label: string) => void;
  onAnswer: (a: Answer) => void;
  onError: (message: string, reason: FailReason) => void;
};

/** POST /api/ask/stream and dispatch its Server-Sent Events. */
export async function askStream(
  question: string,
  sessionId: string | null,
  h: Handlers,
  signal?: AbortSignal,
  mentions: Mention[] = [],
): Promise<void> {
  let r: Response;
  try {
    r = await fetch(`${API_URL}/api/ask/stream`, {
      method: "POST",
      headers: authHeaders({ "content-type": "application/json" }),
      body: JSON.stringify({ question, session_id: sessionId, mentions }),
      signal,
    });
  } catch {
    h.onError(`Can't reach the API at ${API_URL}. Is it running? (make api)`, "network");
    return;
  }
  if (r.status === 401) {
    h.onError("Your access code wasn't accepted. Reload the page to enter it again.", "access");
    return;
  }
  if (r.status === 429) {
    h.onError(await detail(r), "limit"); // the daily limit message from the API
    return;
  }
  if (!r.ok || !r.body) {
    const d = await detail(r);
    h.onError(`API error ${r.status}${d ? `: ${d.slice(0, 300)}` : ""}`, "server");
    return;
  }

  const reader = r.body.pipeThrough(new TextDecoderStream()).getReader();
  let buf = "";
  let finished = false;
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += value;
    let cut: number;
    while ((cut = buf.indexOf("\n\n")) >= 0) {
      const block = buf.slice(0, cut);
      buf = buf.slice(cut + 2);
      let event = "message";
      const data: string[] = [];
      for (const line of block.split("\n")) {
        if (line.startsWith("event:")) event = line.slice(6).trim();
        else if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
      }
      if (!data.length) continue; // keep-alive comment
      const payload = JSON.parse(data.join("\n"));
      if (event === "session") h.onSession(payload.session_id);
      else if (event === "step") h.onStep(payload.label);
      else if (event === "answer") {
        finished = true;
        h.onAnswer(payload);
      } else if (event === "error") {
        finished = true;
        h.onError(payload.message, "server");
      }
    }
  }
  if (!finished) h.onError("The connection closed before an answer arrived.", "network");
}
