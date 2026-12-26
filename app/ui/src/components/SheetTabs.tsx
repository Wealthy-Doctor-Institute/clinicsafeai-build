import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";

import { focusWhenDrawn } from "../hooks.ts";
import { rovingIndex } from "../interaction.ts";
import { checkGroups } from "../review_groups.ts";
import type { Sheet } from "../sheet.ts";
import { Icon } from "./Icon.tsx";

const focusHere = (el: HTMLElement | null) => el?.focus({ preventScroll: true });
const LIST_FROM = 6;              // with this many sheets, a list of all of them helps

/** The sheets of a workbook as tabs at the foot of the grid, with the values still to check on each. With
 * many sheets the row scrolls, and a list shows all of them at once. */
export function SheetTabs({ sheets, tab, shared, onTab }: { sheets: Sheet[]; tab: number; shared: boolean; onTab: (tab: number) => void }) {
  const row = useRef<HTMLDivElement>(null);
  const [listed, setListed] = useState(false);
  const open = useMemo(() => sheets.map((s) => checkGroups(s.cells.flatMap((u) => u.highlights_original)).length), [sheets]);
  useEffect(() => {                            // the tab in front is in view; only the row of tabs moves for it
    const [strip, mine] = [row.current, row.current?.children[tab] as HTMLElement | undefined];
    if (!strip || !mine) return;
    const [left, right] = [mine.offsetLeft - strip.offsetLeft, mine.offsetLeft - strip.offsetLeft + mine.offsetWidth];
    if (left < strip.scrollLeft) strip.scrollLeft = left - 8;
    else if (right > strip.scrollLeft + strip.clientWidth) strip.scrollLeft = right - strip.clientWidth + 8;
  }, [tab]);
  const keys = (e: KeyboardEvent, at: number) => {
    const next = rovingIndex(e.key, at, sheets.length, { orientation: "horizontal", wrap: false });
    if (next === null) return;
    e.preventDefault();
    onTab(next);
    (row.current?.children[next] as HTMLElement | undefined)?.focus();
  };
  const close = () => {
    setListed(false);
    focusWhenDrawn(() => document.querySelector(".all-sheets"));
  };
  const label = (s: Sheet) => (shared ? s.sharedName : s.name);
  return (
    <>
      {sheets.length >= LIST_FROM && (
        <span className="anchor">
          <button className="quiet all-sheets" aria-label="All sheets" title="All sheets" aria-expanded={listed} onClick={() => setListed(!listed)}><Icon name="list" /></button>
          {listed && (
            <div className="popover above" role="dialog" aria-label="All sheets" onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); close(); } }}
              onBlur={(e) => { if (!e.currentTarget.contains(e.relatedTarget) && !e.relatedTarget?.closest(".all-sheets")) setListed(false); }}>
              <ul className="sheet-list">
                {sheets.map((s, i) => (
                  <li key={s.number}>
                    <button className={i === tab ? "on" : ""} ref={i === tab ? focusHere : undefined} onClick={() => { onTab(i); close(); }}>
                      <span className="file">{label(s)}</span>{open[i] > 0 && <b className="open">{open[i]}</b>}
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </span>
      )}
      <div className="sheet-tabs" role="tablist" aria-label="Sheets" ref={row}
        onWheel={(e) => { if (!e.deltaX) e.currentTarget.scrollLeft += e.deltaY; }}>
        {sheets.map((s, i) => (
          <button key={s.number} role="tab" aria-selected={i === tab} tabIndex={i === tab ? 0 : -1} className={i === tab ? "on" : ""}
            title={s.name === s.sharedName ? undefined : `${s.name} (named ${s.sharedName} in the download)`}
            onKeyDown={(e) => keys(e, i)} onClick={() => onTab(i)}>
            <span className="file">{label(s)}</span>{open[i] > 0 && <b className="open" title={`${open[i]} to check`}>{open[i]}</b>}
          </button>
        ))}
      </div>
    </>
  );
}
