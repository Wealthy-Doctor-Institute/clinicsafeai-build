import { memo, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode, type UIEvent } from "react";
import { flushSync } from "react-dom";

import { family } from "../labels.ts";
import {
  fitZoom, gridLines, letters, linesInView, measureSheet, nextZoom, openingZoom, ROW, type Sheet, type SheetShow, type Slot, slotsOf, startsOf, widthOf,
  type CellText, ZOOMS,
} from "../sheet.ts";
import type { UnitView } from "../types.ts";
import { type Side, UnitText, useOwnSelection } from "./DocPanes.tsx";
import { Icon } from "./Icon.tsx";
import type { Tick } from "./MapStrip.tsx";
import { SheetTabs } from "./SheetTabs.tsx";

const NO_CELLS = new Map<number, UnitView>();
const GAP_WIDTH = 28;             // a run of empty columns
type Version = "orig" | "red";
/** "auto" until the person chooses a size; "fit" is their choice to see every column. */
export type Zoom = number | "fit" | "auto";
const MARK_WIDTH = { orig: 4, red: 10 };      // what the padding of a highlighted item adds (styles.css, mark.m)

/** The width of a text in the grid, measured in the app's own font. */
const gridWidth = (() => {
  let width: ((text: string) => number) | null = null;
  return (text: string) => {
    if (!width) {
      const pen = document.createElement("canvas").getContext("2d");
      if (pen) pen.font = `500 13px ${getComputedStyle(document.body).fontFamily}`;
      width = widthOf((character) => pen?.measureText(character).width ?? 8);
    }
    return width(text);
  };
})();

/** How large the app's type is on this window: 1 at 16 pixels. A sheet at 100% follows it. */
const typeScale = () => parseFloat(getComputedStyle(document.documentElement).fontSize) / 16;

/** The room the last sheet had: the next one is laid out for it at once, not a second time once it is drawn. */
let lastRoom: { width: number; height: number; type: number } | null = null;

/** What is worked out once for a sheet, however it is shown: its rows, and how wide each column has to
 * be for either version. */
function readSheet(cells: UnitView[]) {
  const rows = new Map<number, Map<number, UnitView>>();
  const texts: Record<Version, CellText[]> = { orig: [], red: [] };
  for (const u of cells) {
    const row = u.locator.row ?? 0;
    const column = u.locator.col ?? 0;
    const line = rows.get(row);
    if (line) line.set(column, u);
    else rows.set(row, new Map([[column, u]]));
    texts.orig.push({ row, column, text: u.original, extra: u.highlights_original.length * MARK_WIDTH.orig });
    texts.red.push({ row, column, text: u.redacted, extra: u.highlights_redacted.length * MARK_WIDTH.red });
  }
  const orig = measureSheet(texts.orig, gridWidth);
  const red = measureSheet(texts.red, gridWidth);
  const tall = new Map(orig.tall);
  for (const [row, height] of red.tall) tall.set(row, Math.max(tall.get(row) ?? 0, height));
  const last = [...rows.keys()].reduce((a, b) => Math.max(a, b), 0);
  return { rows, tall, orig: orig.columns, red: red.columns, lines: gridLines(rows.keys()),
    numbers: Math.max(38, 16 + 8 * String(last + 1).length) };
}

/** The columns as they are drawn, in pixels at this size. Side by side, a column is as wide as the longer
 * version, so it stands at the same place on both. */
function layoutOf(sheet: ReturnType<typeof readSheet>, slots: Slot[], show: SheetShow, scale: number) {
  const px = (n: number) => Math.round(n * scale);
  const widths = slots.map(({ line, side }) => {
    if (!("at" in line)) return px(GAP_WIDTH);
    const [orig, red] = [sheet.orig.get(line.at) ?? 72, sheet.red.get(line.at) ?? 72];
    return px(show === "both" ? Math.max(orig, red) : show === "red" || side === "red" ? red : orig);
  });
  const starts = startsOf(widths);
  const numbers = px(sheet.numbers);
  return { slots, widths, starts, numbers, row: px(ROW), width: numbers + starts[starts.length - 1],
    tall: new Map([...sheet.tall].map(([row, height]) => [row, px(height)])) };
}

