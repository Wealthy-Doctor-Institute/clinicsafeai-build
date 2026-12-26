import { memo, useEffect, useRef, useState, type KeyboardEvent } from "react";

import { categoryLabel, family, STATUS_WORDING } from "../labels.ts";
import { segment } from "../text.ts";
import type { Highlight } from "../types.ts";

interface Props {
  text: string;
  highlights: Highlight[];
  selected: string | null;
  onPick: (findingId: string) => void;
}

/** One block of text with its items highlighted (R2.3, R2.4). Colour is never the only signal:
 * each item has a text label for hover and screen readers, and is reachable with the keyboard (R2.9).
 * Drawn again only when its own props change (memo): its text, its items, the picked item. */
export const Marked = memo(function Marked({ text, highlights, selected, onPick }: Props) {
  const marks = highlights.map((h) => ({ ...h, id: h.finding_id }));
  // An item whose status just changed (hidden, shown as written) flashes once, so the reviewer sees
  // which words their decision changed. The first render records the statuses without flashing.
  const seen = useRef<Map<string, string> | null>(null);
  const [flash, setFlash] = useState<Set<string>>(() => new Set());
  useEffect(() => {
    const now = new Map(highlights.map((h) => [h.finding_id, h.status] as [string, string]));
    const before = seen.current;
    seen.current = now;
    if (!before) return;
    const changed = new Set([...now].filter(([id, st]) => before.has(id) && before.get(id) !== st).map(([id]) => id));
    if (!changed.size) return;
    setFlash(changed);
    const timer = window.setTimeout(() => setFlash(new Set()), 900);
    return () => window.clearTimeout(timer);
  }, [highlights]);
  const key = (e: KeyboardEvent, id: string) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      onPick(id);
    }
  };
  return (
    <>
      {segment(text, marks).map((s) =>
        s.mark ? (
          <mark
            key={`${s.start}-${s.mark.id}`}
            data-start={s.start}
            data-finding={s.mark.id}
            role="button"
            tabIndex={0}
            className={`m f-${family(s.mark.category)} s-${s.mark.status}${selected === s.mark.id ? " sel" : ""}${flash.has(s.mark.id) ? " flash" : ""}`}
            title={`${categoryLabel(s.mark.category)} · ${STATUS_WORDING[s.mark.status] ?? ""}`}
            aria-label={`${categoryLabel(s.mark.category)}, ${STATUS_WORDING[s.mark.status] ?? ""}`}
            aria-pressed={selected === s.mark.id}
            onClick={() => onPick(s.mark!.id)}
            onKeyDown={(e) => key(e, s.mark!.id)}
          >
            {s.text}
          </mark>
        ) : (
          <span key={`${s.start}-t`} data-start={s.start}>
            {s.text}
          </span>
        ),
      )}
    </>
  );
});
