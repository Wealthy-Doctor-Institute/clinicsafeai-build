import { type ReactNode, useEffect } from "react";

import { useT, type Key } from "../i18n.ts";
import { stateKey } from "../labels.ts";
import type { OpenFile } from "../screens/Home.tsx";
import { Brand } from "./Brand.tsx";
import { FileIcon, Icon, type IconName } from "./Icon.tsx";
import { StateMark } from "./Spectrum.tsx";

export type ScreenName = "home" | "dashboard" | "history" | "restore" | "testlab" | "settings" | "help";

/** The screens in the order of Ctrl+1 to Ctrl+7 (Cmd on macOS); the open files stand after the first. */
export const NAV: { name: ScreenName; key: Key; icon: IconName }[] = [
  { name: "home", key: "nav.new", icon: "plus" },
  { name: "dashboard", key: "nav.dashboard", icon: "chart" },
  { name: "history", key: "nav.history", icon: "clock" },
  { name: "restore", key: "nav.restore", icon: "restore" },
  { name: "testlab", key: "nav.testlab", icon: "flask" },
  { name: "settings", key: "nav.settings", icon: "gear" },
  { name: "help", key: "nav.help", icon: "question" },
];

/** How a file stands, as a mark: a ring while it is checked, a yellow dot when it waits for the reviewer. */
export function FileMark({ file }: { file: OpenFile }) {
  const { job, refused } = file;
  if (refused || job.state === "BLOCKED") return <StateMark tone="stop"><Icon name="close" size={10} /></StateMark>;
  if (job.state === "PROCESSING") return <StateMark tone="busy" share={job.progress?.total ? (100 * job.progress.done) / job.progress.total : 8} />;
  if (job.state === "APPROVED" || job.state === "EXPORTED") return <StateMark tone="ok"><Icon name="check" size={14} /></StateMark>;
  return <StateMark tone={job.gate === "PASS" ? "ok" : "warn"} />;
}

interface Props {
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

/** The way through the app, with the open files in the middle: another file is one click away from any
 * screen. Narrow (Ctrl+B), it leaves its width to the document. */
export function Sidebar({ active, files, openId, narrow, onNarrow, onScreen, onFile, onLock, children }: Props) {
  const { t } = useT();
  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey) || e.altKey || e.shiftKey || e.key.toLowerCase() !== "b") return;
      e.preventDefault();
      onNarrow(!narrow);
    };
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  }, [narrow, onNarrow]);
  const link = (n: (typeof NAV)[number]) => {
    const on = active === n.name && openId === null;
    return (
      <button key={n.name} className={on ? "on" : ""} aria-current={on ? "page" : undefined} title={`${t(n.key)} (Ctrl+${NAV.indexOf(n) + 1})`}
        onClick={() => onScreen(n.name)}><Icon name={n.icon} /><span>{t(n.key)}</span></button>
    );
  };
  return (
    <aside className="sidebar">
      <div className="sidebar-head">
        <button className="brand" aria-label="ClinicSafeAI" onClick={() => onScreen("home")}><Brand light /></button>
        <button className="fold" aria-label={t(narrow ? "nav.wide" : "nav.narrow")} title={`${t(narrow ? "nav.wide" : "nav.narrow")} (Ctrl+B)`}
          aria-expanded={!narrow} onClick={() => onNarrow(!narrow)}><Icon name="sidebar" /></button>
      </div>
      <nav>
        {link(NAV[0])}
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
                    <FileIcon source={f.job.source_type} size={18} /><span className="file">{name}</span><FileMark file={f} />
                  </button>
                </li>
              );
            })}
          </ul>
        )}
        {NAV.slice(1, 5).map(link)}
      </nav>
      <nav className="sidebar-foot">
        {children}
        {NAV.slice(5).map(link)}
        <button className="lock" title={t("nav.lock")} onClick={onLock}><Icon name="lock" /><span>{t("nav.lock")}</span></button>
        <p className="local" title={t("nav.local.body")}><Icon name="computer" size={14} /><span>{t("nav.local")}</span></p>
      </nav>
    </aside>
  );
}
