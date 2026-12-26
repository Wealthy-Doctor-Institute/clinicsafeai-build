import type { ReactNode } from "react";

import { Icon, PanesIcon, Segments } from "../../components/Icon.tsx";
import type { SheetShow } from "../../sheet.ts";
import type { Step } from "./model.ts";

interface Props {
  fileName: string;
  badge: { label: string; tone: "ok" | "warn" | "stop" };
  /** The two ways to look at this file (Pages or Text, Grid or Text); null when it has one. */
  layouts: { value: string; choices: { value: string; name: string }[]; onChoose: (value: string) => void } | null;
  /** Which version is shown; a spreadsheet can also show both in one grid. */
  show: SheetShow;
  oneGrid: boolean;
  onShow: (show: SheetShow) => void;
  finding: boolean;
  onFind: () => void;
  /** Undo and Redo, while the file can be changed. */
  steps: { past: Step[]; future: Step[]; onUndo: () => void; onRedo: () => void } | null;
  busy: boolean;
  reportOpen: boolean;
  onReport: () => void;
  onBack: () => void;
  onDiscard: () => void;
  /** The question before decisions are thrown away, under Discard. */
  children?: ReactNode;
}

const SHOWS: { value: SheetShow; name: string }[] = [
  { value: "together", name: "One grid" }, { value: "both", name: "Side by side" }, { value: "orig", name: "Original" }, { value: "red", name: "To share" },
];

/** The file and its state on the left; how it is shown, the steps back, and the two quiet actions on
 * the right. */
export function TopBar(p: Props) {
  const last = p.steps?.past[p.steps.past.length - 1];
  const next = p.steps?.future[p.steps.future.length - 1];
  return (
    <header className="topbar">
      <button className="quiet back" onClick={p.onBack}>← All files</button>
      <strong className="file" title={p.fileName}>{p.fileName}</strong>
      <span className={`badge ${p.badge.tone}`}>{p.badge.label}</span>
      <span className="spacer" />
      {!p.reportOpen && (
        <div className="viewtools" role="toolbar" aria-label="View and tools">
          {p.layouts && <Segments label="Layout" value={p.layouts.value} choices={p.layouts.choices} onChoose={p.layouts.onChoose} />}
          <Segments label="Show" value={p.show} onChoose={p.onShow}
            choices={SHOWS.filter((s) => p.oneGrid || s.value !== "together").map((s) => ({ ...s, icon: <PanesIcon show={s.value} /> }))} />
          <button className="find-open" aria-label="Find" title="Find (Ctrl+F)" aria-pressed={p.finding} onClick={p.onFind}><Icon name="search" /></button>
          {p.steps && (
            <span className="seg history" role="group" aria-label="Undo and redo">
              <button disabled={p.busy || !last} onClick={p.steps.onUndo} aria-label="Undo"
                title={last ? `Undo: ${last.label} (Ctrl+Z)` : "Nothing to undo"}><Icon name="undo" /></button>
              <button disabled={p.busy || !next} onClick={p.steps.onRedo} aria-label="Redo"
                title={next ? `Redo: ${next.label} (Ctrl+Shift+Z)` : "Nothing to redo"}><Icon name="redo" /></button>
            </span>
          )}
        </div>
      )}
      <button className="quiet" aria-pressed={p.reportOpen} disabled={p.busy} onClick={p.onReport}>Report</button>
      <span className="anchor">
        <button className="quiet discard" disabled={p.busy} onClick={p.onDiscard}>Discard</button>
        {p.children}
      </span>
    </header>
  );
}
