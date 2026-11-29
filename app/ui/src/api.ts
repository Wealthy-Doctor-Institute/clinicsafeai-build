// Client for the local engine API (contracts/api/openapi.yaml, /v1). The per-launch token arrives in
// the address fragment (#token=...), which browsers never send to a server. It is kept in memory and
// in sessionStorage (this tab only) so a reload keeps working; it is not patient data.
// Responses marked x-contains-phi (/view, /restore, /restore/file) are held in component state only:
// never in storage, logs or caches.
import { saveThroughWindow, type WindowBridge } from "./desktop.ts";
import type {
  Box, DeletedCounts, Health, HistoryRecord, Job, Preferences, Problem, Report, RestoreResult, RestoredFile,
  TestLabRun, VaultStatus, View,
} from "./types.ts";

const KEY = "clinicsafeai.token";
let token: string | null = null;
let onLocked: (() => void) | null = null;

/** Called when the engine reports that the vault is locked, so the app can ask for the PIN. */
export function whenLocked(handler: () => void) {
  onLocked = handler;
}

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
    readonly retryAfter?: number,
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
    if (problem.code === "vault_locked" && onLocked) onLocked();
    throw new ApiError(problem.message ?? FALLBACK, problem.code ?? "error", res.status, problem.reasons,
      problem.retry_after_seconds);
  }
  return res;
}

const json = async <T>(path: string, init?: RequestInit) => (await (await call(path, init)).json()) as T;
const send = <T>(method: string, path: string, body?: unknown) =>
  json<T>(path, { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body ?? {}) });
const post = <T>(path: string, body?: unknown) => send<T>("POST", path, body);

const download = async (res: Response, fallback: string) => {
  const disposition = res.headers.get("Content-Disposition") ?? "";
  const name = /filename="([^"]+)"/.exec(disposition)?.[1] ?? fallback;
  return { name, blob: await res.blob() };
};

type DesktopWindow = { api?: Partial<WindowBridge> };

/** The desktop window (app/launcher/native.py) offers a "Save as" dialog of the system; a browser
 * tab downloads to its usual folder. The bytes are the approved, re-checked download only. */
const desktopWindow = (): DesktopWindow | null =>
  (window as unknown as { pywebview?: DesktopWindow }).pywebview ?? null;

function nativeBridge(): WindowBridge | null {
  const bridge = desktopWindow()?.api;
  return bridge && typeof bridge.save_file === "function" ? (bridge as WindowBridge) : null;
}

export const inDesktopWindow = () => desktopWindow() !== null;

async function toBase64(blob: Blob): Promise<string> {
  const bytes = new Uint8Array(await blob.arrayBuffer());
  let binary = "";
  for (let i = 0; i < bytes.length; i += 0x8000) binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(binary);
}

/** Save bytes from the engine under the engine's neutral name. Resolves false if the physician
 * closed the save dialog without saving. */
export async function saveFile(name: string, blob: Blob): Promise<boolean> {
  const bridge = nativeBridge();
  if (bridge) {
    const answer = await saveThroughWindow(bridge, name, await toBase64(blob));
    if (answer.error) throw new ApiError("The file could not be saved there. Please choose another folder.", "save_failed", 0);
    return answer.saved;
  }
  // In the desktop window a link download is dropped without a word, so it is never tried there:
  // a window without its save function says so instead of reporting a file that was not saved.
  if (inDesktopWindow()) throw new ApiError("The file could not be saved. Close ClinicSafeAI, open it again and try once more.", "save_failed", 0);
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  URL.revokeObjectURL(url);
  return true;
}

