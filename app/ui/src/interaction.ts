// How the screen answers the pointer and the keyboard: small rules with no DOM and no React, so each
// one is tested on its own (interaction.test.ts). The React hooks that use them are in hooks.ts.

export interface Point {
  x: number;
  y: number;
}

/** A press and a release closer together than this, in screen pixels, make a click, not a drag
 * (Windows starts a drag after 4 pixels, macOS after about 3 points). */
/** SEC-7: minutes without use after which the app locks. The engine applies the same limit
 * (app/engine/service.py IDLE_LOCK_SECONDS). */
export const IDLE_LOCK_MINUTES = 15;

export const CLICK_SLOP_PX = 5;

/** True when the pointer moved between the press and the release, but less than a drag: the press
 * was meant as a click, and the letters a slight slip of the hand selected are not what was meant.
 * A press and release at the very same point is an ordinary click, and false here. */
export function slippedClick(down: Point | null, up: Point, slop = CLICK_SLOP_PX): boolean {
  if (!down) return false;
  const moved = Math.hypot(up.x - down.x, up.y - down.y);
  return moved > 0 && moved < slop;
}

/** A box on a page, in page units: [left, top, right, bottom]. */
export type PageBox = [number, number, number, number];

/** The part of a box that lies on the page, with its corners in order: a drag that runs past the
 * edge of the page stops at the edge. */
export function clampToPage(box: PageBox, width: number, height: number): PageBox {
  const [a, b, c, d] = box;
  const within = (v: number, max: number) => Math.min(max, Math.max(0, v));
  return [within(Math.min(a, c), width), within(Math.min(b, d), height), within(Math.max(a, c), width), within(Math.max(b, d), height)];
}

/** True when a box drawn on a page is a deliberate area: at least `minUnits` page units on each side,
 * and larger on screen than a click in at least one direction. `scaleX` and `scaleY` are screen
 * pixels per page unit. On a large scanned page one pixel is several page units, so a click that
 * slips by two pixels would otherwise cover a sliver of the page. */
export function isDrawnArea(box: PageBox, minUnits: number, scaleX: number, scaleY: number, slop = CLICK_SLOP_PX): boolean {
  const width = box[2] - box[0];
  const height = box[3] - box[1];
  if (width < minUnits || height < minUnits) return false;
  return width * scaleX >= slop || height * scaleY >= slop;
}

export type Orientation = "horizontal" | "vertical" | "both";

/** Arrow keys inside a group that is one stop for the Tab key (roving tabindex, WAI-ARIA APG): the
 * index that takes the focus for `key`, or null when the group does not answer that key. `index` is
 * where the focus is now (-1 for nowhere). With `wrap`, the last item is followed by the first;
 * with `ends`, Home and End go to the first and the last item. */
export function rovingIndex(key: string, index: number, count: number,
  { orientation = "both", wrap = true, ends = true }: { orientation?: Orientation; wrap?: boolean; ends?: boolean } = {}): number | null {
  if (count <= 0) return null;
  if (ends && key === "Home") return 0;
  if (ends && key === "End") return count - 1;
  const across = orientation !== "vertical";
  const down = orientation !== "horizontal";
  const forward = (across && key === "ArrowRight") || (down && key === "ArrowDown");
  const back = (across && key === "ArrowLeft") || (down && key === "ArrowUp");
  if (!forward && !back) return null;
  if (index < 0 || index >= count) return forward ? 0 : count - 1;
  const next = index + (forward ? 1 : -1);
  if (wrap) return (next + count) % count;
  return Math.min(count - 1, Math.max(0, next));
}

// The shape of a code as issued (contracts.TOKEN_PATTERN), and as a person may type it.
const CODE = /^\[([A-Z_]+)-([0-9A-HJKMNP-TV-Z]{6})\]$/;
const LOOSE_CODE = /^\[[ \t]*([A-Za-z_]{2,24})[ \t]*-[ \t]*([0-9A-Za-z]{6})[ \t]*\]$/;

/** The code a typed piece of text stands for when only its case, its spacing or a look-alike letter
 * (I and L for 1, O for 0; codes have none of those letters) differs from the code as issued. It is
 * the reading Restore names already uses (deid/vault/tokens.py canonical_token), so a code is read
 * the same way everywhere. Null when the text is not one whole code: nothing is guessed. */
export function canonicalCode(text: string): string | null {
  const match = LOOSE_CODE.exec(text.trim());
  if (!match) return null;
  const chars = match[2].toUpperCase().replace(/[IL]/g, "1").replace(/O/g, "0");
  const code = `[${match[1].toUpperCase()}-${chars}]`;
  return CODE.test(code) ? code : null;
}

/** What a control needs to be given the focus back. */
export interface Focusable {
  readonly isConnected: boolean;
  readonly disabled?: boolean;
  getClientRects(): { readonly length: number };
  focus(options?: { preventScroll?: boolean }): void;
}

/** The first candidate that can take the focus: still on the page, not disabled, and shown (an
 * element with no layout box, such as one inside a hidden part, has no client rects). */
export function firstFocusable<T extends Focusable>(candidates: readonly (T | null | undefined)[]): T | null {
  for (const candidate of candidates) {
    if (candidate && candidate.isConnected && !candidate.disabled && candidate.getClientRects().length > 0) return candidate;
  }
  return null;
}

/** Where the reader was in each open file and view, so a file opens again at the same place: after
 * the report, after the other view, or after another file. Numbers only, kept in memory while the
 * app runs, never stored; Lock clears them with the open files. At most `limit` places are kept. */
export function scrollPlaces(limit = 100) {
  const places = new Map<string, number>();
  return {
    get: (key: string): number | undefined => places.get(key),
    set: (key: string, top: number) => {
      places.delete(key);
      places.set(key, Math.max(0, Math.round(top)));
      while (places.size > limit) {
        const oldest = places.keys().next();
        if (oldest.done) break;
        places.delete(oldest.value);
      }
    },
    clear: () => places.clear(),
    get size() {
      return places.size;
    },
  };
}

/** The one list of places for this window. */
export const scrollMemory = scrollPlaces();
