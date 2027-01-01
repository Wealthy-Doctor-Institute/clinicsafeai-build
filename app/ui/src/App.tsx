import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { api, ApiError, whenLocked } from "./api.ts";
import { Clinic, noAnswer, rolesChanged, screensFor, stillMe, type Person, type Session } from "./clinic.ts";
import { Gate } from "./components/Gate.tsx";
import { type ScreenName, Sidebar } from "./components/Sidebar.tsx";
import { Spinner } from "./components/Spinner.tsx";
import { WordLists } from "./components/WordLists.tsx";
import { useNoStrayDrops } from "./hooks.ts";
import { I18n, translator } from "./i18n.ts";
import { IDLE_LOCK_MINUTES, scrollMemory } from "./interaction.ts";
import { remember, remembered } from "./remember.ts";
import { ClinicSettings } from "./screens/ClinicSettings.tsx";
import { Dashboard } from "./screens/Dashboard.tsx";
import { Help } from "./screens/Help.tsx";
import { History } from "./screens/History.tsx";
import { Home, type OpenFile } from "./screens/Home.tsx";
import { Activity, People } from "./screens/People.tsx";
import { Restore } from "./screens/Restore.tsx";
import { Review } from "./screens/Review.tsx";
import { Shared } from "./screens/Shared.tsx";
import { TestLab } from "./screens/TestLab.tsx";
import { Together } from "./screens/Together.tsx";
import { Entry, Setup } from "./screens/Entry.tsx";
import { Settings } from "./screens/Vault.tsx";
import { Workstation } from "./screens/Workstation.tsx";
import type { Health, Job, Preferences, VaultStatus } from "./types.ts";

const IDLE_LOCK_MS = IDLE_LOCK_MINUTES * 60 * 1000;        // SEC-7
const IDLE_WARNING_MS = 60 * 1000;
const ACTIVITY_PING_MS = 60 * 1000;
const STARTING_MS = 1000;         // how often it asks whether the models are ready
const RETRY_MS = 2000;            // how often the app asks again when the engine gave no answer
const INPUT_EVENTS = ["pointerdown", "pointermove", "keydown", "wheel", "touchstart"] as const;

const OPEN_FILES = "clinicsafeai.open-files";

type Screen = { name: ScreenName; task?: string } | { name: "review"; jobId: string };
const SIGNED_IN: VaultStatus = { state: "unlocked", retention_days: null };

