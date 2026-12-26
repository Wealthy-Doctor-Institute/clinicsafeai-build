import type { ReactNode } from "react";

import { ADDABLE, categoryLabel } from "../../labels.ts";

/** A small box beside the text or the box on a page that it is about. */
function Popover({ label, at, onClose, children }: {
  label: string; at: { left: number; top: number }; onClose: () => void; children: ReactNode;
}) {
  return (
    <div className="popover" role="dialog" aria-label={label} style={{ left: at.left, top: at.top }}
      onKeyDown={(e) => { if (e.key === "Escape") onClose(); }}>
      {children}
    </div>
  );
}

/** Marks what the check missed: the words selected in the original, or those inside a box on a page. */
export function MarkPopover({ text, at, category, everywhere, busy, error, onCategory, onEverywhere, onMark, onClose }: {
  text?: string; at: { left: number; top: number }; category: string; everywhere: boolean; busy: boolean; error: string | null;
  onCategory: (category: string) => void; onEverywhere: (on: boolean) => void; onMark: () => void; onClose: () => void;
}) {
  return (
    <Popover label="Mark missed information" at={at} onClose={onClose}>
      {text !== undefined && <p className="quote">“{text}”</p>}
      <select aria-label="Type" value={category} autoFocus onChange={(e) => onCategory(e.target.value)}>
        {ADDABLE.map((c) => <option key={c} value={c}>{categoryLabel(c)}</option>)}
      </select>
      <label className="check">
        <input type="checkbox" checked={everywhere} onChange={(e) => onEverywhere(e.target.checked)} />
        Everywhere in this file
      </label>
      {error && <p className="banner stop" role="alert">{error}</p>}
      <div className="pair">
        <button className="primary" disabled={busy} onClick={onMark}>Replace it</button>
        <button disabled={busy} onClick={onClose}>Cancel</button>
      </div>
    </Popover>
  );
}

/** The reviewer's own wording in the version to share. The engine refuses it when it names or numbers
 * a person, and says so here. */
export function WordingPopover({ replaces, at, wording, busy, error, onWording, onSave, onClose }: {
  replaces: string; at: { left: number; top: number }; wording: string; busy: boolean; error: string | null;
  onWording: (text: string) => void; onSave: () => void; onClose: () => void;
}) {
  return (
    <Popover label="Change the wording" at={at} onClose={onClose}>
      {replaces && <p className="quote">“{replaces}”</p>}
      <textarea aria-label="New wording" value={wording} autoFocus rows={3} maxLength={2000} onChange={(e) => onWording(e.target.value)} />
      {error && <p className="banner stop" role="alert">{error}</p>}
      <div className="pair">
        <button className="primary" disabled={busy} onClick={onSave}>Use this wording</button>
        <button disabled={busy} onClick={onClose}>Cancel</button>
      </div>
    </Popover>
  );
}
