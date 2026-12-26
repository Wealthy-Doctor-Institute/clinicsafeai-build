// Find in a file (Ctrl+F, D-63). The browser's own search sees only what is drawn, and of a long sheet
// only the rows in view are, so the app looks through the parts of the file itself.
import type { UnitView } from "./types.ts";

/** One place where the words stand: the part of the file, and the version they were found in. */
export interface Hit {
  unitId: string;
  /** True when only the version to share holds the words, such as a code. */
  shared: boolean;
}

/** The words as a pattern that ignores case; null when there is nothing to look for. */
export function pattern(words: string): RegExp | null {
  const wanted = words.trim();
  if (!wanted) return null;
  return new RegExp(wanted.replace(/[.*+?^${}()|[\]\\]/g, "\\$&").replace(/\s+/g, "\\s+"), "giu");
}

/**
 * The parts of a file that hold the words, in reading order.
 *
 * Args:
 *   units: The visible parts of the file.
 *   words: What to look for; case does not matter.
 *
 * Returns:
 *   One hit for each part, found in the original or, failing that, in the version to share.
 */
export function findIn(units: readonly UnitView[], words: string): Hit[] {
  const wanted = pattern(words);
  if (!wanted) return [];
  const has = (text: string) => { wanted.lastIndex = 0; return wanted.test(text); };
  const hits: Hit[] = [];
  for (const u of units) {
    if (has(u.original)) hits.push({ unitId: u.unit_id, shared: false });
    else if (has(u.redacted)) hits.push({ unitId: u.unit_id, shared: true });
  }
  return hits;
}

type Painter = { set: (name: string, value: unknown) => void; delete: (name: string) => void };

/** Paints the words wherever they are drawn, without changing the page: the browser's highlight layer,
 * where it has one. Where it has none, the place that was found is still outlined and scrolled to. */
export function paintWords(root: Element | null, words: string): void {
  const layer = (CSS as unknown as { highlights?: Painter }).highlights;
  const Paint = (window as unknown as { Highlight?: new (...ranges: Range[]) => unknown }).Highlight;
  if (!layer || !Paint) return;
  const wanted = pattern(words);
  if (!root || !wanted) {
    layer.delete("found");
    return;
  }
  const ranges: Range[] = [];
  for (const text of root.querySelectorAll(".u")) {
    const nodes: { node: Text; from: number }[] = [];
    let all = "";
    const walk = document.createTreeWalker(text, NodeFilter.SHOW_TEXT);
    for (let node = walk.nextNode() as Text | null; node; node = walk.nextNode() as Text | null) {
      nodes.push({ node, from: all.length });
      all += node.data;
    }
    const at = (offset: number, end: boolean) => {
      let i = nodes.length - 1;
      while (i > 0 && (end ? nodes[i].from >= offset : nodes[i].from > offset)) i -= 1;
      return [nodes[i].node, offset - nodes[i].from] as const;
    };
    for (const m of all.matchAll(wanted)) {
      if (!m[0]) continue;
      const range = document.createRange();
      range.setStart(...at(m.index, false));
      range.setEnd(...at(m.index + m[0].length, true));
      ranges.push(range);
      if (ranges.length >= 3000) break;
    }
  }
  layer.set("found", new Paint(...ranges));
}
