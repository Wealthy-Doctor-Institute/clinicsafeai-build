import { useCallback, useEffect, useState } from "react";

import type { ReactNode } from "react";

import { api, whenLocked } from "./api.ts";
import { Brand } from "./components/Brand.tsx";
import { Help } from "./screens/Help.tsx";
import { Home, type OpenFile } from "./screens/Home.tsx";
import { Restore } from "./screens/Restore.tsx";
import { Review } from "./screens/Review.tsx";
import { Settings, Setup, Unlock } from "./screens/Vault.tsx";
import type { Health, Job, VaultStatus } from "./types.ts";

/** Set up, unlock and start-up messages: one sheet on the desk under the brand. */
function Gate({ children }: { children: ReactNode }) {
  return (
    <div className="gate">
      <Brand />
      {children}
      <p className="footnote">Runs on this computer only. Patient names and their codes stay here, encrypted.</p>
    </div>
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

/** SEC-7 automatic lock. The engine applies the same limit (app/engine/service.py IDLE_LOCK_SECONDS). */
const IDLE_LOCK_MS = 15 * 60 * 1000;
const IDLE_WARNING_MS = 60 * 1000;
const ACTIVITY_PING_MS = 60 * 1000;
const INPUT_EVENTS = ["pointerdown", "pointermove", "keydown", "wheel", "touchstart"] as const;

type Screen =
  | { name: "home" } | { name: "review"; jobId: string } | { name: "restore" } | { name: "help" } | { name: "settings" };

export function App({ connected }: { connected: boolean }) {
  const [screen, setScreen] = useState<Screen>({ name: "home" });
  const [files, setFiles] = useState<OpenFile[]>([]);
  const [health, setHealth] = useState<Health | null>(null);
  const [offline, setOffline] = useState(false);
  const [session, setSession] = useState({ reminderSeen: false, clipboardNoteSeen: false });
  const [vault, setVault] = useState<VaultStatus | null>(null);
  const [confirmLock, setConfirmLock] = useState(false);
  const [idleSecondsLeft, setIdleSecondsLeft] = useState<number | null>(null);

  useEffect(() => {
    if (!connected) return;
    api.health().then(setHealth, () => setOffline(true));
    api.vault.status().then(setVault, () => setOffline(true));
    whenLocked(() => {
      setVault((v) => (v ? { ...v, state: "locked", retention_days: null } : v));
      setScreen({ name: "home" });
      setFiles([]);
      setConfirmLock(false);
      setIdleSecondsLeft(null);
    });
  }, [connected]);

  // Locking closes every open file: the engine discards them (SEC-6), and the list here, which
  // holds the original file names, is cleared too. After unlocking, an empty Files screen opens.
  const lockNow = useCallback(async () => {
    setConfirmLock(false);
    setIdleSecondsLeft(null);
    setScreen({ name: "home" });
    setFiles([]);
    try {
      setVault(await api.vault.lock());
    } catch {
      setVault((v) => (v ? { ...v, state: "locked" } : v));
    }
  }, []);
  // Unsaved review decisions are lost with the open files, so the Lock button asks first.
  const askLock = () => (files.length > 0 ? setConfirmLock(true) : void lockNow());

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
    setFiles((fs) => fs.map((f) => (f.job.job_id === job.job_id ? { ...f, job } : f)));
  }, []);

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
  if (!vault) return <Gate><div className="page narrow"><p className="muted">Starting…</p></div></Gate>;
  if (vault.state === "not_set_up") return <Gate><Setup onDone={setVault} /></Gate>;
  if (vault.state === "locked") return <Gate><Unlock onDone={setVault} /></Gate>;

  const open = files.find((f) => screen.name === "review" && f.job.job_id === screen.jobId);
  const nav = (s: Screen) => () => setScreen(s);

  return (
    <div className="app">
      <nav className="nav">
        <button className="brand" aria-label="ClinicSafeAI home" onClick={nav({ name: "home" })}><Brand /></button>
        <button className={screen.name === "home" || screen.name === "review" ? "on" : ""} onClick={nav({ name: "home" })}>Files</button>
        <button className={screen.name === "restore" ? "on" : ""} onClick={nav({ name: "restore" })}>Restore names</button>
        <button className={screen.name === "help" ? "on" : ""} onClick={nav({ name: "help" })}>How it works</button>
        <button className={screen.name === "settings" ? "on" : ""} onClick={nav({ name: "settings" })}>Settings</button>
        <span className="spacer" />
        {health && (
          <span className="local" title={`Engine ${health.engine_version}. Nothing is sent anywhere until you copy or download a checked file.`}>
            <LocalIcon />On this computer only
          </span>
        )}
        {health && !health.models_verified && (
          <span className="local dev" title="Development mode: the checking models are not the verified ones">Test mode</span>
        )}
        <button className="lock" onClick={askLock}>Lock</button>
      </nav>
      {confirmLock && (
        <div className="banner warn" role="alert">
          <p>
            Lock closes {files.length === 1 ? "the open file" : `all ${files.length} open files`}. Decisions on a
            file you have not approved yet are lost, and you would check it again after unlocking.
          </p>
          <div className="actions">
            <button className="primary" onClick={() => void lockNow()}>Lock now</button>
            <button onClick={() => setConfirmLock(false)}>Keep working</button>
          </div>
        </div>
      )}
      {idleSecondsLeft !== null && !confirmLock && (
        <div className="banner warn" role="alert">
          <p>
            No activity: ClinicSafeAI locks in {idleSecondsLeft} seconds and closes the open files. Move the mouse
            or press a key to keep working.
          </p>
        </div>
      )}
      <main>
        {screen.name === "home" && (
          <Home
            files={files}
            onOpened={(f) => { setFiles((fs) => [f, ...fs]); setScreen({ name: "review", jobId: f.job.job_id }); }}
            onSelect={(jobId) => setScreen({ name: "review", jobId })}
          />
        )}
        {screen.name === "review" && open && (
          <Review
            key={open.job.job_id}
            jobId={open.job.job_id}
            fileName={open.fileName}
            session={session}
            onSession={(s) => setSession((cur) => ({ ...cur, ...s }))}
            onJob={updateJob}
            onClose={(discarded) => {
              if (discarded) setFiles((fs) => fs.filter((f) => f.job.job_id !== open.job.job_id));
              setScreen({ name: "home" });
            }}
          />
        )}
        {screen.name === "restore" && <Restore />}
        {screen.name === "help" && <Help />}
        {screen.name === "settings" && <Settings status={vault} onChange={setVault} />}
      </main>
    </div>
  );
}
