import { useEffect, useRef, useState } from "react";

const MS = 420;

function reducedMotion(): boolean {
  return typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
}

/** A count that runs to its new value when it changes, so a decision visibly moves the summary.
 * The final value is what screen readers and tests read: the element's text is the target at the end. */
export function CountUp({ value }: { value: number }) {
  const [shown, setShown] = useState(value);
  const from = useRef(value);
  const [bump, setBump] = useState(false);

  useEffect(() => {
    const start = from.current;
    from.current = value;
    if (start === value) return;
    if (reducedMotion()) { setShown(value); return; }
    setBump(true);
    let frame = 0;
    const t0 = performance.now();
    const step = (now: number) => {
      const p = Math.min(1, (now - t0) / MS);
      const eased = 1 - (1 - p) ** 3;
      setShown(Math.round(start + (value - start) * eased));
      if (p < 1) frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
    return () => { cancelAnimationFrame(frame); setShown(value); };
  }, [value]);

  return <b className={bump ? "bump" : undefined} onAnimationEnd={() => setBump(false)}>{shown}</b>;
}
