import type { ReactNode } from "react";

import { useT } from "../i18n.ts";
import { type Family, FAMILY_LABEL } from "../labels.ts";

const ORDER: Family[] = ["name", "date", "id", "contact", "place", "organization", "other"];

/** What was found in a file as one bar: a stretch of colour for each type, as long as its share. The
 * colours are the ones of the document, the panel and the map. */
export function Spectrum({ counts, label }: { counts: [Family, number][]; label?: string }) {
  const by = new Map(counts);
  const parts = ORDER.filter((f) => by.get(f));
  const text = label ?? parts.map((f) => `${FAMILY_LABEL[f]}: ${by.get(f)?.toLocaleString("en")}`).join(", ");
  return (
    <span className="spectrum" role="img" aria-label={text} title={text}>
      {parts.map((f) => <span key={f} className={`f-${f}`} style={{ flexGrow: by.get(f) }} />)}
    </span>
  );
}

/** How many details a file held, after their bar: the same column in every list of files. */
export function Found({ n, counts }: { n: number; counts: [Family, number][] }) {
  const { language } = useT();
  return <span className="in-file">{n > 0 && <Spectrum counts={counts} />}<span className="figures">{n.toLocaleString(language)}</span></span>;
}

/** A small round mark for how a file stands, beside its name. */
export function StateMark({ tone, share, children }: { tone: "ok" | "warn" | "stop" | "busy"; share?: number; children?: ReactNode }) {
  return (
    <span className={`state-mark ${tone}`} style={share === undefined ? undefined : { ["--share" as string]: `${share}%` }} aria-hidden="true">{children}</span>
  );
}
