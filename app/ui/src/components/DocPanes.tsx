import { memo, useMemo, useRef, useState, type UIEvent } from "react";

import { locatorLabel } from "../labels.ts";
import type { UnitView } from "../types.ts";
import { Marked } from "./Marked.tsx";

/** Shown in place of a part the checks could not finish on: nothing of it is shared (fail closed). */
export const UNCHECKED = "This part couldn't be checked, so it is hidden.";

/** A part with text whose shared version is empty: the engine withheld it after a checking error. */
export function unchecked(u: { original: string; redacted: string; hidden?: boolean }): boolean {
  return u.original.trim() !== "" && u.redacted === "";
}

interface Side {
  selected: string | null;
  onPick: (findingId: string) => void;
}

/** The picked item, for the one unit that holds it, and null for every other unit. With UnitText
 * memoised, picking an item draws the unit it leaves and the unit it comes into, not every unit of
 * the file (a 1,500-row spreadsheet has 30,000 cells on screen). */
function useOwnSelection(units: UnitView[], selected: string | null): (u: UnitView) => string | null {
  const holder = useMemo(() => {
    const map = new Map<string, string>();
    for (const u of units) {
      for (const h of u.highlights_original) map.set(h.finding_id, u.unit_id);
      for (const h of u.highlights_redacted) map.set(h.finding_id, u.unit_id);
    }
    return map;
  }, [units]);
  const unit = selected === null ? undefined : holder.get(selected);
  return (u: UnitView) => (u.unit_id === unit ? selected : null);
}

/** One unit as it was written (with its items) or as it will be shared. The original side carries
 * data-unit and data-text, so a selection there marks missed text; the shared side carries
 * data-shared and data-text, so a selection there changes the wording (contract 0.8.0). */
export const UnitText = memo(function UnitText({ u, shared, selected, onPick }: Side & { u: UnitView; shared: boolean }) {
  if (!shared) {
    return (
      <span className="u" data-unit={u.unit_id} data-text={u.original}>
        <Marked text={u.original} highlights={u.highlights_original} selected={selected} onPick={onPick} />
      </span>
    );
  }
  if (unchecked(u)) return <span className="unchecked" role="note">{UNCHECKED}</span>;
  return (
    <span className="u" data-shared={u.unit_id} data-text={u.redacted}>
      <Marked text={u.redacted} highlights={u.highlights_redacted} selected={selected} onPick={onPick} />
    </span>
  );
});

type Block =
  | { key: string; kind: "caption"; text: string }
  | { key: string; kind: "para"; unit: UnitView }
  | { key: string; kind: "table"; rows: (UnitView | null)[][] };

const inTable = (u: UnitView) => u.locator.table != null && u.locator.row != null && u.locator.col != null &&
  (u.locator.kind === "docx_part" || u.locator.kind === "page_block");

const place = (u: UnitView) => u.locator.kind === "page_block" || u.locator.kind === "picture"
  ? `p${u.locator.page ?? 0}` : `d${u.locator.part ?? "body"}`;

/** Section a unit belongs to, named once where it starts: a page of a PDF, the header or footer of a
 * Word file, text read from a picture. */
function caption(u: UnitView): string {
  if (u.locator.kind === "page_block") return u.locator.page ? `Page ${u.locator.page}` : "";
  if (u.locator.kind === "picture") return u.locator.page ? `Page ${u.locator.page} · text read from a picture` : "Text read from a picture";
  if (u.locator.kind === "docx_part" && (u.locator.part ?? "body") === "body") return MAIN_TEXT;
  return locatorLabel(u.locator);
}

const MAIN_TEXT = "Main text";

/** Paragraphs and tables in the order of the file; a section caption where the section changes. */
export function blocks(units: UnitView[]): Block[] {
  const out: Block[] = [];
  let section = "";
  let table: { key: string; where: string; rows: Map<number, Map<number, UnitView>> } | null = null;
  const close = () => {
    if (!table) return;
    const rowIds = [...table.rows.keys()].sort((a, b) => a - b);
    const width = Math.max(...rowIds.map((r) => Math.max(...table!.rows.get(r)!.keys()) + 1));
    out.push({ key: table.key, kind: "table",
      rows: rowIds.map((r) => Array.from({ length: width }, (_, c) => table!.rows.get(r)!.get(c) ?? null)) });
    table = null;
  };
  for (const u of units) {
    const name = caption(u);
    if (name !== section) {
      close();
      // The main text of a Word file is named only where it follows a header or another part.
      const named = name && !(name === MAIN_TEXT && section === "");
      section = name;
      if (named) out.push({ key: `c-${u.unit_id}`, kind: "caption", text: name });
    }
    if (inTable(u)) {
      const where = `${place(u)}:${u.locator.table}`;
      if (!table || table.where !== where) {
        close();
        table = { key: `t-${u.unit_id}`, where, rows: new Map() };
      }
      const row = table.rows.get(u.locator.row!) ?? new Map<number, UnitView>();
      row.set(u.locator.col!, u);
      table.rows.set(u.locator.row!, row);
      continue;
    }
    close();
    out.push({ key: u.unit_id, kind: "para", unit: u });
  }
  close();
  return out;
}

/** A document laid out as written: the original on the left and the version to share on the right,
 * block by block, with tables as tables. Drawn again only when its units or the picked item change. */
