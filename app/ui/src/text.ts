// Offsets from the engine are Unicode code-point indices (Python str). JavaScript strings index
// UTF-16 code units, so every slice goes through Array.from(). Without this, highlights drift after
// any character outside the Basic Multilingual Plane.

export interface Mark {
  start: number;
  end: number;
  id: string;
}

export interface Segment<M extends Mark> {
  text: string;
  start: number; // code-point offset of the first character
  mark?: M;
}

/** Split text into plain and marked segments. Overlaps: the earlier, then longer, mark wins. */
export function segment<M extends Mark>(text: string, marks: M[]): Segment<M>[] {
  const cps = Array.from(text);
  const sorted = marks
    .filter((m) => m.end > m.start && m.start >= 0 && m.start < cps.length)
    .sort((a, b) => a.start - b.start || b.end - a.end);
  const out: Segment<M>[] = [];
  let pos = 0;
  for (const m of sorted) {
    if (m.start < pos) continue;
    const end = Math.min(m.end, cps.length);
    if (m.start > pos) out.push({ text: cps.slice(pos, m.start).join(""), start: pos });
    out.push({ text: cps.slice(m.start, end).join(""), start: m.start, mark: m });
    pos = end;
  }
  if (pos < cps.length) out.push({ text: cps.slice(pos).join(""), start: pos });
  return out;
}

/** Number of code points in the first `utf16Offset` UTF-16 units of `text` (DOM selections). */
export function utf16ToCodePoints(text: string, utf16Offset: number): number {
  return Array.from(text.slice(0, utf16Offset)).length;
}

export function sliceCodePoints(text: string, start: number, end: number): string {
  return Array.from(text).slice(start, end).join("");
}

/** Drop spaces and punctuation at both ends of a selection (code points). */
export function trimSelection(text: string, start: number, end: number): [number, number] {
  const cps = Array.from(text);
  let s = Math.max(0, start);
  let e = Math.min(cps.length, end);
  const edge = /[\s.,;:()[\]{}"'“”‘’]/u;
  while (s < e && edge.test(cps[s] ?? "")) s++;
  while (e > s && edge.test(cps[e - 1] ?? "")) e--;
  return [s, e];
}
