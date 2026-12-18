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
 * 127.0.0.1, not localhost, and that is deliberate.
 *
 * On Windows and many Linux setups `localhost` resolves to ::1 before
 * 127.0.0.1, while uvicorn binds 127.0.0.1 only -- its default, and what
 * `--host ::` cannot fix, because Windows sets IPV6_V6ONLY and an IPv6 bind
 * then refuses IPv4. So a browser asking for http://localhost:8000 can be
 * refused by a backend that is running perfectly, and curl from a shell that
 * happens to prefer IPv4 will say everything is fine.
 *
 * An IP literal skips name resolution, so there is no address family to get
 * wrong. Override with VITE_API_BASE in frontend/.env -- see .env.example.
 */
const BASE = import.meta.env.VITE_API_BASE ?? "http://127.0.0.1:8000";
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

  // If the base is a hostname rather than an IP literal, name resolution is
  // in play and "refused" may mean the wrong address family, not a dead
  // server. Say so, because curl can disagree with the browser here.
  const byName = /^https?:\/\/(?!\d|\[)/.test(BASE);
  const ipv6Note = byName
    ? ` Note the host is a name: if it resolves to ::1 first and the backend` +
      ` is bound to 127.0.0.1 (uvicorn's default), the browser is refused` +
      ` while curl succeeds. Try http://127.0.0.1:8000 in VITE_API_BASE.`
    : "";

  try {
    await fetch(`${BASE}/api/health/`, { mode: "no-cors", cache: "no-store" });
  } catch {
    return (
      `${start} Nothing answered there. Start the backend with: ` +
      `cd backend && uvicorn app.main:app --reload${ipv6Note}`
    );
  }

  // The probe reached something, so the address is right. A no-cors GET is
  // not preflighted, though, so this does not *prove* the real failure was
  // CORS -- it is the likeliest remaining cause, and it is the one with a
  // fix the reader can act on.
  return (
    `${start} Something is listening, so the most likely cause is that the ` +
    `server refused this page's origin (${window.location.origin}). Add it ` +
    `to CORS_ORIGINS in the root .env and restart uvicorn, or set DEBUG=1, ` +
    `which accepts any localhost port. If CORS is already correct, check ` +
    `the Network tab for the OPTIONS request.${ipv6Note}`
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
  put: <T>(path: string, body?: unknown) =>
    request<T>(path, { method: "PUT", body: body ? JSON.stringify(body) : undefined }),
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
  status: AppointmentStatus;
  reason: string;
  visit_notes: string;
  /** Whether this visit has been written up. The queue needs it; a patient
   *  only ever sees it as "notes available". */
  has_diagnosis: boolean;
}

export type AppointmentStatus =
  | "scheduled" | "confirmed" | "completed" | "cancelled" | "no_show";

export interface Diagnosis {
  id: number;
  disease_name: string;
  icd10_code: string;
  notes: string;
  recorded_at: string;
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
  /** A write the agent wants to make and has *not* made. Redeem it through
   *  POST /api/agent/confirm/ or let it expire. */
  pending_action: PendingAction | null;
}

/** The sentence in `summary` is composed from a fixed template server-side,
 *  not by the model: the description of a clinical change should not itself
 *  be generated text. */
export interface PendingAction {
  tool: string;
  arguments: Record<string, unknown>;
  summary: string;
  token: string;
}

export interface ConfirmReply {
  conversation_id: number;
  answer: string;
  tool: string;
  result: unknown;
  ok: boolean;
}

export interface ToolInfo { name: string; description: string; writes: boolean }
export interface ToolList { role: string; scope: string; tools: ToolInfo[]; tools_total: number }

// --- the doctor side -------------------------------------------------------

export interface Patient {
  id: number;
  name: string;
  date_of_birth: string | null;
  blood_group: string;
  appointment_count: number;
  last_seen: string | null;
  next_appointment: string | null;
}

export interface PatientDetail extends Patient {
  emergency_contact: string;
  appointments: Appointment[];
  diagnoses: Diagnosis[];
  prescriptions: Prescription[];
}

export interface Disease {
  id: number;
  name: string;
  icd10_code: string;
  typical_symptoms: string;
}

export interface Medicine {
  id: number;
  name: string;
  generic_name: string;
  form: string;
  strength: string;
  treats_names: string[];
}

// --- conversations ---------------------------------------------------------

export interface Conversation {
  id: number;
  title: string;
  created_at: string;
  updated_at: string;
  message_count: number;
}

export interface ConversationMessage {
  id: number;
  role: string;
  content: string;
  refused: boolean;
  category: string;
  grounding_suppressed: boolean;
  tool_calls: ToolCall[];
  latency_ms: number;
  created_at: string;
}

export interface ConversationDetail extends Conversation {
  messages: ConversationMessage[];
}
