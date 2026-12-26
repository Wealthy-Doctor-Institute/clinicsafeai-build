// The marks of the map beside a document (D-63), read from the page as it is laid out: where each
// highlighted item stands. Places and types only.
import type { Tick } from "../../components/MapStrip.tsx";
import type { Family } from "../../labels.ts";

const FAMILIES: Family[] = ["name", "date", "id", "place", "organization", "contact", "other"];
const MOST = 5000;                 // more marks than a map can show

/** Every highlighted item of the original (or of the version to share, when it is shown alone). A row whose
 * inside is not laid out while it is out of view (styles.css, content-visibility) gives its own place:
 * asking for the places inside it would lay out the whole file. */
function read(scroller: HTMLElement): Tick[] {
  const box = scroller.getBoundingClientRect();
  const whole = scroller.scrollHeight;
  const side = scroller.closest(".show-red") ? "red" : "orig";
  const shared = side === "red" ? ".page-frame.shared" : ".page-frame.orig";
  const items = [...scroller.querySelectorAll(`.cell.${side} mark.m, ${shared} .pbox`)].slice(0, MOST);
  return items.map((el) => {
    const row = el.closest(".row.part");
    const r = (row ?? el).getBoundingClientRect();
    const frame = row ? null : el.closest(".cell, .page-frame")!.getBoundingClientRect();
    const kind = el.classList.contains("s-review") ? "check" : FAMILIES.find((f) => el.classList.contains(`f-${f}`)) ?? "other";
    return { x: frame ? (r.left - frame.left) / frame.width : 0.2, width: frame ? r.width / frame.width : 0.4, kind,
      y: (r.top - box.top + scroller.scrollTop) / whole, height: r.height / whole };
  });
}

/**
 * Keeps the map of a document right: read once it is laid out, and again when its width changes.
 *
 * Args:
 *   scroller: The pane the document scrolls in.
 *   show: Takes the marks.
 *
 * Returns:
 *   The clean-up.
 */
export function documentTicks(scroller: HTMLElement, show: (ticks: Tick[]) => void): () => void {
  let timer = 0;
  const later = () => { window.clearTimeout(timer); timer = window.setTimeout(() => show(read(scroller)), 60); };
  const size = new ResizeObserver(later);
  size.observe(scroller);
  if (scroller.lastElementChild) size.observe(scroller.lastElementChild);      // pages grow as their pictures come
  later();
  return () => { window.clearTimeout(timer); size.disconnect(); };
}