const slotKey = ({ line, side }: Slot) => ("at" in line ? `${line.at}${side}` : `e${line.from}`);

/** One row of a grid. It is drawn again only when its own cells change, or when the picked item comes
 * into the row or leaves it. */
const SheetRow = memo(function SheetRow({ r, cells, slots, version, tall, found, selected, onPick }: Side & {
  r: number; cells: Map<number, UnitView>; slots: Slot[]; version: Version | "together"; tall?: number; found: number | null;
}) {
  return (
    <tr aria-rowindex={r + 1} data-line={r} className={tall ? "tall" : undefined} style={tall ? { height: tall } : undefined}>
      <th scope="row">{r + 1}</th>
      {slots.map((slot) => {
        const at = "at" in slot.line ? slot.line.at : null;
        const u = at === null ? undefined : cells.get(at);
        // Together, the cell itself says which version it holds; otherwise the grid it stands in does.
        const shared = version === "together" ? slot.side === "red" : version === "red";
        const kind = version === "together" ? `cell ${shared ? "red" : "orig"}${slot.side !== "once" ? " twice" : ""}${shared && u && u.original === u.redacted ? " alike" : ""}` : "";
        return <td key={slotKey(slot)} className={`${kind}${at !== null && at === found ? " found" : ""}`.trim() || undefined}>
          {u && <UnitText u={u} shared={shared} selected={selected} onPick={onPick} />}</td>;
      })}
    </tr>
  );
});

/** Where to go in the grid, asked for from outside it: a column, or the part a search found. `n` counts
 * the requests, so the same place can be asked for again. */
export interface Goal {
  n: number;
  column?: number;
  unitId?: string;
}

interface Props extends Side {
  sheets: Sheet[];
  tab: number;
  onTab: (tab: number) => void;
  show: SheetShow;
  /** The columns of the sheet in front whose shared version differs, and the row with their names. */
  changed: ReadonlySet<number>;
  header: number | null;
  zoom: Zoom;
  onZoom: (zoom: Zoom) => void;
  onlyChanged: boolean;
  onOnlyChanged: (only: boolean) => void;
  picks: number;
  goal: Goal | null;
  onTicks: (ticks: Tick[]) => void;
}

/** A spreadsheet as a grid, with the ways of Excel: sheets as tabs at the foot, letters and numbers that
 * stay in view, the names of the columns kept at the top. Shown together, every column stands once and a
 * changed one has its codes beside it; side by side, both versions move as one. Only the rows in view are
 * drawn, so a sheet of thousands of rows opens and scrolls at once. The picked item (`picks` counts the
 * picks, so the same item again counts too) is brought into view. */
