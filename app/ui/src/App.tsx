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

type Screen =
  | { name: "home" } | { name: "review"; jobId: string } | { name: "restore" } | { name: "help" } | { name: "settings" };

export function App({ connected }: { connected: boolean }) {
  const [screen, setScreen] = useState<Screen>({ name: "home" });
  const [files, setFiles] = useState<OpenFile[]>([]);
  const [health, setHealth] = useState<Health | null>(null);
  const [offline, setOffline] = useState(false);
  const [session, setSession] = useState({ reminderSeen: false, clipboardNoteSeen: false });
  const [vault, setVault] = useState<VaultStatus | null>(null);

  useEffect(() => {
    if (!connected) return;
    api.health().then(setHealth, () => setOffline(true));
    api.vault.status().then(setVault, () => setOffline(true));
    whenLocked(() => {
      setVault((v) => (v ? { ...v, state: "locked", retention_days: null } : v));
      setScreen({ name: "home" });
      setFiles([]);
    });
  }, [connected]);

  // Locking closes every open file: the engine discards them (SEC-6), and the list here, which
  // holds the original file names, is cleared too. After unlocking, an empty Files screen opens.
  const lock = async () => {
    setScreen({ name: "home" });
    setFiles([]);
    try {
      setVault(await api.vault.lock());
    } catch {
      setVault((v) => (v ? { ...v, state: "locked" } : v));
    }
  };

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
        <button className="lock" onClick={lock}>Lock</button>
      </nav>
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
