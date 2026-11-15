import { useCallback, useEffect, useState } from "react";

import { api, whenLocked } from "./api.ts";
import { Help } from "./screens/Help.tsx";
import { Home, type OpenFile } from "./screens/Home.tsx";
import { Restore } from "./screens/Restore.tsx";
import { Review } from "./screens/Review.tsx";
import { Settings, Setup, Unlock } from "./screens/Vault.tsx";
import type { Health, Job, VaultStatus } from "./types.ts";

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
    });
  }, [connected]);

  // Locking closes every screen that shows patient details; after unlocking, Files opens.
  const lock = async () => {
    setScreen({ name: "home" });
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
      <div className="page narrow">
        <h1>ClinicSafeAI</h1>
        <p>Please open ClinicSafeAI from the address shown when it started. That address works only on this computer.</p>
      </div>
    );
  }

  if (offline) {
    return (
      <div className="page narrow">
        <h1>ClinicSafeAI</h1>
        <p>ClinicSafeAI is not running. Please start it again, then reload this page.</p>
      </div>
    );
  }
  if (!vault) return <div className="page narrow"><p className="muted">Starting…</p></div>;
  if (vault.state === "not_set_up") return <Setup onDone={setVault} />;
  if (vault.state === "locked") return <Unlock onDone={setVault} />;

  const open = files.find((f) => screen.name === "review" && f.job.job_id === screen.jobId);
  const nav = (s: Screen) => () => setScreen(s);

  return (
    <div className="app">
      <nav className="nav">
        <button className="brand" onClick={nav({ name: "home" })}>ClinicSafeAI</button>
        <button className={screen.name === "home" || screen.name === "review" ? "on" : ""} onClick={nav({ name: "home" })}>Files</button>
        <button className={screen.name === "restore" ? "on" : ""} onClick={nav({ name: "restore" })}>Restore names</button>
        <button className={screen.name === "help" ? "on" : ""} onClick={nav({ name: "help" })}>How it works</button>
        <button className={screen.name === "settings" ? "on" : ""} onClick={nav({ name: "settings" })}>Settings</button>
        <span className="spacer" />
        <span className="muted small">
          {health ? `Runs on this computer only · engine ${health.engine_version}${health.models_verified ? "" : " · checking models not verified"}` : ""}
        </span>
        <button onClick={lock}>Lock</button>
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
