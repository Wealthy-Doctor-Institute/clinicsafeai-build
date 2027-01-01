// Client for the local engine API (contracts/api/openapi.yaml, /v1). The per-launch token arrives in
// the address fragment (#token=...), which browsers never send to a server. It is kept in memory and
// in sessionStorage (this tab only) so a reload keeps working; it is not patient data.
// Responses marked x-contains-phi (/view, /restore, /restore/file) are held in component state only:
// never in storage, logs or caches.
import { saveThroughWindow, type WindowBridge } from "./desktop.ts";
import { canBeRead } from "./intake.ts";
import type {
  Box, DeletedCounts, Health, HistoryAnswer, Job, Preferences, Problem, Report, RestoreResult, RestoredFile,
  TableRisk, TestLabRun, VaultStatus, View, WordLists,
} from "./types.ts";
import type { ActivityLog, ClinicStatus, Connection, Enrolment, Person, Role, Session, SharedFiles } from "./clinic.ts";
import type { ServerSetup } from "./serverSetup.ts";

const KEY = "clinicsafeai.token";
let token: string | null = null;
let onLocked: (() => void) | null = null;
// On the clinic's server (contract 0.16.0): the value that proves a change comes from this screen. It is no
// secret of a patient and no sign-in by itself: that is a cookie this code cannot read. In memory only.
let check = "none";

/** Called when the engine reports that the vault is locked, so the app can ask for the way in. */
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

async function readable(file: File): Promise<void> {
  if (!(await canBeRead(file))) {
    throw new ApiError("This file could not be read. If it is kept in iCloud or OneDrive, open it once so that it is on this "
      + "computer, then add it again.", "unreadable_file", 0);
  }
}

/** The saved names are closed: by the engine after a while without use, or after five wrong PINs (F-08). */
const LOCKED = new Set(["vault_locked", "password_needed", "signed_out"]);
const FALLBACK = "Something went wrong. Please try again, or restart ClinicSafeAI.";

