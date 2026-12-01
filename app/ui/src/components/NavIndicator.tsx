import { useLayoutEffect, useRef } from "react";

/** The highlight behind the current sidebar item. It slides to the item that is chosen, so moving
 * between screens reads as one motion. It is decoration only; the item itself carries aria-current. */
export function NavIndicator({ active }: { active: string }) {
  const ref = useRef<HTMLSpanElement>(null);
  useLayoutEffect(() => {
    const bar = ref.current;
    const side = bar?.parentElement;
    if (!bar || !side) return;
    const place = () => {
      const on = side.querySelector<HTMLElement>("nav button.on");
      if (!on) { bar.style.opacity = "0"; return; }
      const a = side.getBoundingClientRect();
      const b = on.getBoundingClientRect();
      bar.style.transform = `translate(${b.left - a.left}px, ${b.top - a.top + side.scrollTop}px)`;
      bar.style.width = `${b.width}px`;
      bar.style.height = `${b.height}px`;
      bar.style.opacity = "1";
      side.classList.add("has-indicator");
    };
    place();
    window.addEventListener("resize", place);
    return () => window.removeEventListener("resize", place);
  }, [active]);
  return <span ref={ref} className="nav-indicator" aria-hidden="true" />;
}