export const SheetGrid = memo(function SheetGrid(p: Props) {
  const { sheets, tab, show, changed, header, zoom, onlyChanged, selected, picks, goal, onPick, onTicks } = p;
  const together = show === "together";
  const versions = useMemo<Version[]>(() => (show === "both" ? ["orig", "red"] : show === "red" ? ["red"] : ["orig"]), [show]);
  const current = sheets[tab]?.cells ?? sheets[0].cells;
  const read = useMemo(() => readSheet(current), [current]);
  const slots = useMemo(() => slotsOf(read.orig.keys(), changed, show, onlyChanged && changed.size > 0), [read, changed, show, onlyChanged]);

  // At 100% a sheet follows the size of the app's type; "Fit" makes it as small as it takes to see every column.
  const root = useRef<HTMLDivElement>(null);
  const [room, setRoom] = useState(() => lastRoom ?? { width: 0, height: 0, type: typeScale() });
  useLayoutEffect(() => {
    const el = root.current;
    const outer = scroller();
    if (!el || !outer) return undefined;
    const look = () => {
      const next = { width: Math.floor(el.clientWidth / versions.length), height: outer.clientHeight, type: typeScale() };
      lastRoom = next;
      setRoom((now) => (now.width === next.width && now.height === next.height && now.type === next.type ? now : next));
    };
    look();
    const size = new ResizeObserver(look);
    size.observe(el);
    size.observe(outer);
    return () => size.disconnect();
  }, [versions]);
  const full = useMemo(() => layoutOf(read, slots, show, 1).width, [read, slots, show]);
  const level = zoom === "fit" ? fitZoom(full * room.type, room.width) : zoom === "auto" ? openingZoom(full * room.type, room.width) : zoom;
  const sheet = useMemo(() => layoutOf(read, slots, show, level * room.type), [read, slots, show, level, room.type]);
  const { lines } = read;

  // The real heights of rows that wrap, known once drawn: the taller side sets the height of both.
  const [real, setReal] = useState<{ of: typeof sheet; heights: Map<number, number> }>({ of: sheet, heights: new Map() });
  const heights = real.of === sheet ? real.heights : null;
  const starts = useMemo(() => startsOf(lines.map((line) => ("at" in line
    ? heights?.get(line.at) ?? sheet.tall.get(line.at) ?? sheet.row : sheet.row))), [lines, sheet, heights]);

  const body = useRef<HTMLDivElement>(null);
  /** What scrolls the document up and down: the pane this grid stands in. */
  function scroller() { return root.current?.closest<HTMLElement>(".scroll") ?? null; }
  const headerLine = header === null ? -1 : lines.findIndex((l) => "at" in l && l.at === header);
  const [view, setView] = useState<[number, number]>(() => linesInView(starts, 0, 1200));
  const [past, setPast] = useState(false);        // the row with the column names has scrolled out: a copy stays at the top
  const look = useCallback((): [number, number] | null => {
    const outer = scroller();
    return outer && linesInView(starts, outer.scrollTop, outer.clientHeight);
  }, [starts]);
  const same = (a: [number, number], b: [number, number]) => a[0] === b[0] && a[1] === b[1];
  useLayoutEffect(() => {
    const outer = scroller();
    if (!outer) return undefined;
    const settle = () => {
      const next = look();
      if (next) setView((now) => (same(now, next) ? now : next));
      setPast(headerLine >= 0 && outer.scrollTop > starts[headerLine]);
    };
    // Drawn before the browser paints the new place: a fast scroll never shows an empty sheet.
    const moved = () => flushSync(settle);
    settle();
    outer.addEventListener("scroll", moved, { passive: true });
    const size = new ResizeObserver(settle);
    size.observe(outer);
    return () => { outer.removeEventListener("scroll", moved); size.disconnect(); };
  }, [look, starts, headerLine]);

  // Sideways, everything moves together: the column letters, the grid and the scroll bar of both sides.
  // The sheet knows whether columns are cut off on the left or the right, and shades that edge.
  const sideways = useCallback((x: number, from?: Element) => {
    const el = root.current;
    if (!el) return;
    let space = 0;
    for (const part of el.querySelectorAll(".sheet-scroll, .sheet-bar")) {
      if (part !== from && part.scrollLeft !== x) part.scrollLeft = x;
      space = Math.max(space, part.clientWidth);
    }
    el.classList.toggle("more-left", x > 1);
    el.classList.toggle("more-right", x + space < sheet.width - 1);
  }, [sheet]);
  const follow = (e: UIEvent<HTMLDivElement>) => sideways(e.currentTarget.scrollLeft, e.currentTarget);
  const across = () => root.current?.querySelector(".sheet-body .sheet-scroll")?.scrollLeft ?? 0;
  useLayoutEffect(() => {
    const el = root.current;
    if (!el) return undefined;
    // A sheet that stands at its last column stays there when the pane gets narrower, as when the map appears.
    const size = new ResizeObserver(() => sideways(across() > 0 && !el.classList.contains("more-right") ? sheet.width : across()));
    size.observe(el);
    sideways(across());
    return () => size.disconnect();
  }, [sideways, past]);

  /** Brings a cell into view: its row a third from the top when it was out of sight, and its columns, the
   * original and the code beside it, clear of the row numbers. */
  const reveal = (row: number | null, column: number) => {
    const outer = scroller();
    if (!outer || !body.current) return;
    const line = row === null ? -1 : lines.findIndex((l) => "at" in l && l.at === row);
    if (line >= 0) {
      const heads = body.current.offsetTop;        // what stays at the top covers as much
      const kept = headerLine >= 0 && line > headerLine ? sheet.row : 0;
      const foot = root.current?.querySelector<HTMLElement>(".sheet-foot")?.offsetHeight ?? 24;
      if (starts[line] - kept < outer.scrollTop || heads + starts[line] + sheet.row > outer.scrollTop + outer.clientHeight - foot) {
        outer.scrollTop = Math.max(0, starts[line] - outer.clientHeight / 3);
      }
    }
    const mine = sheet.slots.flatMap(({ line: l }, i) => ("at" in l && l.at === column ? [i] : []));
    const pane = body.current.querySelector(".sheet-scroll");
    if (!mine.length || !pane) return;
    const [from, to] = [sheet.starts[mine[0]], sheet.starts[mine[mine.length - 1] + 1]];
    if (from < pane.scrollLeft || to > pane.scrollLeft + pane.clientWidth - sheet.numbers) sideways(Math.max(0, from - 24));
  };

  const own = useOwnSelection(current, selected);
  const pickedUnit = selected === null ? undefined : current.find((u) => own(u) !== null);
  const pickedRow = pickedUnit?.locator.row ?? null;
  useLayoutEffect(() => {
    if (picks && pickedUnit) reveal(pickedUnit.locator.row ?? 0, pickedUnit.locator.col ?? 0);
  }, [picks]);                                 // each pick, also of the same item
  const foundUnit = goal?.unitId ? current.find((u) => u.unit_id === goal.unitId) : undefined;
  useLayoutEffect(() => {
    if (!goal) return;
    if (goal.column !== undefined) reveal(null, goal.column);
    else if (foundUnit) reveal(foundUnit.locator.row ?? 0, foundUnit.locator.col ?? 0);
  }, [goal?.n]);

  // Another sheet, or the columns drawn another way: the first column again; another sheet, its first row too.
  const front = useRef(tab);
  useLayoutEffect(() => {
    if (front.current === tab) return;
    front.current = tab;
    const outer = scroller();
    if (!pickedUnit && !foundUnit && outer) {
      outer.scrollTop = 0;
      sideways(0);
    }
  }, [tab]);

  const [first, last] = view[1] <= lines.length ? view : linesInView(starts, 0, 1200);
  useLayoutEffect(() => {
    if (!sheet.tall.size) return;
    const need = new Map<number, number>();
    for (const row of body.current?.querySelectorAll<HTMLTableRowElement>("tr.tall") ?? []) {
      const at = Number(row.dataset.line);
      const most = Math.max(...[...row.cells].map((c) => (c.firstElementChild as HTMLElement | null)?.offsetHeight ?? 0)) + 9;
      need.set(at, Math.max(need.get(at) ?? sheet.row, most));
    }
    const known = heights ?? new Map<number, number>();
    if (![...need].some(([at, h]) => known.get(at) !== h)) return;
    setReal({ of: sheet, heights: new Map([...known, ...need]) });
  }, [sheet, first, last, heights]);

  // The map beside the scroll bar: each highlighted cell at its own place in the whole sheet.
  useEffect(() => {
    const total = starts[starts.length - 1] || 1;
    const lineOf = new Map(lines.map((l, i) => ["at" in l ? l.at : -1, i]));
    const slotOf = new Map<number, number>();
    sheet.slots.forEach(({ line }, i) => { if ("at" in line && !slotOf.has(line.at)) slotOf.set(line.at, i); });
    const ticks: Tick[] = [];
    for (const u of current) {
      const mark = u.highlights_original.find((h) => h.status === "review") ?? u.highlights_original[0];
      const [line, slot] = [lineOf.get(u.locator.row ?? 0), slotOf.get(u.locator.col ?? 0)];
      if (!mark || line === undefined || slot === undefined) continue;
      ticks.push({ x: sheet.starts[slot] / sheet.width, width: sheet.widths[slot] / sheet.width, y: starts[line] / total,
        height: (starts[line + 1] - starts[line]) / total, kind: mark.status === "review" ? "check" : family(mark.category) });
    }
    onTicks(ticks);
  }, [current, lines, sheet, starts, onTicks]);

  // Ctrl+PageDown and Ctrl+PageUp go to the next and the previous sheet, as in Excel.
  const { onTab } = p;
  useEffect(() => {
    if (sheets.length < 2) return undefined;
    const on = (e: KeyboardEvent) => {
      if (!e.ctrlKey || (e.key !== "PageDown" && e.key !== "PageUp")) return;
      e.preventDefault();
      onTab(Math.min(sheets.length - 1, Math.max(0, tab + (e.key === "PageDown" ? 1 : -1))));
    };
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  }, [sheets.length, tab, onTab]);

  const columns = (
    <colgroup><col style={{ width: sheet.numbers }} />{sheet.widths.map((w, i) => <col key={i} style={{ width: w }} />)}</colgroup>
  );
  const letterRow = () => (
    <div className="sheet-scroll still" onScroll={follow}>
      <table className="sheet" style={{ width: sheet.width }}>
        {columns}
        <thead>
          <tr>
            <th className="corner" aria-hidden="true" />
            {sheet.slots.map((slot) => {
              if (!("at" in slot.line)) return <th key={slotKey(slot)} scope="col" title={`${slot.line.empty} empty columns`}>…</th>;
              if (slot.side === "red" && together) return null;                    // one letter over the original and its code
              return <th key={slotKey(slot)} scope="col" colSpan={together && slot.side === "orig" ? 2 : 1}
                className={goal?.column === slot.line.at ? "found" : undefined}>{letters(slot.line.at)}</th>;
            })}
          </tr>
        </thead>
      </table>
    </div>
  );
  const headerCells = header === null ? NO_CELLS : read.rows.get(header) ?? NO_CELLS;
  const keptRow = (version: Version) => (
    <div className="sheet-scroll still" onScroll={follow}>
      <table className="sheet" style={{ width: sheet.width }}>
        {columns}
        <tbody>
          <tr>
            <th>{(header ?? 0) + 1}</th>
            {sheet.slots.map((slot) => {
              const u = "at" in slot.line ? headerCells.get(slot.line.at) : undefined;
              const shared = together ? slot.side === "red" : version === "red";
              return <td key={slotKey(slot)} className={shared && together ? "red" : undefined}>{u && (shared ? u.redacted : u.original)}</td>;
            })}
          </tr>
        </tbody>
      </table>
    </div>
  );
  const drawn = lines.slice(first, last);
  // Below the last row the empty grid goes on to the foot of the pane, as in Excel.
  const covered = (body.current?.offsetTop ?? 0) + (root.current?.querySelector<HTMLElement>(".sheet-foot")?.offsetHeight ?? 0);
  const below = Math.max(0, room.height - covered - starts[starts.length - 1]);
  const grid = (version: Version) => (
    <div className="sheet-scroll" onScroll={follow} style={{ backgroundPositionX: sheet.width }}>
      <div style={{ height: starts[first], width: sheet.width }} />
      <table className="sheet" style={{ width: sheet.width }} aria-rowcount={lines.length}>
        {columns}
        <tbody>
          {drawn.map((line) => ("at" in line ? (
            <SheetRow key={line.at} r={line.at} cells={read.rows.get(line.at) ?? NO_CELLS} slots={sheet.slots} version={together ? "together" : version}
              tall={sheet.tall.has(line.at) ? heights?.get(line.at) ?? sheet.tall.get(line.at) : undefined}
              found={foundUnit?.locator.row === line.at ? foundUnit.locator.col ?? 0 : null}
              selected={line.at === pickedRow ? selected : null} onPick={onPick} />
          ) : (
            <tr key={`e${line.from}`} className="gap">
              <th scope="row" aria-hidden="true">…</th>
              <td colSpan={sheet.slots.length}>{line.empty.toLocaleString("en")} empty rows</td>
            </tr>
          )))}
        </tbody>
      </table>
      <div style={{ height: starts[starts.length - 1] - starts[last] }} />
      {below > 0 && (
        <table className="sheet blank" style={{ width: sheet.width, height: below }} aria-hidden="true">
          {columns}
          <tbody><tr><th />{sheet.slots.map((slot) => <td key={slotKey(slot)} />)}</tr></tbody>
        </table>
      )}
    </div>
  );
  const bar = () => <div className="sheet-bar" aria-hidden="true" onScroll={follow}><div style={{ width: sheet.width }} /></div>;
  const halves = (part: (version: Version) => ReactNode) => (
    versions.map((v) => <div key={v} className={`sheet-half ${together ? "whole" : `cell ${v}`}`}>{part(v)}</div>)
  );
  const counted = `${read.rows.size.toLocaleString("en")} ${read.rows.size === 1 ? "row" : "rows"}, ${read.orig.size} ${read.orig.size === 1 ? "column" : "columns"}`;
  return (
    <div className={`sheet-view n${versions.length}`} ref={root}
      style={{ ["--numbers" as string]: `${sheet.numbers}px`, ["--row" as string]: `${sheet.row}px`, ["--scale" as string]: level * room.type }}>
      <div className="sheet-top">
        <div className="sheet-pair">{halves(letterRow)}</div>
        {past && <div className="sheet-pair kept" aria-hidden="true">{halves(keptRow)}</div>}
      </div>
      <div className="sheet-pair sheet-body" ref={body}>{halves(grid)}</div>
      <div className="sheet-foot">
        <div className="sheet-pair">{halves(bar)}</div>
        <div className="sheet-tools">
          {sheets.length > 1 ? <SheetTabs sheets={sheets} tab={tab} shared={show === "red"} onTab={onTab} /> : <span className="spacer" />}
          <span className="size figures">{counted}</span>
          {changed.size > 0 && changed.size < read.orig.size && (
            <button className="quiet" aria-pressed={onlyChanged} onClick={() => p.onOnlyChanged(!onlyChanged)}>Changed columns only</button>
          )}
          <span className="zoom" role="group" aria-label="Zoom">
            <button className="quiet" aria-label="Zoom out" disabled={level <= ZOOMS[0]} onClick={() => p.onZoom(nextZoom(level, -1))}><Icon name="minus" /></button>
            <button className="quiet figures" title="Back to 100%" onClick={() => p.onZoom(1)}>{Math.round(level * 100)}%</button>
            <button className="quiet" aria-label="Zoom in" disabled={level >= ZOOMS[ZOOMS.length - 1]} onClick={() => p.onZoom(nextZoom(level, 1))}><Icon name="plus" /></button>
            <button className="quiet" aria-pressed={zoom === "fit"} title="Every column in view" onClick={() => p.onZoom(zoom === "fit" ? "auto" : "fit")}>Fit</button>
          </span>
        </div>
      </div>
    </div>
  );
});
