import { useCallback, useEffect, useMemo, useState } from "react";

import type { ReactNode } from "react";

import { api, whenLocked } from "./api.ts";
import { Brand } from "./components/Brand.tsx";
import { I18n, translator, type Key } from "./i18n.ts";
import { Help } from "./screens/Help.tsx";
import { History } from "./screens/History.tsx";
import { Home, type OpenFile } from "./screens/Home.tsx";
import { Restore } from "./screens/Restore.tsx";
import { Review } from "./screens/Review.tsx";
import { TestLab } from "./screens/TestLab.tsx";
import { Settings, Setup, Unlock } from "./screens/Vault.tsx";
import { Workstation } from "./screens/Workstation.tsx";
import type { Health, Job, Preferences, VaultStatus } from "./types.ts";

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
  const [session, setSession] = useState({ reminderSeen: false, clipboardNoteSeen: false });
  const [vault, setVault] = useState<VaultStatus | null>(null);
  const [prefs, setPrefs] = useState<Preferences | null>(null);

  useEffect(() => {
    if (!connected) return;
    api.health().then(setHealth, () => setOffline(true));
    api.vault.status().then(setVault, () => setOffline(true));
    api.preferences.get().then(setPrefs, () => undefined);
    whenLocked(() => {
      setVault((v) => (v ? { ...v, state: "locked", retention_days: null } : v));
      setScreen({ name: "home" });
    });
  }, [connected]);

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

  // Locking closes every screen that shows patient details; after unlocking, New file opens.
  const lock = async () => {
    setScreen({ name: "home" });
    try {
      setVault(await api.vault.lock());
    } catch {
      setVault((v) => (v ? { ...v, state: "locked" } : v));
    }
  };

  const updateJob = useCallback((job: Job) => {
    setFiles((fs) => fs.map((f) => (f.job.job_id === job.job_id ? { ...f, job: { ...job, task_id: job.task_id ?? f.job.task_id } } : f)));
  }, []);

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
  if (!vault) return <Gate><div className="page narrow"><p className="muted">Starting…</p></div></Gate>;
  if (vault.state === "not_set_up") return <Gate><Setup onDone={setVault} /></Gate>;
  if (vault.state === "locked") return <Gate><Unlock onDone={setVault} /></Gate>;

  const { t } = i18n;
  const open = files.find((f) => screen.name === "review" && f.job.job_id === screen.jobId);
  const active: ScreenName = screen.name === "review" ? "home" : screen.name;

  return (
    <I18n.Provider value={i18n}>
      <div className="app">
        <aside className="sidebar">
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
            <button className="lock" onClick={lock}>{t("nav.lock")}</button>
          </div>
        </aside>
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
              defaultFormat={prefs?.default_formats[open.job.source_type]}
              clipboardWarning={prefs?.clipboard_warning ?? true}
              onSession={(s) => setSession((cur) => ({ ...cur, ...s }))}
              onJob={updateJob}
              onClose={(discarded) => {
                if (discarded) setFiles((fs) => fs.filter((f) => f.job.job_id !== open.job.job_id));
                setScreen({ name: "home" });
              }}
            />
          )}
          {screen.name === "history" && <History openTask={openTask} />}
          {screen.name === "restore" && <Restore />}
          {screen.name === "testlab" && <TestLab />}
          {screen.name === "help" && <Help />}
          {screen.name === "settings" && (
            <Settings status={vault} onChange={setVault} title={t("nav.settings")}
              before={prefs ? <Workstation prefs={prefs} health={health} onChange={setPrefs} /> : null} />
          )}
        </main>
      </div>
    </I18n.Provider>
  );
}
