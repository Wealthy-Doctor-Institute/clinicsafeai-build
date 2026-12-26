// Hooks for how the screen feels in use: where the keyboard focus goes after work, and notices that
// do not flash. The rules they apply are in interaction.ts, where they are tested.
import { useCallback, useEffect, useRef, useState } from "react";

import { firstFocusable } from "./interaction.ts";

type Target = () => Element | null | undefined;

const lost = () => !document.activeElement || document.activeElement === document.body;

const focusIn = (el: Element | null): HTMLElement | null =>
  (el?.closest("[role='group'], [role='radiogroup'], form, section")?.querySelector<HTMLElement>(
    "button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled)") ?? null);

const asFocusable = (el: Element | null | undefined) => (el instanceof HTMLElement ? el as HTMLElement & { disabled?: boolean } : null);

/** Keeps the keyboard focus where the person works. While the engine works, the screen disables its
 * buttons, and both web views (WebView2 on Windows, WKWebView on macOS) then move the focus to the
 * page itself and never give it back: the next Tab starts again at the top of the window.
 *
 * Call the function this returns as the work starts, with a target for afterwards if the next step
 * is somewhere else. When `busy` is false again, the focus goes to the first that can take it of:
 * the target; the control that was used; and, only when no target was given and `nearby` is not
 * false, the first enabled control in that control's group, form or section. Nothing moves when the person
 * has put the focus somewhere else in the meantime, and the page never scrolls for it. */
export function useFocusReturn(busy: boolean): (target?: Target, options?: { nearby?: boolean }) => void {
  const saved = useRef<{ from: Element | null; target?: Target; nearby: boolean } | null>(null);
  useEffect(() => {
    if (busy || !saved.current) return;
    const { from, target, nearby } = saved.current;
    saved.current = null;
    if (!lost() && document.activeElement !== from) return;
    const next = firstFocusable([asFocusable(target?.()), asFocusable(from), nearby ? focusIn(from) : null]);
    if (next && next !== document.activeElement) next.focus({ preventScroll: true });
  }, [busy]);
  return useCallback((target?: Target, options?: { nearby?: boolean }) => {
    saved.current = { from: document.activeElement, target, nearby: options?.nearby ?? !target };
  }, []);
}

/** After a change that removes the control in use (a panel that changes to its next step), put the
 * focus on `target` once the screen has drawn the change, if the focus was lost with the control. */
export function focusWhenDrawn(target: Target): void {
  requestAnimationFrame(() => requestAnimationFrame(() => {
    if (!lost()) return;
    firstFocusable([asFocusable(target())])?.focus({ preventScroll: true });
  }));
}

/** True once `on` has stayed true for `ms`. A notice about work is shown only when the work takes
 * that long, so quick work does not flash a notice on and off (and screen readers are not told about
 * work that is already done); it goes away as soon as the work ends. */
export function useDelayed(on: boolean, ms = 300): boolean {
  const [late, setLate] = useState(false);
  useEffect(() => {
    if (!on) {
      setLate(false);
      return undefined;
    }
    const timer = window.setTimeout(() => setLate(true), ms);
    return () => window.clearTimeout(timer);
  }, [on, ms]);
  return on && late;
}

/**
 * A file dropped beside a drop area is not handed to the browser. Without this, the app window opened
 * the dropped file, a patient's document, in the computer's web browser (D-56). The drop areas take
 * their own drops first; anywhere else the pointer shows that nothing is dropped there.
 */
export function useNoStrayDrops(): void {
  useEffect(() => {
    const keep = (e: DragEvent) => {
      if (e.defaultPrevented) return;                 // a drop area has it
      e.preventDefault();
      if (e.dataTransfer) e.dataTransfer.dropEffect = "none";
    };
    window.addEventListener("dragover", keep);
    window.addEventListener("drop", keep);
    return () => {
      window.removeEventListener("dragover", keep);
      window.removeEventListener("drop", keep);
    };
  }, []);
}
