import { useCallback, useEffect, useMemo, useState, useRef } from "react";
import { Spinner } from "./components/Spinner.tsx";

import type { ReactNode } from "react";

import { api, ApiError, whenLocked } from "./api.ts";
import { Brand } from "./components/Brand.tsx";
import { I18n, translator, type Key } from "./i18n.ts";
import { scrollMemory } from "./interaction.ts";
import { Help } from "./screens/Help.tsx";
import { History } from "./screens/History.tsx";
import { Home, type OpenFile } from "./screens/Home.tsx";
import { Restore } from "./screens/Restore.tsx";
import { Review } from "./screens/Review.tsx";
import { WordLists } from "./components/WordLists.tsx";
import { TestLab } from "./screens/TestLab.tsx";
import { NavIndicator } from "./components/NavIndicator.tsx";
import { SheetDemo } from "./components/SheetDemo.tsx";
import { Settings, Setup, Unlock } from "./screens/Vault.tsx";
import { Workstation } from "./screens/Workstation.tsx";
import type { Health, Job, Preferences, VaultStatus } from "./types.ts";

/** Set up, unlock and start-up messages: one sheet on the desk under the brand. */
/** The screens before the app opens. With `demo`, the sign-in layout: the invented note on the desk
 * (left) shows what ClinicSafeAI does, the form sits on its own panel (right). */
function Gate({ children, demo = false }: { children: ReactNode; demo?: boolean }) {
  if (!demo) {
    return (
      <div className="gate">
        <Brand />
        {children}
        <p className="footnote">Runs on this computer only. Patient names and their codes stay here, encrypted.</p>
      </div>
    );
  }
  return (
    <div className="gate split">
      <div className="gate-desk"><SheetDemo /></div>
      <div className="gate-panel">
        <Brand />
        {children}
        <p className="footnote">Runs on this computer only. Patient names and their codes stay here, encrypted.</p>
      </div>
    </div>
  );
}

/** SEC-7 automatic lock. The engine applies the same limit (app/engine/service.py IDLE_LOCK_SECONDS). */
const IDLE_LOCK_MS = 15 * 60 * 1000;
const IDLE_WARNING_MS = 60 * 1000;
const ACTIVITY_PING_MS = 60 * 1000;
const INPUT_EVENTS = ["pointerdown", "pointermove", "keydown", "wheel", "touchstart"] as const;

const OPEN_FILES = "clinicsafeai.open-files";

type ScreenName = "home" | "history" | "restore" | "testlab" | "settings" | "help";
type Screen = { name: ScreenName } | { name: "review"; jobId: string };

// Sidebar order; Ctrl+1 to Ctrl+6 (Cmd on macOS) follow it.
const NAV: { name: ScreenName; key: Key; icon: ReactNode; group: "workspace" | "application" }[] = [
  { name: "home", key: "nav.new", icon: <Icon d="M8 3v10M3 8h10" />, group: "workspace" },
  { name: "history", key: "nav.history", icon: <Icon d="M8 4.5V8l2.5 1.5M2.5 8a5.5 5.5 0 1 0 1.6-3.9M2.5 2.5v2.2h2.2" />, group: "workspace" },
  { name: "restore", key: "nav.restore", icon: <Icon d="M3 8h8M8 5l3 3-3 3M13 3v10" />, group: "workspace" },
  { name: "testlab", key: "nav.testlab", icon: <Icon d="M6 2.5h4M6.8 2.5v4L3.2 12a1 1 0 0 0 .9 1.5h7.8a1 1 0 0 0 .9-1.5L9.2 6.5v-4" />, group: "workspace" },
  { name: "settings", key: "nav.settings", icon: <Icon d="M8 5.5a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5ZM8 1.5v2M8 12.5v2M1.5 8h2M12.5 8h2M3.4 3.4l1.4 1.4M11.2 11.2l1.4 1.4M3.4 12.6l1.4-1.4M11.2 4.8l1.4-1.4" />, group: "application" },
  { name: "help", key: "nav.help", icon: <Icon d="M6.2 6a1.9 1.9 0 1 1 2.6 1.8c-.5.2-.8.6-.8 1.1v.6M8 11.8v.1M14.5 8a6.5 6.5 0 1 1-13 0 6.5 6.5 0 0 1 13 0Z" />, group: "application" },
];

