import { memo, useMemo } from "react";

import { locatorLabel } from "../labels.ts";
import type { UnitView } from "../types.ts";
import { Marked } from "./Marked.tsx";

/** Shown in place of a part the checks could not finish on: nothing of it is shared (fail closed). */
const UNCHECKED = "This part couldn't be checked, so it is hidden.";

/** A part with text whose shared version is empty: the engine withheld it after a checking error. */
function unchecked(u: { original: string; redacted: string; hidden?: boolean }): boolean {
  return u.original.trim() !== "" && u.redacted === "";
}

export interface Side {
  selected: string | null;
  onPick: (findingId: string) => void;
}

/** The picked item, for the one unit that holds it, and null for every other unit. With UnitText
 * memoised, picking an item draws the unit it leaves and the unit it comes into, not every unit of
 * the file. */
export function useOwnSelection(units: UnitView[], selected: string | null): (u: UnitView) => string | null {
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
  return locatorLabel(u.locator);              // empty for the main text of a Word file, which needs no name
}

/** Paragraphs and tables in the order of the file, and a caption where another section starts. The main
 * text has none: it is only set apart from the part before it. */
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
      section = name;
      if (name || out.length > 0) out.push({ key: `c-${u.unit_id}`, kind: "caption", text: name });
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
    <div className="papers">
      {list.map((b) => {
        if (b.kind === "caption") {
          return (
            <div className="row caption" key={b.key}>
              <div className="cell orig">{b.text && <span className="marker">{b.text}</span>}</div>
              <div className="cell red" />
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
    </div>
  );
});