/** The app, on this computer's saved names or, with `clinic`, signed in to the clinic's server (D-62). */
export function App({ connected, installed = connected, first: landing, clinic = null, onSignedOut, onMyself, onUseServer, onConnect, onJoined }: {
  connected: boolean;
  /** In the app's own window, not in a browser on the clinic's network. */
  installed?: boolean;
  /** The screen it opens on, when that is not the first one. */
  first?: ScreenName;
  clinic?: { user: Person; name: string } | null;
  onSignedOut?: (openFiles: number, heard: boolean) => void;
  onMyself?: (now: Session) => void;
  /** Before the PIN: both ways to a server. */
  onUseServer?: () => void;
  /** To the one the clinic has. */
  onConnect?: () => void;
  onJoined?: () => void;
}) {
  const nav = useMemo(() => screensFor(clinic?.user.roles ?? null) as ScreenName[], [clinic]);
  const first = nav[0];
  const [screen, setScreen] = useState<Screen>({ name: (landing && nav.includes(landing) ? landing : first) as "home" });
  const [files, setFiles] = useState<OpenFile[]>([]);
  const [health, setHealth] = useState<Health | null>(null);
  const [offline, setOffline] = useState(false);
  // QA-024: the reminder about the clinic's AI service is acknowledged for each approved file.
  const [session, setSession] = useState<{ reminded: string[]; clipboardNoteSeen: boolean }>({ reminded: [], clipboardNoteSeen: false });
  const [closedByLock, setClosedByLock] = useState(0);
  const [vault, setVault] = useState<VaultStatus | null>(clinic ? SIGNED_IN : null);
  const [prefs, setPrefs] = useState<Preferences | null>(null);
  const [idleSecondsLeft, setIdleSecondsLeft] = useState<number | null>(null);
  const [narrow, setNarrow] = useState(() => remembered<boolean>("narrow", false));
  const chooseNarrow = useCallback((next: boolean) => {
    setNarrow(next);
    remember("narrow", next);
  }, []);
  useNoStrayDrops();

  // Locking, here or by the engine, closes every open file: the engine discards them (SEC-6), and the
  // list here, which holds the original file names, is cleared too. The lock screen says how many.
  const closeFiles = useCallback(() => {
    setIdleSecondsLeft(null);
    setScreen({ name: first as "home" });
    setFiles((open) => {
      if (open.length) setClosedByLock(open.length);
      return [];
    });
    scrollMemory.clear();
    setSession({ reminded: [], clipboardNoteSeen: false });
  }, [first]);

  // Signed out, by the person, by the server after a while without use, or by a manager: the app closes and the
  // sign-in shows, with the number of files that were open.
  const openNow = useRef(0);
  openNow.current = files.length;
  const signedOut = useCallback((heard = true) => {
    try { sessionStorage.removeItem(OPEN_FILES); } catch { /* nothing kept */ }
    scrollMemory.clear();
    onSignedOut?.(openNow.current, heard);
  }, [onSignedOut]);

  /** Whether the way in is still open: the vault's state, or on the clinic's server the sign-in itself. */
  const stillIn = useCallback(async (): Promise<VaultStatus> => {
    if (!clinic) return api.vault.status();
    const now = await api.session.get();
    if (!stillMe(now, clinic.user)) signedOut();
    else if (now.user && rolesChanged(now.user, clinic.user)) onMyself?.(now);
    return SIGNED_IN;
  }, [clinic, signedOut, onMyself]);

  // A manager gave this person something else to do: a screen that is no longer theirs closes.
  useEffect(() => {
    setScreen((s) => (s.name !== "review" && !nav.includes(s.name) ? { name: nav[0] as "home" } : s));
  }, [nav]);

  useEffect(() => {
    if (!connected) return;
    api.health().then(setHealth, () => setOffline(true));
    if (clinic) {
      api.preferences.get().then(setPrefs, () => undefined);
      whenLocked(() => signedOut());
      return;
    }
    api.vault.status().then(setVault, () => setOffline(true));
    api.preferences.get().then(setPrefs, () => undefined);
    whenLocked(() => {
      closeFiles();
      // The status says what opens it now: the PIN, or the password.
      api.vault.status().then(setVault, () => setVault((v) => (v ? { ...v, state: "locked", retention_days: null } : v)));
      try { sessionStorage.removeItem(OPEN_FILES); } catch { /* nothing kept */ }
      restored.current = false;
    });
  }, [connected, closeFiles, clinic, signedOut]);

  // The PIN screen opens while the models are still being loaded: asked again until they are ready, so
  // "Test mode" shows only for a build whose models are not verified (D-58).
  const starting = health?.models_loading === true;
  useEffect(() => {
    if (!starting) return undefined;
    const timer = window.setInterval(() => { api.health().then(setHealth, () => undefined); }, STARTING_MS);
    return () => window.clearInterval(timer);
  }, [starting]);

  // One call that got no answer is not the end: the app asks again, and goes on where it was.
  useEffect(() => {
    if (!offline) return undefined;
    const timer = window.setInterval(() => {
      stillIn().then((status) => { setVault(status); setOffline(false); }, () => undefined);
    }, RETRY_MS);
    return () => window.clearInterval(timer);
  }, [offline, stillIn]);

  // The files open in this session survive a page reload (the engine still has them): only their job
  // ids are kept, in this tab's sessionStorage. No file name or patient detail is stored there.
  const restored = useRef(false);
  useEffect(() => {
    if (!restored.current) return;
    try {
      sessionStorage.setItem(OPEN_FILES, JSON.stringify(files.map((f) => ({ id: f.job.job_id, at: f.addedAt.getTime() }))));
    } catch { /* storage unavailable: a reload then starts with no open files */ }
  }, [files]);
  useEffect(() => {
    if (vault?.state !== "unlocked" || restored.current) return;
    restored.current = true;
    let saved: { id: string; at: number }[] = [];
    try {
      saved = JSON.parse(sessionStorage.getItem(OPEN_FILES) ?? "[]");
    } catch { saved = []; }
    if (!Array.isArray(saved) || saved.length === 0) return;
    void Promise.all(saved.slice(0, 50).map(async (entry) => {
      try {
        const job = await api.job(String(entry.id));
        return { job, fileName: `${job.source_type.toUpperCase()} file`, addedAt: new Date(Number(entry.at) || Date.now()) };
      } catch {
        return null;
      }
    })).then((found) => {
      const back = found.filter((f): f is OpenFile => f !== null);
      if (back.length) setFiles((fs) => [...fs, ...back.filter((b) => !fs.some((f) => f.job.job_id === b.job.job_id))]);
    });
  }, [vault?.state]);

  const i18n = useMemo(() => {
    const language = prefs?.language ?? "en";
    return { t: translator(language), language };
  }, [prefs?.language]);

  useEffect(() => {
    document.documentElement.lang = i18n.language;
    document.documentElement.dataset.density = prefs?.density ?? "standard";
  }, [i18n.language, prefs?.density]);

  const unlocked = vault?.state === "unlocked";
  useEffect(() => {
    if (!unlocked) return;
    const onKey = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey) || e.altKey || e.shiftKey) return;
      const n = Number(e.key);
      if (n >= 1 && n <= nav.length) {
        e.preventDefault();
        setScreen({ name: nav[n - 1] });
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [unlocked, nav]);

  const lockNow = useCallback(async () => {
    if (clinic) {
      signedOut(await api.session.signOut().then(() => true, (e: unknown) => e instanceof ApiError && e.status === 401));
      return;
    }
    closeFiles();
    try {
      setVault(await api.vault.lock());
    } catch {
      setVault((v) => (v ? { ...v, state: "locked" } : v));
    }
  }, [closeFiles, clinic, signedOut]);
  // QA-023 (D-44): Lock is a privacy control and acts at once, with a file open too: nothing of
  // the original stays on screen while a question waits. The lock screen says that the open files
  // were closed; decisions on a file not yet approved are made again after it is added again.

  // Automatic lock (SEC-7): after IDLE_LOCK_MS without keyboard, mouse or touch input, with a
  // warning for the last minute. While the person works, a status call at most once a minute
  // tells the engine the screen is in use: the engine locks on its own when the calls stop.
  useEffect(() => {
    if (vault?.state !== "unlocked") return;
    let lastInput = Date.now();
    let lastPing = lastInput;
    const onInput = () => {
      const now = Date.now();
      // The first move after the computer slept: no timer ran meanwhile, so the limit is checked here,
      // before this input counts as use (D-56).
      if (now - lastInput >= IDLE_LOCK_MS) {
        void lockNow();
        return;
      }
      lastInput = now;
      setIdleSecondsLeft(null);
      if (now - lastPing >= ACTIVITY_PING_MS) {
        lastPing = now;
        stillIn().then((status) => {
          if (status.state !== "unlocked") closeFiles();       // the engine locked first
          setVault(status);
        }, (e: unknown) => { if (e instanceof ApiError && e.code === "offline") setOffline(true); });
      }
    };
    for (const name of INPUT_EVENTS) window.addEventListener(name, onInput, { passive: true });
    const timer = window.setInterval(() => {
      const idle = Date.now() - lastInput;
      if (idle >= IDLE_LOCK_MS) void lockNow();
      else if (idle >= IDLE_LOCK_MS - IDLE_WARNING_MS) setIdleSecondsLeft(Math.ceil((IDLE_LOCK_MS - idle) / 1000));
    }, 1000);
    return () => {
      for (const name of INPUT_EVENTS) window.removeEventListener(name, onInput);
      window.clearInterval(timer);
    };
  }, [vault?.state, lockNow, closeFiles, stillIn]);

  const updateJob = useCallback((job: Job) => {
    setFiles((fs) => fs.map((f) => (f.job.job_id === job.job_id ? { ...f, silent: undefined, job: { ...job, task_id: job.task_id ?? f.job.task_id } } : f)));
  }, []);

  // Files checked in the background (contract 0.8.0): their progress is followed here, so the list
  // of open files shows it on every screen; a file refused on the way keeps its reason in the list.
  // A large file is ready a moment before its line in the history: it is asked about until it has one.
  const asked = useRef(new Map<string, number>());
  const unlisted = (f: OpenFile) => !f.job.task_id && (asked.current.get(f.job.job_id) ?? 0) < 20;
  const checking = files.filter((f) => !f.refused && (f.job.state === "PROCESSING" || unlisted(f))).map((f) => f.job.job_id).join(",");
  useEffect(() => {
    if (!checking) return undefined;
    let live = true;
    const waiting = new Set<string>();             // asked and not answered yet: a slow network is not asked again on top
    const timer = window.setInterval(() => {
      for (const id of checking.split(",")) {
        if (waiting.has(id)) continue;
        waiting.add(id);
        api.job(id).then((job) => {
          if (!live) return;
          if (job.state !== "PROCESSING") asked.current.set(id, (asked.current.get(id) ?? 0) + 1);
          updateJob(job);
        }).catch((e: unknown) => {
          if (!live || !(e instanceof ApiError) || e.code === "vault_locked") return;
          // One call that nobody answered says nothing of the file: the check goes on, and is asked about again.
          const what = noAnswer(e.code) ? { silent: e.message } : { refused: e.message };
          setFiles((fs) => fs.map((f) => (f.job.job_id === id ? { ...f, ...what } : f)));
        }).finally(() => waiting.delete(id));
      }
    }, 700);
    return () => { live = false; window.clearInterval(timer); };
  }, [checking, updateJob]);

  const bringNames = useCallback(() => setScreen({ name: "settings" }), []);
  const openTask = useCallback((taskId: string) => {
    const file = files.find((f) => f.job.task_id === taskId);
    if (file) setScreen({ name: "review", jobId: file.job.job_id });
    return Boolean(file);
  }, [files]);

  if (!connected) {
    return (
      <Gate>
        <h1>Open ClinicSafeAI from its window</h1>
        <p>Click “Open ClinicSafeAI” in the ClinicSafeAI window, or use the address shown when it started.</p>
      </Gate>
    );
  }

  if (offline) {
    return (
      <Gate>
        <h1>ClinicSafeAI has stopped</h1>
        <p role="status">Trying to reach it again… If this message stays, close this window and open ClinicSafeAI
          again. Files that were open need to be added again. Your saved names are kept.</p>
      </Gate>
    );
  }
  if (!vault) return <Gate><p className="loading" role="status"><Spinner />Starting…</p></Gate>;
  const useServer = onUseServer && (
    <div className="gate-links"><button className="link" onClick={onUseServer}>Use the clinic’s server</button></div>
  );
  if (vault.state !== "unlocked") {
    const entered = (s: VaultStatus) => {
      if (s.state === "unlocked") setClosedByLock(0);
      setVault(s);
    };
    return (
      <I18n.Provider value={i18n}>
        <Gate demo>
          {vault.state === "not_set_up" ? <Setup onDone={setVault} />
            : <Entry key={vault.unlock_with ?? "none"} status={vault} closedFiles={closedByLock} onStatus={entered} />}
          {useServer}
        </Gate>
      </I18n.Provider>
    );
  }

  const { t } = i18n;
  const open = files.find((f) => screen.name === "review" && f.job.job_id === screen.jobId);
  const active: ScreenName = screen.name === "review" ? "home" : screen.name;

  return (
    <I18n.Provider value={i18n}><Clinic.Provider value={clinic}>
      <div className={`app${narrow ? " narrow" : ""}`}>
        <Sidebar nav={nav} active={active} files={files} openId={open?.job.job_id ?? null} narrow={narrow} onNarrow={chooseNarrow}
          onScreen={(name) => setScreen({ name })} onFile={(jobId) => setScreen({ name: "review", jobId })} onLock={() => void lockNow()}>
          {starting ? <p className="starting" role="status"><Spinner />{t("nav.starting")}</p>
            : health && !health.models_verified && <p className="testmode">{t("nav.testmode")}</p>}
        </Sidebar>
        <main>
          {idleSecondsLeft !== null && (
            <p className="banner warn idle figures" role="alert">{t(clinic ? "lock.idle.clinic" : "lock.idle", { n: idleSecondsLeft })}</p>
          )}
          <div className="screen" key={screen.name === "review" ? `review:${screen.jobId}` : screen.name}>
          {screen.name === "home" && (
            <Home
              files={files}
              onOpened={(f, show) => { setFiles((fs) => [f, ...fs]); if (show) setScreen({ name: "review", jobId: f.job.job_id }); }}
              onSelect={(jobId) => setScreen({ name: "review", jobId })}
              onDismiss={(jobId) => {
                setFiles((fs) => fs.filter((f) => f.job.job_id !== jobId));
                void api.discard(jobId).catch(() => undefined);
              }}
              onRestore={() => setScreen({ name: "restore" })}
              onHistory={(task) => setScreen({ name: "history", task })}
            />
          )}
          {screen.name === "dashboard" && (
            <Dashboard files={files} health={health} vault={vault} onFile={(jobId) => setScreen({ name: "review", jobId })}
              onHistory={(task) => setScreen({ name: "history", task })} onNewFile={() => setScreen({ name: "home" })} />
          )}
          {screen.name === "review" && open && (
            <Review
              key={open.job.job_id}
              jobId={open.job.job_id}
              fileName={open.pasted ? "Pasted text" : open.fileName}
              session={session}
              preferredFormat={prefs?.default_formats[open.job.source_type]}
              clipboardWarning={prefs?.clipboard_warning ?? true}
              starting={starting}
              onSession={(s) => setSession((cur) => ({ ...cur, ...s }))}
              onJob={updateJob}
              onClose={(discarded) => {
                if (discarded) setFiles((fs) => fs.filter((f) => f.job.job_id !== open.job.job_id));
                setScreen({ name: "home" });
              }}
            />
          )}
          {screen.name === "history" && (
            <History openTask={openTask} task={screen.task} isOpen={(taskId) => files.some((f) => f.job.task_id === taskId)}
              onNewFile={() => setScreen({ name: "home" })} />
          )}
          {!clinic && (screen.name === "shared" || screen.name === "people") && (
            <Together page={screen.name} openFiles={files.length} onConnect={() => onConnect?.()} onJoined={() => onJoined?.()} />
          )}
          {clinic && screen.name === "shared" && (
            <Shared onBringNames={installed && clinic.user.roles.includes("restore") ? bringNames : undefined} />
          )}
          {clinic && screen.name === "people" && <People onMyself={() => void stillIn().catch(() => undefined)} />}
          {screen.name === "activity" && <Activity />}
          {screen.name === "restore" && <Restore />}
          {screen.name === "testlab" && <TestLab />}
          {screen.name === "help" && <Help />}
          {screen.name === "settings" && clinic && (
            <ClinicSettings version={health?.engine_version} installed={installed}
              before={prefs ? <><Workstation prefs={prefs} onChange={setPrefs} />{nav.includes("home") && <WordLists />}</> : null} />
          )}
          {screen.name === "settings" && !clinic && (
            <Settings status={vault} onChange={setVault} version={health?.engine_version}
              before={prefs ? <><Workstation prefs={prefs} onChange={setPrefs} /><WordLists /></> : null} />
          )}
          </div>
        </main>
      </div>
    </Clinic.Provider></I18n.Provider>
  );
}
