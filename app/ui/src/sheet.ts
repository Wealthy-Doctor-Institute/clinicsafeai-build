// The lines of a spreadsheet grid. A sheet can hold one stray value thousands of rows or columns
// away from its table; drawing every empty line between them would freeze the window (D-56).
import { family, type Family } from "./labels.ts";
import type { UnitView } from "./types.ts";

/** A row or column drawn with its own number, or a run of empty ones drawn as one narrow line. */
export type GridLine = { at: number } | { empty: number; from: number };

/** Empty lines in a row that are still drawn one by one, so an ordinary gap looks as it does in Excel. */
export const GAP = 20;

/**
 * The rows (or columns) of a sheet to draw, in order.
 *
 * Args:
 *   used: The numbers of the lines that hold a value, from 0, in any order.
 *   gap: The longest run of empty lines that is drawn line by line.
 *
 * Returns:
 *   Every used line, every empty line of a short run, and one entry for each longer run.
 */
export function gridLines(used: Iterable<number>, gap: number = GAP): GridLine[] {
  const out: GridLine[] = [];
  let next = 0;
  for (const line of [...new Set(used)].sort((a, b) => a - b)) {
    if (line - next > gap) out.push({ empty: line - next, from: next });
    else for (let at = next; at < line; at++) out.push({ at });
    out.push({ at: line });
    next = line + 1;
  }
  return out;
}

/** The height of a one-line row, the height of the column letters, and the widths a column can have, in
 * pixels (styles.css, table.sheet). A column is as wide as its longest value up to MAX_COLUMN; only
 * longer text wraps, between words, so a date or a code is never cut. */
export const ROW = 28;
export const MIN_COLUMN = 48;
export const MAX_COLUMN = 340;
const PADDING = 24;               // of a cell, left and right, and a little room for rounding
const LINE = 19;                  // of text, in a cell that wraps

/** A value of a sheet: where it stands, its text, and what its highlighted items add to its width. */
export interface CellText {
  row: number;
  column: number;
  text: string;
  extra: number;
}

export interface Measured {
  /** Width of each column, by its number. */
  columns: Map<number, number>;
  /** Rows with a value that wraps, with the height to expect until the row is drawn and measured. */
  tall: Map<number, number>;
}

/**
 * How wide the columns of a sheet are and which rows need more than one line.
 *
 * Args:
 *   cells: Every value of the sheet, from both sides, so the two grids get the same columns.
 *   width: The width of a text in the grid's font.
 *
 * Returns:
 *   The width of each column that holds a value, and the rows that wrap.
 */
export function measureSheet(cells: readonly CellText[], width: (text: string) => number): Measured {
  const columns = new Map<number, number>();
  const needs = cells.map((c) => {
    const need = Math.ceil(width(c.text) + c.extra + PADDING);
    const now = columns.get(c.column) ?? MIN_COLUMN;
    if (need > now) columns.set(c.column, Math.min(MAX_COLUMN, need));
    else if (!columns.has(c.column)) columns.set(c.column, now);
    return need;
  });
  const tall = new Map<number, number>();
  cells.forEach((c, i) => {
    const breaks = c.text.split("\n").length - 1;
    if (needs[i] <= MAX_COLUMN && breaks === 0) return;
    const lines = Math.ceil((needs[i] * 1.1) / (MAX_COLUMN - PADDING)) + breaks;
    tall.set(c.row, Math.max(tall.get(c.row) ?? 0, ROW + (lines - 1) * LINE));
  });
  return { columns, tall };
}

/** A width function that measures each character once: a sheet of 30,000 values takes milliseconds. */
export function widthOf(measure: (character: string) => number): (text: string) => number {
  const known = new Map<string, number>();
  return (text) => {
    let sum = 0;
    for (const character of text) {
      let w = known.get(character);
      if (w === undefined) known.set(character, w = measure(character));
      sum += w;
    }
    return sum;
  };
}

/** Where each line starts, from the heights of the lines; one entry more than there are lines. */
export function startsOf(heights: readonly number[]): number[] {
  const starts = [0];
  for (const h of heights) starts.push(starts[starts.length - 1] + h);
  return starts;
}

