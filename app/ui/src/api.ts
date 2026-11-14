// Client for the local engine API (contracts/api/openapi.yaml, /v1). The per-launch token arrives in
// the address fragment (#token=...), which browsers never send to a server. It is kept in memory and
// in sessionStorage (this tab only) so a reload keeps working; it is not patient data.
// Responses marked x-contains-phi (/view, /restore) are held in component state only: never in
// storage, logs or caches.
import type { Health, Job, Problem, RestoreResult, UnitView } from "./types.ts";

const KEY = "clinicsafeai.token";
let token: string | null = null;

export function initToken(): boolean {
  const match = /(?:^|[#&])token=([^&]+)/.exec(window.location.hash);
  if (match) {
    token = decodeURIComponent(match[1]);
    try {
      sessionStorage.setItem(KEY, token);
    } catch {
      /* storage blocked: the in-memory copy still works for this page */
    }
    window.history.replaceState(null, "", window.location.pathname);
  } else {
    try {
      token = sessionStorage.getItem(KEY);
    } catch {
      token = null;
    }
  }
  return token !== null;
}

export class ApiError extends Error {
  constructor(
    message: string,
    readonly code: string,
    readonly status: number,
    readonly reasons?: Record<string, number>,
  ) {
    super(message);
  }
}

const FALLBACK = "Something went wrong. Please try again, or restart ClinicSafeAI.";

async function call(path: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  let res: Response;
  try {
    res = await fetch(`/v1${path}`, { ...init, headers, cache: "no-store", credentials: "omit" });
  } catch {
    throw new ApiError("ClinicSafeAI is not running. Please start it again, then reload this page.", "offline", 0);
  }
  if (!res.ok) {
    let problem: Partial<Problem> = {};
    try {
      problem = (await res.json()) as Problem;
    } catch {
      /* not JSON */
    }
    throw new ApiError(problem.message ?? FALLBACK, problem.code ?? "error", res.status, problem.reasons);
  }
  return res;
}

const json = async <T>(path: string, init?: RequestInit) => (await (await call(path, init)).json()) as T;
const post = <T>(path: string, body: unknown) =>
  json<T>(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

export const api = {
  health: () => json<Health>("/health"),
  upload: (file: File) => {
    const form = new FormData();
    form.append("file", file);
    return json<Job>("/jobs", { method: "POST", body: form });
  },
  job: (id: string) => json<Job>(`/jobs/${encodeURIComponent(id)}`),
  discard: (id: string) => call(`/jobs/${encodeURIComponent(id)}`, { method: "DELETE" }),
  view: async (id: string) => (await json<{ units: UnitView[] }>(`/jobs/${encodeURIComponent(id)}/view`)).units,
  decide: (id: string, findingId: string, action: "remove" | "keep") =>
    post<Job>(`/jobs/${encodeURIComponent(id)}/findings/${encodeURIComponent(findingId)}`, { action }),
  add: (id: string, unitId: string, start: number, end: number, category: string) =>
    post<Job>(`/jobs/${encodeURIComponent(id)}/findings`, { unit_id: unitId, start, end, category }),
  approve: (id: string) => post<Job>(`/jobs/${encodeURIComponent(id)}/approve`, { attestation: true }),
  /** The engine re-checks the file as written before it returns any bytes (R5.4). */
  export: async (id: string, format: string) => {
    const res = await call(`/jobs/${encodeURIComponent(id)}/export`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ format, header: false }),
    });
    const disposition = res.headers.get("Content-Disposition") ?? "";
    const name = /filename="([^"]+)"/.exec(disposition)?.[1] ?? `deidentified.${format}`;
    return { name, blob: await res.blob() };
  },
  restore: (text: string, pin: string) => post<RestoreResult>("/restore", { text, pin }),
};
