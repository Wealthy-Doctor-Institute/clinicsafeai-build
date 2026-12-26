import { forwardRef, useCallback, useEffect, useImperativeHandle, useRef, type PointerEvent, type RefObject } from "react";

import type { Family } from "../labels.ts";

/** One mark on the map: where it stands in the whole file, as shares of its width and height, and what
 * it is. Places and types only: no text of the file is in it. */
export interface Tick {
  x: number;
  y: number;
  width: number;
  height: number;
  kind: Family | "check";
}

export interface MapHandle {
  /** Draws another set of marks; an empty list takes the map away. */
  show: (ticks: Tick[]) => void;
}

const MIN_TICK = 1.5;              // px: a mark is never thinner, so one item in 4,000 rows is still seen
const [MIN_CHECK, MAX_CHECK] = [4, 14];

/** The whole file in miniature beside its scroll bar: colour where something was replaced, bright yellow
 * where a check is still open, and a frame round the part in view. A click or a drag goes there.
 * The scroll bar and the keyboard do the same, so it is left out for screen readers. */
export const MapStrip = forwardRef<MapHandle, { scroller: RefObject<HTMLDivElement | null> }>(function MapStrip({ scroller }, ref) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const frame = useRef<HTMLDivElement>(null);
  const strip = useRef<HTMLDivElement>(null);
  const ticks = useRef<Tick[]>([]);
  const queued = useRef(0);

  const place = useCallback(() => {
    const [el, box, own] = [scroller.current, frame.current, strip.current];
    if (!el || !box || !own) return;
    const long = el.scrollHeight > el.clientHeight * 1.15 && ticks.current.length > 0;
    if (own.classList.contains("off") === long) {
      own.classList.toggle("off", !long);
      if (long) draw();
    }
    const height = own.clientHeight;
    box.style.transform = `translateY(${(el.scrollTop / el.scrollHeight) * height}px)`;
    box.style.height = `${Math.max(12, (el.clientHeight / el.scrollHeight) * height)}px`;
  }, [scroller]);

  const draw = useCallback(() => {
    const [paper, own] = [canvas.current, strip.current];
    const pen = paper?.getContext("2d");
    if (!paper || !own || !pen || own.clientHeight === 0) return;
    const scale = window.devicePixelRatio || 1;
    const [w, h] = [own.clientWidth, own.clientHeight];
    paper.width = Math.round(w * scale);
    paper.height = Math.round(h * scale);
    pen.scale(scale, scale);
    const style = getComputedStyle(own);
    const ink = new Map<string, string>();
    const colour = (kind: string) => {
      const known = ink.get(kind) ?? style.getPropertyValue(kind === "check" ? "--marker-deep" : `--${kind}`).trim();
      ink.set(kind, known);
      return known;
    };
    pen.globalAlpha = 0.65;
    for (const t of ticks.current) {
      if (t.kind === "check") continue;
      pen.fillStyle = colour(t.kind);
      pen.fillRect(t.x * w, t.y * h, Math.max(2, t.width * w), Math.max(MIN_TICK, t.height * h));
    }
    pen.globalAlpha = 1;
    for (const t of ticks.current) {
      if (t.kind !== "check") continue;
      pen.fillStyle = colour("check");
      pen.fillRect(0, t.y * h - 1, w, Math.min(MAX_CHECK, Math.max(MIN_CHECK, t.height * h)));
    }
  }, []);

  const later = useCallback(() => {
    cancelAnimationFrame(queued.current);
    queued.current = requestAnimationFrame(() => { place(); draw(); });
  }, [place, draw]);

  useImperativeHandle(ref, () => ({ show: (next) => { ticks.current = next; later(); } }), [later]);
  useEffect(() => {
    const el = scroller.current;
    if (!el) return undefined;
    el.addEventListener("scroll", place, { passive: true });
    const size = new ResizeObserver(later);
    size.observe(el);
    return () => { el.removeEventListener("scroll", place); size.disconnect(); cancelAnimationFrame(queued.current); };
  }, [scroller, place, later]);

  const go = (e: PointerEvent<HTMLDivElement>) => {
    const [el, own] = [scroller.current, strip.current];
    if (!el || !own || (e.type === "pointermove" && !e.buttons)) return;
    if (e.type === "pointerdown") own.setPointerCapture(e.pointerId);
    const share = (e.clientY - own.getBoundingClientRect().top) / own.clientHeight;
    el.scrollTop = share * el.scrollHeight - el.clientHeight / 2;
  };
  return (
    <div className="map off" ref={strip} aria-hidden="true" onPointerDown={go} onPointerMove={go}>
      <canvas ref={canvas} />
      <div className="map-view" ref={frame} />
    </div>
  );
});
