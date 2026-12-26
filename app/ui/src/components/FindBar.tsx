import { useEffect, useRef, type RefObject } from "react";

import { paintWords } from "../find.ts";
import { Icon } from "./Icon.tsx";

/** Find in the file (Ctrl+F): a field over the corner of the document. Enter goes to the next place,
 * Shift+Enter to the one before, Escape closes it. */
export function FindBar({ words, at, count, scroller, onWords, onStep, onClose }: {
  words: string; at: number; count: number; scroller: RefObject<HTMLElement | null>;
  onWords: (words: string) => void; onStep: (by: 1 | -1) => void; onClose: () => void;
}) {
  const field = useRef<HTMLInputElement>(null);
  useEffect(() => { field.current?.select(); }, []);
  // The words are painted wherever they are drawn; scrolling a sheet draws other rows, so they are painted again.
  useEffect(() => {
    const el = scroller.current;
    if (!el) return undefined;
    let queued = 0;
    const paint = () => { cancelAnimationFrame(queued); queued = requestAnimationFrame(() => paintWords(el, words)); };
    paint();
    const changes = new MutationObserver(paint);
    changes.observe(el, { childList: true, subtree: true });
    return () => { changes.disconnect(); cancelAnimationFrame(queued); paintWords(null, ""); };
  }, [words, scroller]);
  return (
    <search className="find">
      <input ref={field} type="search" aria-label="Find in this file" placeholder="Find" value={words} autoFocus spellCheck={false}
        onChange={(e) => onWords(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter") { e.preventDefault(); onStep(e.shiftKey ? -1 : 1); }
          if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); onClose(); }
        }} />
      <span className="figures muted" role="status">{words.trim() ? (count ? `${(at + 1).toLocaleString("en")} of ${count.toLocaleString("en")}` : "None") : ""}</span>
      <button className="quiet" aria-label="Previous place" disabled={!count} onClick={() => onStep(-1)}><Icon name="up" /></button>
      <button className="quiet" aria-label="Next place" disabled={!count} onClick={() => onStep(1)}><Icon name="down" /></button>
      <button className="quiet" aria-label="Close find" onClick={onClose}><Icon name="close" /></button>
    </search>
  );
}