/** Lines are drawn in groups of this many, so scrolling draws anew every few hundred pixels only. */
const GROUP = 12;

/**
 * The lines to draw for the part of the sheet in view.
 *
 * Args:
 *   starts: As `startsOf` gives them.
 *   top: Where the view starts, in pixels from the first line.
 *   height: How high the view is.
 *
 * Returns:
 *   The first line to draw and the one after the last: whole groups, with one more on either side.
 */
export function linesInView(starts: readonly number[], top: number, height: number): [number, number] {
  const count = starts.length - 1;
  const lineAt = (y: number) => {
    let low = 0;
    let high = count;
    while (low < high) {
      const middle = (low + high) >> 1;
      if (starts[middle + 1] <= y) low = middle + 1;
      else high = middle;
    }
    return low;
  };
  const first = (Math.floor(lineAt(top) / GROUP) - 1) * GROUP;
  const last = (Math.floor(lineAt(top + height) / GROUP) + 2) * GROUP;
  return [Math.max(0, first), Math.min(count, last)];
}

// -- the sheets of a workbook and what is done to their columns (D-63) ------------------------------

/** How a spreadsheet is shown: every column once with the code beside what it replaces, both versions
 * side by side, or one of them. */
export type SheetShow = "together" | "both" | "orig" | "red";

/** The letter of a column, as Excel writes it: 0 is A, 26 is AA. */
export function letters(column: number): string {
  let s = "";
  for (let i = column + 1; i > 0; i = Math.floor((i - 1) / 26)) s = String.fromCharCode(65 + ((i - 1) % 26)) + s;
  return s;
}

/** One sheet of a file: its number in the workbook (from 0), its name, and its cells in order. */
export interface Sheet {
  number: number;
  name: string;
  /** Its name in the download, which never holds the original one. */
  sharedName: string;
  cells: UnitView[];
}

/**
 * The sheets of a file with the names on their tabs.
 *
 * Args:
 *   units: Every part of the file; a workbook lists its sheet names among the hidden ones, in order.
 *
 * Returns:
 *   Each sheet that holds a value, in workbook order. A sheet without a name is "Sheet 1", "Sheet 2"...
 */
export function sheetsOf(units: readonly UnitView[]): Sheet[] {
  const names = units.filter((u) => u.locator.kind === "metadata" && u.locator.field === "sheet_name").map((u) => u.original);
  const by = new Map<number, UnitView[]>();
  for (const u of units) {
    if (u.hidden || (u.locator.kind !== "xlsx_cell" && u.locator.kind !== "csv_cell")) continue;
    const at = u.locator.kind === "xlsx_cell" ? u.locator.table ?? 0 : 0;
    const cells = by.get(at);
    if (cells) cells.push(u);
    else by.set(at, [u]);
  }
  return [...by.entries()].sort((a, b) => a[0] - b[0])
    .map(([number, cells]) => ({ number, name: names[number]?.trim() || `Sheet ${number + 1}`, sharedName: `Sheet${number + 1}`, cells }));
}

/** What is done to one column of a sheet. */
export interface ColumnFacts {
  column: number;
  /** The text of the header row in this column, or "". */
  name: string;
  /** Replaced values, by family of type, most first. */
  replaced: [Family, number][];
  /** Items still to check. */
  open: number;
  /** True when what is shared differs from the original somewhere, or the reviewer decided on it. */
  changed: boolean;
}

/**
 * The row with the names of the columns: the first of the top rows that is about as full as the
 * table, so a title above the table is passed over.
 *
 * Args:
 *   filled: How many cells hold a value in each used row, in order: [row, cells].
 *
 * Returns:
 *   The number of the row, or null for a sheet of one row or one column.
 */
export function headerRow(filled: readonly (readonly [number, number])[]): number | null {
  if (filled.length < 2) return null;
  const top = filled.slice(0, 20);
  const width = Math.max(...top.map(([, n]) => n));
  if (width < 2) return null;
  return top.slice(0, 10).find(([, n]) => n * 2 > width)?.[0] ?? null;
}

