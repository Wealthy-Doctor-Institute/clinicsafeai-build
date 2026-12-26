import { useImperativeHandle, useState, type Ref } from "react";

export interface HoverHandle {
  show: (rect: DOMRect | null) => void;
}

const sameRect = (a: DOMRect | null, b: DOMRect | null) =>
  a === b || (a !== null && b !== null && a.left === b.left && a.top === b.top && a.width === b.width && a.height === b.height);

/** The outline under the word a click would mark. It keeps its own state, so following the pointer
 * draws this outline only, never the document, and only when the pointer reaches another word. It
 * stays on the page, on a layer of its own, and is moved with a transform and hidden, never taken
 * out: taking it out and putting it back made the browser paint a large file again each time. */
export function HoverWord({ ref, hidden }: { ref: Ref<HoverHandle>; hidden: boolean }) {
  const [rect, setRect] = useState<DOMRect | null>(null);
  useImperativeHandle(ref, () => ({ show: (next) => setRect((now) => (sameRect(now, next) ? now : next)) }), []);
  const shown = rect !== null && !hidden;
  return (
    <div className={`hover-word${shown ? "" : " off"}`} aria-hidden="true"
      style={rect ? { transform: `translate(${rect.left - 2}px, ${rect.top - 1}px)`, width: rect.width + 4, height: rect.height + 2 } : undefined} />
  );
}
