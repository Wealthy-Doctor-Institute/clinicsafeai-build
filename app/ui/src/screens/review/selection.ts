// The words under the pointer and the text selected in the document, read from the page (D-32, D-46).
import { sliceCodePoints, trimSelection, utf16ToCodePoints } from "../../text.ts";

const TEXT = 3;                             // Node.TEXT_NODE
const WORD = /[\p{L}\p{N}@._'’-]/u;       // characters a hovered or clicked word is made of

/** The text position under the pointer, in browsers with either caret API. */
function caretAt(x: number, y: number): { node: Node; offset: number } | null {
  const d = document as Document & {
    caretPositionFromPoint?: (x: number, y: number) => { offsetNode: Node; offset: number } | null;
    caretRangeFromPoint?: (x: number, y: number) => Range | null;
  };
  if (d.caretPositionFromPoint) {
    const p = d.caretPositionFromPoint(x, y);
    return p ? { node: p.offsetNode, offset: p.offset } : null;
  }
  const r = d.caretRangeFromPoint?.(x, y);
  return r ? { node: r.startContainer, offset: r.startOffset } : null;
}

/** The word of the original text under the pointer, as a DOM range, or null over an item or a gap. */
export function wordAt(x: number, y: number): Range | null {
  const at = caretAt(x, y);
  if (!at || at.node.nodeType !== Node.TEXT_NODE) return null;
  const parent = at.node.parentElement;
  if (!parent || parent.tagName === "MARK" || !parent.closest(".cell.orig [data-unit]")) return null;
  const text = at.node.textContent ?? "";
  let start = at.offset;
  let end = at.offset;
  while (start > 0 && WORD.test(text[start - 1])) start--;
  while (end < text.length && WORD.test(text[end])) end++;
  while (end > start && /[.'’_-]/.test(text[end - 1])) end--;   // "Vance." -> "Vance"
  if (end <= start) return null;
  const range = document.createRange();
  range.setStart(at.node, start);
  range.setEnd(at.node, end);
  const rect = range.getBoundingClientRect();
  return rect.left <= x + 2 && x - 2 <= rect.right && rect.top <= y + 2 && y - 2 <= rect.bottom ? range : null;
}

/** A range can end on an element, its offset counting children ("before the third child"), as after a double click or a
 * selection past the end of a line. The same place in a text: the end of the text before it, or the start of the one after. */
export function inText(node: Node, offset: number): [Node, number] {
  if (node.nodeType === TEXT) return [node, offset];
  const edge = (from: Node | undefined, last: boolean): Node | null => {
    let n: Node | null = from ?? null;
    while (n && n.nodeType !== TEXT) n = last ? n.lastChild : n.firstChild;
    return n;
  };
  const before = offset > 0 ? edge(node.childNodes[offset - 1], true) : null;
  if (before) return [before, before.textContent?.length ?? 0];
  const after = edge(node.childNodes[offset], false);
  return after ? [after, 0] : [node, offset];
}

/** The selection, if it lies within one unit of one side: (unit, code-point range, where to open). */
export function selectionIn(attr: "data-unit" | "data-shared") {
  const sel = window.getSelection();
  if (!sel || sel.isCollapsed || sel.rangeCount === 0) return null;
  const range = sel.getRangeAt(0);
  const where = (place: Node, at: number) => {
    const [node, offset] = inText(place, at);
    const el = (node.nodeType === Node.TEXT_NODE ? node.parentElement : (node as Element))?.closest("[data-start]");
    const unit = el?.closest(`[${attr}]`);
    if (!el || !unit) return null;
    const base = Number(el.getAttribute("data-start"));
    const inside = node.nodeType === Node.TEXT_NODE ? utf16ToCodePoints(node.textContent ?? "", offset) : 0;
    return { unit: unit.getAttribute(attr) ?? "", text: unit.getAttribute("data-text") ?? "", at: base + inside };
  };
  const a = where(range.startContainer, range.startOffset);
  const b = where(range.endContainer, range.endOffset);
  if (!a || !b || a.unit !== b.unit) return null;
  const [start, end] = trimSelection(a.text, Math.min(a.at, b.at), Math.max(a.at, b.at));
  if (end <= start) return null;
  const rect = range.getBoundingClientRect();
  const left = Math.max(12, Math.min(rect.left, window.innerWidth - 380));
  const top = rect.bottom + 300 < window.innerHeight ? rect.bottom + 8 : Math.max(12, rect.top - 300);
  return { unitId: a.unit, start, end, text: sliceCodePoints(a.text, start, end), at: { left, top } };
}

/** Lets go of the selected text: a selection left behind turns the next press on it into a drag. */
export const clearSelection = () => window.getSelection()?.removeAllRanges();