export const api = {
  health: () => json<Health>("/health"),
  upload: (file: File, origin: "file" | "paste" = "file") => {
    const form = new FormData();
    form.append("file", file);
    form.append("origin", origin);
    return json<Job>("/jobs", { method: "POST", body: form });
  },
  job: (id: string) => json<Job>(`/jobs/${encodeURIComponent(id)}`),
  discard: (id: string) => call(`/jobs/${encodeURIComponent(id)}`, { method: "DELETE" }),
  view: (id: string) => json<View>(`/jobs/${encodeURIComponent(id)}/view`),
  decide: (id: string, findingId: string, action: "remove" | "keep" | "undo") =>
    post<Job>(`/jobs/${encodeURIComponent(id)}/findings/${encodeURIComponent(findingId)}`, { action }),
  add: (id: string, unitId: string, start: number, end: number, category: string, everywhere = false) =>
    post<Job>(`/jobs/${encodeURIComponent(id)}/findings`, { unit_id: unitId, start, end, category, everywhere }),
  /** One page as a picture: as uploaded or as it will be shared. Patient data: shown, never kept. */
  page: async (id: string, page: number, version: "original" | "shared") =>
    (await call(`/jobs/${encodeURIComponent(id)}/pages/${page}?version=${version}`)).blob(),
  cover: (id: string, page: number, box: Box) => post<Job>(`/jobs/${encodeURIComponent(id)}/areas`, { page, box }),
  uncover: async (id: string, areaId: string) =>
    (await call(`/jobs/${encodeURIComponent(id)}/areas/${encodeURIComponent(areaId)}`, { method: "DELETE" })).json() as Promise<Job>,
  approve: (id: string) => post<Job>(`/jobs/${encodeURIComponent(id)}/approve`, { attestation: true }),
  /** The engine re-checks the file as written before it returns any bytes (R5.4). */
  export: async (id: string, format: string, header = false) =>
    download(await call(`/jobs/${encodeURIComponent(id)}/export`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ format, header }),
    }), `deidentified.${format}`),
  report: (id: string) => json<Report>(`/jobs/${encodeURIComponent(id)}/report`),
  reportPdf: async (id: string) => download(await call(`/jobs/${encodeURIComponent(id)}/report.pdf`), "report.pdf"),
  restore: (text: string, pin: string) => post<RestoreResult>("/restore", { text, pin }),
  /** The same type of file with the names put back (contract 0.4.0). */
  restoreFile: async (file: File, pin: string): Promise<RestoredFile> => {
    const form = new FormData();
    form.append("file", file);
    form.append("pin", pin);
    const res = await call("/restore/file", { method: "POST", body: form });
    const { name, blob } = await download(res, "restored");
    return { name, blob, restored: Number(res.headers.get("X-Restored-Count") ?? 0),
      unknown: Number(res.headers.get("X-Unknown-Count") ?? 0) };
  },
  history: {
    list: (state?: string, q?: string) => {
      const params = new URLSearchParams();
      if (state) params.set("state", state);
      if (q) params.set("q", q);
      const query = params.toString();
      return json<{ items: HistoryRecord[]; retention_days: number }>(`/history${query ? `?${query}` : ""}`);
    },
    clear: () => send<{ deleted: number }>("DELETE", "/history"),
    audit: async (taskId: string) => download(await call(`/history/${encodeURIComponent(taskId)}/audit`), "audit.json"),
  },
  preferences: {
    get: () => json<Preferences>("/preferences"),
    put: (changes: Partial<Preferences>) => send<Preferences>("PUT", "/preferences", changes),
  },
  testlab: {
    start: (corpus: "original" | "holdout", notes: number) => post<TestLabRun>("/testlab/runs", { corpus, notes }),
    get: (runId: string) => json<TestLabRun>(`/testlab/runs/${encodeURIComponent(runId)}`),
    sample: (corpus: "original" | "holdout" = "holdout") => post<{ text: string }>("/testlab/sample", { corpus }),
  },
  vault: {
    status: () => json<VaultStatus>("/vault"),
    setup: (pin: string, retentionDays: number) =>
      post<{ recovery_passphrase: string; vault: VaultStatus }>("/vault/setup", { pin, retention_days: retentionDays }),
    unlock: (pin: string) => post<VaultStatus>("/vault/unlock", { pin }),
    lock: () => post<VaultStatus>("/vault/lock"),
    changePin: (currentPin: string, newPin: string) =>
      post<VaultStatus>("/vault/pin", { current_pin: currentPin, new_pin: newPin }),
    recover: (passphrase: string, newPin: string) =>
      post<VaultStatus>("/vault/recover", { recovery_passphrase: passphrase, new_pin: newPin }),
    retention: (days: number) => send<VaultStatus>("PUT", "/vault/retention", { retention_days: days }),
    deletePatient: (patientToken: string, pin: string) =>
      post<DeletedCounts>("/vault/patients/delete", { token: patientToken, pin }),
  },
};
