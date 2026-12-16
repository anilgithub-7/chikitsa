/**
 * One place that talks to the backend.
 *
 * The token lives in localStorage, which is a deliberate trade-off for a
 * token-auth demo: it survives a reload, and it is readable by any script on
 * the page. A deployment handling real patient data should move to an
 * HttpOnly cookie with CSRF, which is why the backend keeps SessionAuthentication
 * enabled alongside TokenAuthentication.
 */

/**
 * Override with VITE_API_BASE in frontend/.env when the backend is not on
 * 8000 — see .env.example. The default matches the README's `uvicorn
 * app.main:app --reload`, which binds 8000.
 */
const BASE = import.meta.env.VITE_API_BASE ?? "http://localhost:8000";
const TOKEN_KEY = "chikitsa.token";

export const token = {
  get: () => localStorage.getItem(TOKEN_KEY),
  set: (value: string) => localStorage.setItem(TOKEN_KEY, value),
  clear: () => localStorage.removeItem(TOKEN_KEY),
};

export class ApiError extends Error {
  status: number;
  detail: unknown;
  constructor(status: number, detail: unknown) {
    super(readMessage(detail) || `Request failed (${status})`);
    this.status = status;
    this.detail = detail;
  }
}

function readMessage(detail: unknown): string {
  if (typeof detail === "string") return detail;
  if (detail && typeof detail === "object") {
    const record = detail as Record<string, unknown>;
    for (const key of ["detail", "non_field_errors", "password", "username", "question"]) {
      const value = record[key];
      if (typeof value === "string") return value;
      if (Array.isArray(value) && typeof value[0] === "string") return value[0];
    }
    const first = Object.values(record)[0];
    if (Array.isArray(first) && typeof first[0] === "string") return first[0];
  }
  return "";
}

/**
 * Work out *why* a request could not be made, and say so.
 *
 * `fetch` rejects with the same opaque TypeError whether nothing is listening
 * or the browser refused a CORS preflight, and the console wording does not
 * separate them either: a POST carrying JSON is preflighted, so a refused
 * connection is reported as "blocked by CORS policy" even though no policy
 * was involved. People then restart a backend that was never the problem.
 *
 * A `no-cors` GET distinguishes them. It is a simple request, so it is sent
 * without a preflight and resolves to an opaque response whenever the server
 * is reachable -- regardless of what CORS headers come back. So:
 *
 *   probe resolves  ->  the server is up; this is genuinely CORS
 *   probe rejects   ->  nothing is listening
 */
async function diagnose(): Promise<string> {
  const start = `Can't reach the API at ${BASE}.`;
  try {
    await fetch(`${BASE}/api/health/`, { mode: "no-cors", cache: "no-store" });
  } catch {
    return (
      `${start} Nothing is listening there. Start it with: ` +
      `cd backend && uvicorn app.main:app --reload`
    );
  }
  return (
    `${start} The server is running, but it refused this page's origin ` +
    `(${window.location.origin}). Add that origin to CORS_ORIGINS in the ` +
    `root .env and restart uvicorn -- or set DEBUG=1, which accepts any ` +
    `localhost port.`
  );
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers: Record<string, string> = { ...(init.headers as Record<string, string>) };
  if (init.body) headers["Content-Type"] = "application/json";
  const saved = token.get();
  if (saved) headers.Authorization = `Token ${saved}`;

  let response: Response;
  try {
    response = await fetch(`${BASE}${path}`, { ...init, headers });
  } catch {
    throw new ApiError(0, await diagnose());
  }

  if (response.status === 204) return undefined as T;

  const text = await response.text();
  const body = text ? safeParse(text) : null;

  if (!response.ok) {
    if (response.status === 401) token.clear();
    if (response.status === 429) {
      throw new ApiError(429, "That's a lot of questions at once -- give it a minute.");
    }
    throw new ApiError(response.status, body ?? text);
  }
  return body as T;
}

function safeParse(text: string): unknown {
  try {
    return JSON.parse(text);
  } catch {
    return text;
  }
}

export interface Paged<T> { count: number; next: string | null; results: T[] }

export const api = {
  get: <T>(path: string) => request<T>(path),
  post: <T>(path: string, body?: unknown) =>
    request<T>(path, { method: "POST", body: body ? JSON.stringify(body) : undefined }),
  del: <T>(path: string) => request<T>(path, { method: "DELETE" }),
};

// --- shapes the backend returns -------------------------------------------

export interface User {
  id: number;
  username: string;
  email: string;
  first_name: string;
  last_name: string;
  role: "patient" | "doctor" | "admin";
  profile: Record<string, unknown>;
}

export interface Appointment {
  id: number;
  patient_name: string;
  doctor: number;
  doctor_name: string;
  specialty: string;
  hospital_name: string;
  scheduled_for: string;
  status: "scheduled" | "completed" | "cancelled" | "no_show";
  reason: string;
}

export interface Diagnosis {
  id: number;
  disease_name: string;
  icd10_code: string;
  notes: string;
  recorded_at: string;
  scheduled_for: string;
  doctor_name: string;
}

export interface Prescription {
  id: number;
  medicine_name: string;
  dosage: string;
  duration_days: number;
  for_condition: string;
}

export interface Doctor {
  id: number;
  name: string;
  specialty: string;
  hospital_name: string;
  city: string;
  consultation_fee: string;
}

export interface Summary {
  role: string;
  upcoming_appointments: number;
  total_appointments: number;
  diagnoses: number;
  prescriptions: number;
  patients_in_reach: number;
}

export interface ToolCall {
  name: string;
  arguments: Record<string, unknown>;
  ok: boolean;
  ms: number;
  error?: string;
}

export interface AgentReply {
  conversation_id: number;
  answer: string;
  refused: boolean;
  category: string;
  tool_calls: ToolCall[];
  rounds: number;
  ms: number;
  checks: string[];
  grounding_suppressed: boolean;
}

export interface ToolInfo { name: string; description: string; writes: boolean }
export interface ToolList { role: string; scope: string; tools: ToolInfo[]; tools_total: number }