/**
 * What happens to each column of a sheet, in column order: the list beside the sheet, and the columns
 * that are drawn twice when both versions are shown together.
 *
 * Args:
 *   cells: The cells of the sheet.
 *   header: The row with the names of the columns, as `headerRow` gives it.
 *
 * Returns:
 *   One entry for each column that holds a value.
 */
export function columnFacts(cells: readonly UnitView[], header: number | null): ColumnFacts[] {
  const by = new Map<number, { name: string; families: Map<Family, number>; open: number; changed: boolean }>();
  for (const u of cells) {
    const at = u.locator.col ?? 0;
    let facts = by.get(at);
    if (!facts) by.set(at, facts = { name: "", families: new Map(), open: 0, changed: false });
    if (header !== null && u.locator.row === header) facts.name = u.original;
    if (u.original !== u.redacted) facts.changed = true;
    for (const h of u.highlights_original) {
      if (h.status === "review") facts.open += 1;
      if (h.status !== "auto") facts.changed = true;
      if (h.status === "auto" || h.status === "removed_by_user" || h.status === "added_by_user") {
        const f = family(h.category);
        if (u.original !== u.redacted) facts.families.set(f, (facts.families.get(f) ?? 0) + 1);
      }
    }
  }
  return [...by.entries()].sort((a, b) => a[0] - b[0]).map(([column, { name, families, open, changed }]) => ({
    column, name, open, changed, replaced: [...families].sort((a, b) => b[1] - a[1]),
  }));
}

/** A column as it is drawn. Shown together, a changed column has a place for the original ("orig") and
 * one for what is shared ("red"); every other column stands once ("once"), and in a view of one version
 * the grid itself says which version that is. */
export interface Slot {
  line: GridLine;
  side: "orig" | "red" | "once";
}

/**
 * The columns to draw, from left to right.
 *
 * Args:
 *   used: The columns that hold a value.
 *   changed: The columns whose shared version differs.
 *   show: How the sheet is shown.
 *   onlyChanged: Leave out the columns that are shared as written.
 *
 * Returns:
 *   One slot a column; shown together, a changed column has two, the original and what is shared.
 */
export function slotsOf(used: Iterable<number>, changed: ReadonlySet<number>, show: SheetShow, onlyChanged: boolean): Slot[] {
  const lines: GridLine[] = onlyChanged
    ? [...new Set(used)].filter((c) => changed.has(c)).sort((a, b) => a - b).map((at) => ({ at }))
    : gridLines(used);
  if (show !== "together") return lines.map((line) => ({ line, side: "once" }));
  return lines.flatMap((line): Slot[] => ("at" in line && changed.has(line.at)
    ? [{ line, side: "orig" }, { line, side: "red" }] : [{ line, side: "once" }]));
}

export const ZOOMS = [0.5, 0.6, 0.7, 0.8, 0.9, 1, 1.1, 1.25, 1.5, 1.75, 2] as const;

/** The next step of the zoom, up or down; the ends stay where they are. */
export function nextZoom(now: number, by: 1 | -1): number {
  const steps = by > 0 ? ZOOMS.filter((z) => z > now + 0.001) : ZOOMS.filter((z) => z < now - 0.001).reverse();
  return steps[0] ?? now;
}

/** How much smaller a sheet may open, by itself, when that brings every column into view. */
const LITTLE = 0.8;

/** The zoom a sheet opens at until one is chosen: 100%, or a little less when all of it then fits. */
export function openingZoom(width: number, room: number): number {
  const fit = fitZoom(width, room);
  return fit >= LITTLE ? fit : 1;
}

/** The zoom at which a sheet of `width` pixels fits into `room`: never larger than 100%, never so small
 * that it can't be read (then the rest is reached by scrolling). */
export function fitZoom(width: number, room: number): number {
  if (width <= 0 || room <= 0) return 1;
  return Math.max(ZOOMS[0], Math.min(1, Math.floor((room / width) * 100) / 100));
}
