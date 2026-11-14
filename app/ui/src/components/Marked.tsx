import type { KeyboardEvent } from "react";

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
 * each item has a text label for hover and screen readers, and is reachable with the keyboard (R2.9). */
export function Marked({ text, highlights, selected, onPick }: Props) {
  const marks = highlights.map((h) => ({ ...h, id: h.finding_id }));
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
            className={`m f-${family(s.mark.category)} s-${s.mark.status}${selected === s.mark.id ? " sel" : ""}`}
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
}
