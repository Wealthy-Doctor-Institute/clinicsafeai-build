// What the parts of the review screen share: the shapes they pass on, and the rules about items and
// download formats. No React here.
import { type Family, family } from "../../labels.ts";
import { sliceCodePoints } from "../../text.ts";
import type { Box, Highlight, Job, UnitView } from "../../types.ts";

/** An item of the file with its text on both sides. */
export interface Item extends Highlight {
  unit_id: string;
  hidden: boolean;
  original: string;
  replacement: string;
}

/** Text selected in the original (to mark it) or in the version to share (to change its wording). */
export interface Pending {
  kind: "mark" | "edit";
  unitId: string;
  start: number;          // code points of the original text
  end: number;
  text: string;           // the original text selected (mark), or the shared text selected (edit)
  replaces?: string;      // edit: the original text the new wording takes the place of
  at: { left: number; top: number };
}

/** A box drawn on a page to mark text the check missed (contract 0.8.0). */
export interface PendingBox {
  page: number;
  box: Box;
  at: { left: number; top: number };
}

/** One step the reviewer took, with how to take it back and do it again (D-46). */
export interface Step {
  label: string;
  undo: () => Promise<unknown>;
  redo: () => Promise<unknown>;
}

/** What the screen has just done, or could not do: shown in one place, above the next action. */
export interface Said {
  tone: "ok" | "stop";
  text: string;
}

/** Names of the download formats; the engine says which ones a file has, its own type first (D-33). */
export const FORMAT_NAMES: Record<string, string> = {
  md: "Markdown (.md)",
  txt: "Plain text (.txt)",
  csv: "Spreadsheet (.csv)",
  xlsx: "Excel workbook (.xlsx)",
  docx: "Word document (.docx)",
  json: "Same structure as your file (.json)",
  pdf: "PDF, the same pages and layout (.pdf)",
  png: "Picture (.png)",
  jpg: "Picture (.jpg)",
  tiff: "Picture (.tiff)",
};
export const PAGE_FORMATS = ["pdf", "png", "jpg", "tiff"];
export const PICTURE_FORMATS = ["png", "jpg", "tiff"];   // pictures only; a PDF download is real text (D-45)
export const TEXT_ONLY = ["md", "txt"];                  // formats that take the optional first line

export const formatsOf = (j: Job | null): string[] => (j?.export_formats?.length ? j.export_formats : ["md"]);

/** What a column can be made to show instead (contract 0.9.0). */
export const COARSER: Record<string, (name: string) => string> = {
  age_band: (name) => `Group “${name}” in ten-year bands`,
  decade: (name) => `Show “${name}” as decades`,
  drop: (name) => `Leave “${name}” out`,
};

/** Items whose type the reviewer can change. */
export const RETYPABLE = ["auto", "review", "removed_by_user", "kept_by_user", "added_by_user"];

/** True for an item its type leaves visible, such as an age under 90 or a state. */
export const staysVisible = (item: Item): boolean =>
  item.original === item.replacement && item.status !== "kept_by_user" && item.category !== "WORDING";

/** Every item of a file in reading order, with its text on both sides. */
export function itemsOf(units: UnitView[]): Item[] {
  return units.flatMap((u) => u.highlights_original.map((h) => {
    const r = u.highlights_redacted.find((x) => x.finding_id === h.finding_id);
    return {
      ...h, unit_id: u.unit_id, hidden: u.hidden, original: sliceCodePoints(u.original, h.start, h.end),
      replacement: r ? sliceCodePoints(u.redacted, r.start, r.end) : "",
    };
  }));
}

/** Code points of the shared text start..end as code points of the original text: plain text
 * between items is the same on both sides; an item cut by the selection is taken whole. */
export function sharedToOriginal(u: UnitView, start: number, end: number): [number, number] {
  const pairs = u.highlights_redacted
    .map((r) => ({ r, o: u.highlights_original.find((h) => h.finding_id === r.finding_id) }))
    .filter((p): p is { r: Highlight; o: Highlight } => p.o !== undefined)
    .sort((a, b) => a.r.start - b.r.start);
  const map = (pos: number, isEnd: boolean): number => {
    let shift = 0;
    for (const { r, o } of pairs) {
      if (pos < r.start || (isEnd && pos === r.start)) break;
      if (pos < r.end || (isEnd && pos === r.end)) return isEnd ? o.end : o.start;
      shift = o.end - r.end;
    }
    return pos + shift;
  };
  return [map(start, false), map(end, true)];
}

/** One replaced value of a file: what it was, what stands there now, and every place it stands. */
export interface ReplacedValue {
  key: string;
  original: string;
  replacement: string;
  places: string[];
}

/**
 * The replaced values of a file, each once, by family of type.
 *
 * Args:
 *   items: Every item of the file, in reading order.
 *
 * Returns:
 *   For each family with a replacement, its values in the order they first appear. Counts the same
 *   items as `replacementCounts`: hidden content, open items and values shown as written are left out.
 */
export function replacedValues(items: readonly Item[]): Map<Family, ReplacedValue[]> {
  const found = new Map<Family, Map<string, ReplacedValue>>();
  for (const i of items) {
    if (i.hidden || i.status === "review" || i.status === "kept_by_user" || i.category === "WORDING" || !i.replacement || i.original === i.replacement) continue;
    const kind = family(i.category);
    const key = `${i.replacement}\n${i.original}`;
    const values = found.get(kind) ?? new Map<string, ReplacedValue>();
    found.set(kind, values);
    const known = values.get(key);
    if (known) known.places.push(i.finding_id);
    else values.set(key, { key, original: i.original, replacement: i.replacement, places: [i.finding_id] });
  }
  return new Map([...found].map(([kind, values]) => [kind, [...values.values()]]));
}
