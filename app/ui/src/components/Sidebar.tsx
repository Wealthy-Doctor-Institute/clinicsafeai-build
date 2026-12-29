import { type ReactNode, useEffect } from "react";

import { useClinic } from "../clinic.ts";
import { useT, type Key } from "../i18n.ts";
import { stateKey } from "../labels.ts";
import type { OpenFile } from "../screens/Home.tsx";
import { Brand } from "./Brand.tsx";
import { FileIcon, Icon, ScreenIcon, type ScreenIconName } from "./Icon.tsx";
import { StateMark } from "./Spectrum.tsx";

export type ScreenName = "home" | "dashboard" | "shared" | "history" | "restore" | "people" | "activity" | "testlab" | "settings" | "help";

/** The screens and their names. Which a person has, and in which order, is said by screensFor (clinic.ts);
 * Ctrl+1, Ctrl+2, ... (Cmd on macOS) follow it. */
const SCREENS: Record<ScreenName, { key: Key; icon: ScreenIconName }> = {
  home: { key: "nav.new", icon: "sheet" },
  dashboard: { key: "nav.dashboard", icon: "dots" },
  shared: { key: "nav.shared", icon: "folder" },
  history: { key: "nav.history", icon: "clock" },
  restore: { key: "nav.restore", icon: "restore" },
  people: { key: "nav.people", icon: "people" },
  activity: { key: "nav.activity", icon: "entries" },
  testlab: { key: "nav.testlab", icon: "flask" },
  settings: { key: "nav.settings", icon: "sliders" },
  help: { key: "nav.help", icon: "book" },
};
const AT_THE_FOOT = 2;                                           // Settings and How it works
/** Space before these: what is being worked on, what there is to look up and to put back, who may do what. */
const APART: ScreenName[] = ["dashboard", "people"];

/** How a file stands, as a mark: a ring while it is checked, a yellow dot when it waits for the reviewer. */
export function FileMark({ file }: { file: OpenFile }) {
  const { job, refused } = file;
  if (refused || job.state === "BLOCKED") return <StateMark tone="stop"><Icon name="close" size={10} /></StateMark>;
  if (job.state === "PROCESSING") return <StateMark tone="busy" share={job.progress?.total ? (100 * job.progress.done) / job.progress.total : 8} />;
  if (job.state === "APPROVED" || job.state === "EXPORTED") return <StateMark tone="ok"><Icon name="check" size={14} /></StateMark>;
  return <StateMark tone={job.gate === "PASS" ? "ok" : "warn"} />;
}

interface Props {
  /** The screens this person has, in their order. */
  nav: ScreenName[];
  active: ScreenName;
  files: OpenFile[];
  openId: string | null;
  narrow: boolean;
  onNarrow: (narrow: boolean) => void;
  onScreen: (name: ScreenName) => void;
  onFile: (jobId: string) => void;
  onLock: () => void;
  /** Getting ready, or test mode. */
  children: ReactNode;
}

/** The way through the app, with the open files on a line under New file: another file is one click away from any
 * screen. Narrow (Ctrl+B), it leaves its width to the document. */
export function Sidebar({ nav, active, files, openId, narrow, onNarrow, onScreen, onFile, onLock, children }: Props) {
  const { t } = useT();
  const clinic = useClinic();
  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey) || e.altKey || e.shiftKey || e.key.toLowerCase() !== "b") return;
      e.preventDefault();
      onNarrow(!narrow);
    };
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  }, [narrow, onNarrow]);
  const link = (name: ScreenName) => {
    const on = active === name && openId === null;
    const { key, icon } = SCREENS[name];
    return (
      <button key={name} className={[on && "on", APART.includes(name) && name !== nav[0] && "apart"].filter(Boolean).join(" ")} aria-current={on ? "page" : undefined}
        title={`${t(key)} (Ctrl+${nav.indexOf(name) + 1})`} onClick={() => onScreen(name)}><ScreenIcon name={icon} /><span>{t(key)}</span></button>
    );
  };
  return (
    <aside className="sidebar">
      <div className="sidebar-head">
        <button className="brand" aria-label="ClinicSafeAI" onClick={() => onScreen(nav[0])}><Brand /></button>
        <button className="fold" aria-label={t(narrow ? "nav.wide" : "nav.narrow")} title={`${t(narrow ? "nav.wide" : "nav.narrow")} (Ctrl+B)`}
          aria-expanded={!narrow} onClick={() => onNarrow(!narrow)}><Icon name="sidebar" /></button>
      </div>
      <nav>
        {link(nav[0])}
        {files.length > 0 && (
          <ul className="open-files" aria-label={t("new.open.title")}>
            {files.map((f) => {
              const name = f.pasted ? t("new.pasted") : f.fileName;
              const state = f.refused ?? t(f.job.state === "PROCESSING" ? "state.DRAFT" : stateKey(f.job.state, f.job.gate));
              const here = f.job.job_id === openId;
              return (
                <li key={f.job.job_id}>
                  <button className={here ? "on" : ""} aria-current={here ? "page" : undefined} title={`${name}\n${state}`} aria-label={`${name}, ${state}`}
                    onClick={() => (f.refused ? onScreen("home") : onFile(f.job.job_id))}>
                    <FileIcon source={f.job.source_type} /><span className="file">{name}</span><FileMark file={f} />
                  </button>
                </li>
              );
            })}
          </ul>
        )}
        {nav.slice(1, -AT_THE_FOOT).map(link)}
      </nav>
      <nav className="sidebar-foot">
        {children}
        {nav.slice(-AT_THE_FOOT).map(link)}
        <button className="lock" title={t(clinic ? "nav.signout" : "nav.lock")} onClick={onLock}>
          <ScreenIcon name={clinic ? "door" : "padlock"} /><span>{t(clinic ? "nav.signout" : "nav.lock")}</span></button>
        <p className="local" title={t(clinic ? "nav.clinic.body" : "nav.local.body")}>{clinic ? <>{clinic.user.name}<br />{clinic.name}</> : t("nav.local")}</p>
      </nav>
    </aside>
  );
}