async function call(path: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  headers.set("X-ClinicSafeAI-Check", check);
  let res: Response;
  try {
    res = await fetch(`/v1${path}`, { ...init, headers, cache: "no-store", credentials: "same-origin" });
  } catch {
    throw new ApiError("ClinicSafeAI has stopped. Please close this window and open ClinicSafeAI again.", "offline", 0);
  }
  if (!res.ok) {
    let problem: Partial<Problem> = {};
    try {
      problem = (await res.json()) as Problem;
    } catch {
      /* not JSON */
    }
    if (LOCKED.has(problem.code ?? "") && !path.startsWith("/vault/unlock") && onLocked) onLocked();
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

/** Why the window did not save a file. Only for the first reason does another folder help: saying so for all of them hid a
 * fault of the app (D-76). */
export const notSaved = (error: string) => error === "write_failed"
  ? "The file could not be saved there. Choose another folder, or make room on that drive."
  : error === "too_large" ? "This file is too large to be saved." : "ClinicSafeAI could not save this file. This is a fault in the app: please tell whoever gave it to you.";

/** Save bytes from the engine under the engine's neutral name. Resolves false if the physician
 * closed the save dialog without saving. */
export async function saveFile(name: string, blob: Blob): Promise<boolean> {
  const bridge = nativeBridge();
  if (bridge) {
    const answer = await saveThroughWindow(bridge, name, await toBase64(blob));
    if (answer.error) throw new ApiError(notSaved(answer.error), "save_failed", 0);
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

/** Keeps the check value of a session the engine or the server just told about. */
const took = (session: Session): Session => {
  check = session.check ?? "none";
  return session;
};
const withNames = async (res: Response) => {
  const { name, blob } = await download(res, "restored");
  return { name, blob, restored: Number(res.headers.get("X-Restored-Count") ?? 0), unknown: Number(res.headers.get("X-Unknown-Count") ?? 0) };
};

export const api = {
  /** Where the app works: on this computer, or on the clinic's server and as whom (contract 0.16.0). */
  session: {
    get: async () => took(await json<Session>("/session")),
    signIn: async (login: string, password: string, code: string) => took(await post<Session>("/session", { login, password, code })),
    signOut: async () => { await call("/session", { method: "DELETE" }); check = "none"; },
    begin: (login: string, startCode: string, password: string) =>
      post<Enrolment>("/session/start", { login, start_code: startCode, password }),
    finish: async (enrolment: string, code: string) => took(await post<Session>("/session/start/finish", { enrolment, code })),
    password: (current: string, next: string) => call("/session/password", {
      method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ current, new: next }) }),
  },
  connection: {
    join: (address: string, checkCode: string) => send<Connection>("PUT", "/connection", { address, check_code: checkCode }),
    leave: () => send<Connection>("DELETE", "/connection"),
    get: () => json<Connection>("/connection"),
    /** The names saved on this computer, into the clinic's (contract 0.18.0). The password is this computer's (its PIN, where no password was chosen yet). `deleted`: codes of
     * patients who were deleted at the clinic, left out. */
    names: (password: string) => post<{ added: number; already: number; left: number; deleted?: number; clashes: string[] }>("/connection/names", { password }),
    server: () => json<ServerSetup>("/connection/server"),
    /** Makes this computer the server, or only asks the one that is here for its set-up code. */
    startServer: (what: "install" | "code") => post<ServerSetup>("/connection/server", { what }),
  },
  shared: {
    /** The search is sent in the body: it can be a patient's name. */
    list: (query: string) => post<SharedFiles>("/shared/search", { query }),
    file: async (id: string) => download(await call(`/shared/${encodeURIComponent(id)}`), "deidentified"),
    /** With the real names in it. Patient data: saved where the person chooses, never kept here. */
    withNames: async (id: string): Promise<RestoredFile> => withNames(await call(`/shared/${encodeURIComponent(id)}/names`, { method: "POST" })),
    /** The file as it was added, byte for byte. Patient data, handled like the one above. */
    original: async (id: string) => download(await call(`/shared/${encodeURIComponent(id)}/original`, { method: "POST" }), "original"),
    remove: (id: string) => call(`/shared/${encodeURIComponent(id)}`, { method: "DELETE" }),
  },
  clinic: {
    setup: (body: { setup_code: string; clinic: string; name: string; login: string; password: string }) =>
      post<Enrolment>("/clinic/setup", body),
    recover: (passphrase: string, login: string) => post<{ start_code: string }>("/clinic/recover", { recovery_passphrase: passphrase, login }),
    status: () => json<ClinicStatus>("/clinic"),
    retention: (days: number) => send<ClinicStatus>("PUT", "/clinic/retention", { retention_days: days }),
    recovery: (password: string) => post<{ recovery_passphrase: string }>("/clinic/recovery", { password }),
    deletePatient: (patientToken: string, password: string) => post<DeletedCounts>("/clinic/patients/delete", { token: patientToken, password }),
    activity: (account?: string) => json<ActivityLog>(`/clinic/activity${account ? `?account=${encodeURIComponent(account)}` : ""}`),
  },
  people: {
    list: () => json<{ items: Person[] }>("/accounts"),
    add: (login: string, name: string, roles: Role[]) => post<{ account: Person; start_code: string }>("/accounts", { login, name, roles }),
    change: (id: string, change: { roles?: Role[]; active?: boolean }) => send<Person>("PUT", `/accounts/${encodeURIComponent(id)}`, change),
    reset: (id: string) => post<{ account: Person; start_code: string }>(`/accounts/${encodeURIComponent(id)}/reset`),
    remove: (id: string) => call(`/accounts/${encodeURIComponent(id)}`, { method: "DELETE" }),
  },
  health: () => json<Health>("/health"),
  /** With `background`, the engine answers at once and checks the file in turn (contract 0.8.0). */
  upload: async (file: File, origin: "file" | "paste" = "file", background = false) => {
    await readable(file);
    const form = new FormData();
    form.append("file", file);
    form.append("origin", origin);
    return json<Job>(background ? "/jobs?wait=false" : "/jobs", { method: "POST", body: form });
  },
  job: (id: string) => json<Job>(`/jobs/${encodeURIComponent(id)}`),
  discard: (id: string) => call(`/jobs/${encodeURIComponent(id)}`, { method: "DELETE" }),
  view: (id: string) => json<View>(`/jobs/${encodeURIComponent(id)}/view`),
  /** Decide an item; with scope "same" every open place of its value, and with remember also later
   * files (contract 0.12.0). */
  decide: (id: string, findingId: string, action: "remove" | "keep" | "undo" | "reopen",
    options: { scope?: "one" | "same"; remember?: boolean } = {}) =>
    post<Job>(`/jobs/${encodeURIComponent(id)}/findings/${encodeURIComponent(findingId)}`, { action, ...options }),
  /** Give an item another type (contract 0.8.0). */
  retype: (id: string, findingId: string, category: string) =>
    post<Job>(`/jobs/${encodeURIComponent(id)}/findings/${encodeURIComponent(findingId)}`, { action: "retype", category }),
  add: (id: string, unitId: string, start: number, end: number, category: string, everywhere = false) =>
    post<Job>(`/jobs/${encodeURIComponent(id)}/findings`, { unit_id: unitId, start, end, category, everywhere }),
  /** Mark the words inside a box drawn on a page (contract 0.8.0). */
  addOnPage: (id: string, page: number, box: Box, category: string, everywhere = false) =>
    post<Job>(`/jobs/${encodeURIComponent(id)}/findings`, { page, box, category, everywhere }),
  /** The reviewer's own wording in place of characters start..end of a unit (contract 0.8.0). */
  edit: (id: string, unitId: string, start: number, end: number, text: string) =>
    post<Job>(`/jobs/${encodeURIComponent(id)}/edits`, { unit_id: unitId, start, end, text }),
  /** One page as a picture: as uploaded, as it will be shared, or the page of the PDF download
   * (contract 0.8.0). Patient data: shown, never kept. */
  page: async (id: string, page: number, version: "original" | "shared" | "download", signal?: AbortSignal) =>
    (await call(`/jobs/${encodeURIComponent(id)}/pages/${page}?version=${version}`, { signal })).blob(),
  cover: (id: string, page: number, box: Box) => post<Job>(`/jobs/${encodeURIComponent(id)}/areas`, { page, box }),
  uncover: async (id: string, areaId: string) =>
    (await call(`/jobs/${encodeURIComponent(id)}/areas/${encodeURIComponent(areaId)}`, { method: "DELETE" })).json() as Promise<Job>,
  approve: (id: string) => post<Job>(`/jobs/${encodeURIComponent(id)}/approve`, { attestation: true }),
  /** Takes the approval back: the file can be changed and approved again (contract 0.14.0). */
  withdrawApproval: (id: string) =>
    call(`/jobs/${encodeURIComponent(id)}/approve`, { method: "DELETE" }).then((r) => r.json() as Promise<Job>),
  /** Re-identification risk of a table, and a column made coarser (contract 0.9.0). */
  risk: (id: string) => json<TableRisk>(`/jobs/${encodeURIComponent(id)}/risk`),
  coarsen: (id: string, sheet: number, column: number, action: string) =>
    post<Job>(`/jobs/${encodeURIComponent(id)}/risk`, { sheet, column, action }),
  wordLists: {
    get: () => json<WordLists>("/wordlists"),
    put: (lists: WordLists) => send<WordLists>("PUT", "/wordlists", lists),
  },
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
    await readable(file);
    const form = new FormData();
    form.append("file", file);
    form.append("pin", pin);
    return withNames(await call("/restore/file", { method: "POST", body: form }));
  },
  history: {
    list: (state?: string, q?: string) => {
      const params = new URLSearchParams();
      if (state) params.set("state", state);
      if (q) params.set("q", q);
      const query = params.toString();
      return json<HistoryAnswer>(`/history${query ? `?${query}` : ""}`);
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
    setup: (password: string, pin: string, retentionDays: number) =>
      post<{ recovery_passphrase: string; vault: VaultStatus }>("/vault/setup", { password, pin, retention_days: retentionDays }),
    signIn: (password: string) => post<VaultStatus>("/vault/sign-in", { password }),
    unlock: (pin: string) => post<VaultStatus>("/vault/unlock", { pin }),
    lock: () => post<VaultStatus>("/vault/lock"),
    changePin: (password: string, newPin: string) => post<VaultStatus>("/vault/pin", { password, new_pin: newPin }),
    changePassword: (password: string, newPassword: string) =>
      post<VaultStatus>("/vault/password", { password, new_password: newPassword }),
    /** The first password, after the PIN of 1.7.1 or earlier was accepted. */
    choosePassword: (newPassword: string) => post<VaultStatus>("/vault/password", { new_password: newPassword }),
    recover: (passphrase: string, newPassword: string, newPin: string) =>
      post<VaultStatus>("/vault/recover", { recovery_passphrase: passphrase, new_password: newPassword, new_pin: newPin }),
    retention: (days: number) => send<VaultStatus>("PUT", "/vault/retention", { retention_days: days }),
    deletePatient: (patientToken: string, pin: string) =>
      post<DeletedCounts>("/vault/patients/delete", { token: patientToken, pin }),
  },
};