export const DocBlocks = memo(function DocBlocks({ units, selected, onPick }: Side & { units: UnitView[] }) {
  const list = useMemo(() => blocks(units), [units]);
  const own = useOwnSelection(units, selected);
  return (
    <>
      {list.map((b) => {
        if (b.kind === "caption") {
          return (
            <div className="row caption" key={b.key}>
              <div className="cell orig"><span className="marker">{b.text}</span></div>
              <div className="cell red"><span className="marker">{b.text}</span></div>
            </div>
          );
        }
        if (b.kind === "para") {
          return (
            <div className="row" key={b.key}>
              <div className="cell orig"><span className="block"><UnitText u={b.unit} shared={false} selected={own(b.unit)} onPick={onPick} /></span></div>
              <div className="cell red"><span className="block"><UnitText u={b.unit} shared selected={own(b.unit)} onPick={onPick} /></span></div>
            </div>
          );
        }
        const grid = (shared: boolean) => (
          <table className="doc-table">
            <tbody>
              {b.rows.map((cells, r) => (
                <tr key={r}>
                  {cells.map((u, c) => <td key={c}>{u && <UnitText u={u} shared={shared} selected={own(u)} onPick={onPick} />}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
        );
        return (
          <div className="row" key={b.key}>
            <div className="cell orig">{grid(false)}</div>
            <div className="cell red">{grid(true)}</div>
          </div>
        );
      })}
    </>
  );
});

const column = (n: number): string => {
  let s = "";
  for (let i = n + 1; i > 0; i = Math.floor((i - 1) / 26)) s = String.fromCharCode(65 + ((i - 1) % 26)) + s;
  return s;
};

/** One row of a spreadsheet grid. It is drawn again only when its own cells change, or when the
 * picked item comes into the row or leaves it. */
const SheetRow = memo(function SheetRow({ r, cells, shared, selected, onPick }: Side & {
  r: number; cells: (UnitView | undefined)[]; shared: boolean;
}) {
  return (
    <tr>
      <th scope="row">{r + 1}</th>
      {cells.map((u, c) => <td key={c}>{u && <UnitText u={u} shared={shared} selected={selected} onPick={onPick} />}</td>)}
    </tr>
  );
});

/** A spreadsheet as a grid: sheets as tabs, column letters and row numbers, the original grid and
 * the grid to share side by side, scrolled together. Drawn again only when its units or the picked
 * item change, and then only the rows the picked item leaves and comes into. */
export const SheetGrid = memo(function SheetGrid({ units, selected, onPick }: Side & { units: UnitView[] }) {
  const sheets = useMemo(() => {
    const by = new Map<number, UnitView[]>();
    for (const u of units) {
      const sheet = u.locator.kind === "xlsx_cell" ? (u.locator.table ?? 0) : 0;
      by.set(sheet, [...(by.get(sheet) ?? []), u]);
    }
    return [...by.entries()].sort((a, b) => a[0] - b[0]);
  }, [units]);
  const [tab, setTab] = useState(0);
  const current = sheets[Math.min(tab, sheets.length - 1)]?.[1] ?? [];
  const cells = useMemo(() => {
    const map = new Map<string, UnitView>();
    let rows = 0;
    let cols = 0;
    for (const u of current) {
      const r = u.locator.row ?? 0;
      const c = u.locator.col ?? 0;
      map.set(`${r}:${c}`, u);
      rows = Math.max(rows, r + 1);
      cols = Math.max(cols, c + 1);
    }
    const grid = Array.from({ length: rows }, (_, r) => Array.from({ length: cols }, (_, c) => map.get(`${r}:${c}`)));
    return { grid, rows, cols };
  }, [current]);
  const own = useOwnSelection(current, selected);
  const pickedRow = cells.grid.findIndex((row) => row.some((u) => u !== undefined && own(u) !== null));
  const left = useRef<HTMLDivElement>(null);
  const right = useRef<HTMLDivElement>(null);
  const follow = (e: UIEvent<HTMLDivElement>) => {
    const other = e.currentTarget === left.current ? right.current : left.current;
    if (other && other.scrollLeft !== e.currentTarget.scrollLeft) other.scrollLeft = e.currentTarget.scrollLeft;
  };
  const grid = (shared: boolean) => (
    <div className="sheet-scroll" ref={shared ? right : left} onScroll={follow}>
      <table className="sheet">
        <thead>
          <tr>
            <th className="corner" aria-hidden="true" />
            {Array.from({ length: cells.cols }, (_, c) => <th key={c} scope="col">{column(c)}</th>)}
          </tr>
        </thead>
        <tbody>
          {cells.grid.map((row, r) => (
            <SheetRow key={r} r={r} cells={row} shared={shared} selected={r === pickedRow ? selected : null} onPick={onPick} />
          ))}
        </tbody>
      </table>
    </div>
  );
  return (
    <>
      {sheets.length > 1 && (
        <div className="sheet-tabs" role="tablist" aria-label="Sheets">
          {sheets.map(([n], i) => (
            <button key={n} role="tab" aria-selected={i === tab} className={i === tab ? "on" : ""} onClick={() => setTab(i)}>
              Sheet {n + 1}
            </button>
          ))}
        </div>
      )}
      <div className="row sheet-row">
        <div className="cell orig">{grid(false)}</div>
        <div className="cell red">{grid(true)}</div>
      </div>
    </>
  );
});
