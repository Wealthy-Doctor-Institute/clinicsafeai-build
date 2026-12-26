import assert from "node:assert/strict";
import { test } from "node:test";

import {
  columnFacts, fitZoom, gridLines, headerRow, letters, linesInView, MAX_COLUMN, measureSheet, MIN_COLUMN, nextZoom, openingZoom, ROW, sheetsOf,
  slotsOf, startsOf, widthOf,
} from "./sheet.ts";
import type { Highlight, UnitView } from "./types.ts";

test("R2.8 every row up to the last value is drawn, an ordinary gap included", () => {
  assert.deepEqual(gridLines([0, 1, 4]), [{ at: 0 }, { at: 1 }, { at: 2 }, { at: 3 }, { at: 4 }]);
});

test("R2.8 a stray value in the last row of a sheet adds two lines, not a million", () => {
  assert.deepEqual(gridLines([1_048_575, 0, 1]), [{ at: 0 }, { at: 1 }, { empty: 1_048_573, from: 2 }, { at: 1_048_575 }]);
});

test("R2.8 an empty sheet has no lines and a value is drawn once", () => {
  assert.deepEqual(gridLines([]), []);
  assert.deepEqual(gridLines([2, 2, 2], 0), [{ empty: 2, from: 0 }, { at: 2 }]);
});

const ten = widthOf(() => 10);       // every character ten pixels wide
const cell = (row: number, column: number, text: string, extra = 0) => ({ row, column, text, extra });

test("a column is as wide as its longest value on either side, so no date or code is cut", () => {
  const { columns, tall } = measureSheet([cell(0, 0, "MRN"), cell(1, 0, "4482913"), cell(1, 0, "[MRN-7K3Q9F]", 10), cell(1, 1, "")], ten);
  assert.ok(columns.get(0)! >= 12 * 10 + 10);
  assert.equal(columns.get(1), MIN_COLUMN);
  assert.equal(tall.size, 0);
});

test("only text longer than the widest column wraps, and its row is expected to be higher", () => {
  const { columns, tall } = measureSheet([cell(0, 0, "x".repeat(90)), cell(1, 0, "two\nlines"), cell(2, 0, "short")], ten);
  assert.equal(columns.get(0), MAX_COLUMN);
  assert.ok(tall.get(0)! > ROW * 2);
  assert.ok(tall.get(1)! > ROW);
  assert.equal(tall.has(2), false);
});

test("each character is measured once", () => {
  let asked = 0;
  const width = widthOf(() => { asked += 1; return 5; });
  assert.equal(width("aabba"), 25);
  assert.equal(width("abab"), 20);
  assert.equal(asked, 2);
});

test("the lines drawn cover the view with room on both sides, and never the whole sheet", () => {
  const starts = startsOf(Array.from({ length: 1500 }, (_, i) => (i === 700 ? 66 : ROW)));
  assert.equal(starts.length, 1501);
  for (const top of [0, 500, 20_000, 41_000]) {
    const [first, last] = linesInView(starts, top, 760);
    assert.ok(starts[first] <= Math.max(0, top - 200), `above ${top}`);
    assert.ok(starts[last] >= Math.min(starts[1500], top + 760 + 200), `below ${top}`);
    assert.ok(last - first < 80, `few lines at ${top}`);
  }
  assert.deepEqual(linesInView(startsOf([]), 0, 760), [0, 0]);
  assert.deepEqual(linesInView(startsOf([ROW, ROW, ROW]), 0, 760), [0, 3]);
});

// -- D-63: the sheets of a workbook and its columns ------------------------------------------------------

const unit = (table: number, row: number, col: number, original: string, redacted = original, status?: Highlight["status"], category = "PATIENT"): UnitView => {
  const marks: Highlight[] = status ? [{ finding_id: `${table}.${row}.${col}`, start: 0, end: original.length, category, status }] : [];
  return { unit_id: `u${table}.${row}.${col}`, locator: { kind: "xlsx_cell", table, row, col }, hidden: false, original, redacted,
    highlights_original: marks, highlights_redacted: marks };
};
const sheetName = (text: string): UnitView => ({ unit_id: `n${text}`, locator: { kind: "metadata", field: "sheet_name" }, hidden: true, original: text, redacted: "",
  highlights_original: [], highlights_redacted: [] });

test("D-63 a sheet has the name on its tab, and keeps its own when a sheet before it is empty", () => {
  const sheets = sheetsOf([sheetName("Claims"), sheetName("Empty"), sheetName("Denials"), unit(2, 0, 0, "payer"), unit(0, 0, 0, "claim")]);
  assert.deepEqual(sheets.map((s) => [s.number, s.name, s.sharedName]), [[0, "Claims", "Sheet1"], [2, "Denials", "Sheet3"]]);
});

test("D-63 a file without sheet names still has a name for each sheet", () => {
  assert.equal(sheetsOf([unit(0, 0, 0, "a")])[0].name, "Sheet 1");
});

test("D-63 the row with the column names is found under a title", () => {
  assert.equal(headerRow([[0, 14], [1, 14], [2, 13]]), 0);
  assert.equal(headerRow([[0, 1], [2, 14], [3, 14]]), 2);
  assert.equal(headerRow([[0, 1], [1, 1]]), null);                  // one column has no names to keep in view
  assert.equal(headerRow([]), null);
});

test("D-63 the list of columns says what is replaced, what is still to check and what is shared as written", () => {
  const facts = columnFacts([unit(0, 0, 0, "patient"), unit(0, 0, 1, "status"), unit(0, 1, 0, "Nora Voss", "[PATIENT-7K3Q9F]", "auto"), unit(0, 1, 1, "Paid"),
    unit(0, 2, 0, "grace", "[PERSON]", "review", "PERSON"), unit(0, 2, 2, "Bell", "Bell", "kept_by_user")], 0);
  assert.deepEqual(facts, [
    { column: 0, name: "patient", open: 1, changed: true, replaced: [["name", 1]] },
    { column: 1, name: "status", open: 0, changed: false, replaced: [] },
    { column: 2, name: "", open: 0, changed: true, replaced: [] },   // the reviewer's own decision stays in view
  ]);
});

test("D-63 in one grid only a changed column has two places", () => {
  const changed = new Set([1]);
  assert.deepEqual(slotsOf([0, 1, 2], changed, "together", false).map((s) => ["at" in s.line && s.line.at, s.side]),
    [[0, "once"], [1, "orig"], [1, "red"], [2, "once"]]);
  assert.deepEqual(slotsOf([0, 1, 2], changed, "both", false).map((s) => s.side), ["once", "once", "once"]);
  assert.deepEqual(slotsOf([0, 1, 2], changed, "together", true).map((s) => s.side), ["orig", "red"]);
});

test("D-63 letters, zoom steps and the zoom that shows every column", () => {
  assert.deepEqual([0, 25, 26, 701, 702].map(letters), ["A", "Z", "AA", "ZZ", "AAA"]);
  assert.equal(nextZoom(1, 1), 1.1);
  assert.equal(nextZoom(0.87, -1), 0.8);
  assert.equal(nextZoom(2, 1), 2);
  assert.equal(fitZoom(2000, 1500), 0.75);
  assert.equal(fitZoom(500, 1500), 1);                              // a small sheet is not blown up
  assert.equal(fitZoom(9000, 900), 0.5);                            // and a huge one stays readable
  assert.equal(openingZoom(1100, 1000), 0.9);
  assert.equal(openingZoom(3000, 1000), 1);
});