function Icon({ d }: { d: string }) {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true">
      <path d={d} fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

function LocalIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 16 16" aria-hidden="true">
      <rect x="1.5" y="2.5" width="13" height="9" rx="1.5" fill="none" stroke="currentColor" strokeWidth="1.5" />
      <path d="M5 14h6M8 11.5V14" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
    </svg>
  );
}

export function App({ connected }: { connected: boolean }) {
  const [screen, setScreen] = useState<Screen>({ name: "home" });
  const [files, setFiles] = useState<OpenFile[]>([]);
  const [health, setHealth] = useState<Health | null>(null);
  const [offline, setOffline] = useState(false);
  // QA-024: the reminder about the clinic's AI service is acknowledged for each approved file.
  const [session, setSession] = useState<{ reminded: string[]; clipboardNoteSeen: boolean }>({ reminded: [], clipboardNoteSeen: false });
  const [closedByLock, setClosedByLock] = useState(0);
  const [vault, setVault] = useState<VaultStatus | null>(null);
  const [prefs, setPrefs] = useState<Preferences | null>(null);
  const [idleSecondsLeft, setIdleSecondsLeft] = useState<number | null>(null);

  useEffect(() => {
    if (!connected) return;
    api.health().then(setHealth, () => setOffline(true));
    api.vault.status().then(setVault, () => setOffline(true));
    api.preferences.get().then(setPrefs, () => undefined);
    whenLocked(() => {
      setVault((v) => (v ? { ...v, state: "locked", retention_days: null } : v));
      setScreen({ name: "home" });
      setFiles([]);
      scrollMemory.clear();
      try { sessionStorage.removeItem(OPEN_FILES); } catch { /* nothing kept */ }
      restored.current = false;
      setIdleSecondsLeft(null);
    });
  }, [connected]);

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
      if (n >= 1 && n <= NAV.length) {
        e.preventDefault();
        setScreen({ name: NAV[n - 1].name });
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [unlocked]);

  // Locking closes every open file: the engine discards them (SEC-6), and the list here, which
  // holds the original file names, is cleared too. After unlocking, an empty New file screen opens.
  const lockNow = useCallback(async () => {
    setIdleSecondsLeft(null);
    setScreen({ name: "home" });
    setFiles((open) => { setClosedByLock(open.length); return []; });
    scrollMemory.clear();
    setSession({ reminded: [], clipboardNoteSeen: false });
    try {
      setVault(await api.vault.lock());
    } catch {
      setVault((v) => (v ? { ...v, state: "locked" } : v));
    }
  }, []);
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
      lastInput = Date.now();
      setIdleSecondsLeft(null);
      if (lastInput - lastPing >= ACTIVITY_PING_MS) {
        lastPing = lastInput;
        api.vault.status().then(setVault, () => setOffline(true));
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
  }, [vault?.state, lockNow]);

  const updateJob = useCallback((job: Job) => {
    setFiles((fs) => fs.map((f) => (f.job.job_id === job.job_id ? { ...f, job: { ...job, task_id: job.task_id ?? f.job.task_id } } : f)));
  }, []);

  // Files checked in the background (contract 0.8.0): their progress is followed here, so the list
  // of open files shows it on every screen; a file refused on the way keeps its reason in the list.
  const checking = files.filter((f) => f.job.state === "PROCESSING" && !f.refused).map((f) => f.job.job_id).join(",");
  useEffect(() => {
    if (!checking) return undefined;
    let live = true;
    const timer = window.setInterval(() => {
      for (const id of checking.split(",")) {
        api.job(id).then((job) => { if (live) updateJob(job); }).catch((e: unknown) => {
          if (!live || !(e instanceof ApiError) || e.code === "vault_locked") return;
          setFiles((fs) => fs.map((f) => (f.job.job_id === id ? { ...f, refused: e.message } : f)));
        });
      }
    }, 700);
    return () => { live = false; window.clearInterval(timer); };
  }, [checking, updateJob]);

  const openTask = useCallback((taskId: string) => {
    const file = files.find((f) => f.job.task_id === taskId);
    if (file) setScreen({ name: "review", jobId: file.job.job_id });
    return Boolean(file);
  }, [files]);

  if (!connected) {
    return (
      <Gate>
        <div className="page narrow">
          <h1>Open ClinicSafeAI from its window</h1>
          <p>Click "Open ClinicSafeAI" in the ClinicSafeAI window, or use the address shown when it started. That
            address works only on this computer.</p>
        </div>
      </Gate>
    );
  }

  if (offline) {
    return (
      <Gate>
        <div className="page narrow">
          <h1>ClinicSafeAI is not running</h1>
          <p>Start ClinicSafeAI again, then reload this page.</p>
        </div>
      </Gate>
    );
  }
  if (!vault) return <Gate><div className="page narrow"><p className="loading" role="status"><Spinner />Starting…</p></div></Gate>;
  if (vault.state === "not_set_up") return <Gate demo><Setup onDone={setVault} /></Gate>;
  if (vault.state === "locked") {
    return (
      <Gate demo>
        <Unlock status={vault} closedFiles={closedByLock} onDone={(s) => { setClosedByLock(0); setVault(s); }} />
      </Gate>
    );
  }

  const { t } = i18n;
  const open = files.find((f) => screen.name === "review" && f.job.job_id === screen.jobId);
  const active: ScreenName = screen.name === "review" ? "home" : screen.name;

  return (
    <I18n.Provider value={i18n}>
      <div className="app">
        <aside className="sidebar">
          <NavIndicator active={active} />
          <button className="brand" aria-label="ClinicSafeAI" onClick={() => setScreen({ name: "home" })}>
            <Brand />
          </button>
          {(["workspace", "application"] as const).map((group) => (
            <nav key={group} aria-label={t(`nav.${group}`)}>
              <p className="group">{t(`nav.${group}`)}</p>
              {NAV.filter((n) => n.group === group).map((n) => (
                <button key={n.name} className={active === n.name ? "on" : ""} aria-current={active === n.name ? "page" : undefined}
                  title={`Ctrl+${NAV.indexOf(n) + 1}`} onClick={() => setScreen({ name: n.name })}>
                  {n.icon}<span>{t(n.key)}</span>
                </button>
              ))}
            </nav>
          ))}
          <span className="spacer" />
          <div className="localcard" title={health ? `Engine ${health.engine_version}` : undefined}>
            <strong><LocalIcon />{t("nav.local.title")}</strong>
            <p>{t("nav.local.body")}</p>
            <span className="pill">{t("nav.local.offline")}</span>
            {health && !health.models_verified && <span className="pill dev">{t("nav.testmode")}</span>}
          </div>
          <div className="usercard">
            <span className="avatar" aria-hidden="true">LR</span>
            <span className="who"><strong>{t("nav.user")}</strong><span className="muted small">{t("nav.shortcuts")}</span></span>
            <button className="lock" onClick={() => void lockNow()}>{t("nav.lock")}</button>
          </div>
        </aside>
        <main>
          {idleSecondsLeft !== null && (
            <div className="banner warn" role="alert">
              <p className="figures">{t("lock.idle", { n: idleSecondsLeft })}</p>
            </div>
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
            />
          )}
          {screen.name === "review" && open && (
            <Review
              key={open.job.job_id}
              jobId={open.job.job_id}
              fileName={open.pasted ? "Pasted text" : open.fileName}
              session={session}
              preferredFormat={prefs?.default_formats[open.job.source_type]}
              clipboardWarning={prefs?.clipboard_warning ?? true}
              onSession={(s) => setSession((cur) => ({ ...cur, ...s }))}
              onJob={updateJob}
              onClose={(discarded) => {
                if (discarded) setFiles((fs) => fs.filter((f) => f.job.job_id !== open.job.job_id));
                setScreen({ name: "home" });
              }}
            />
          )}
          {screen.name === "history" && (
            <History openTask={openTask} isOpen={(taskId) => files.some((f) => f.job.task_id === taskId)}
              onNewFile={() => setScreen({ name: "home" })} />
          )}
          {screen.name === "restore" && <Restore />}
          {screen.name === "testlab" && <TestLab />}
          {screen.name === "help" && <Help />}
          {screen.name === "settings" && (
            <Settings status={vault} onChange={setVault} title={t("nav.settings")}
              before={prefs ? <><Workstation prefs={prefs} health={health} onChange={setPrefs} /><WordLists /></> : null} />
          )}
          </div>
        </main>
      </div>
    </I18n.Provider>
  );
}
