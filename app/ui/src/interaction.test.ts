import assert from "node:assert/strict";
import { test } from "node:test";

import {
  canonicalCode, clampToPage, CLICK_SLOP_PX, firstFocusable, isDrawnArea, rovingIndex, scrollPlaces, slippedClick,
  type Focusable,
} from "./interaction.ts";

test("a press that slips a few pixels is a click; no slip, or a real drag, is not", () => {
  const down = { x: 100, y: 50 };
  assert.equal(slippedClick(down, { x: 103, y: 51 }), true);
  assert.equal(slippedClick(down, { x: 100, y: 50 }), false, "no slip: an ordinary click");
  assert.equal(slippedClick(down, { x: 100 + CLICK_SLOP_PX, y: 50 }), false, "a drag");
  assert.equal(slippedClick(down, { x: 140, y: 50 }), false, "a drag over several words");
  assert.equal(slippedClick(null, { x: 1, y: 1 }), false, "no press seen (a selection made by script)");
});

test("a box drawn past the edge of the page stops at the edge, corners in order", () => {
  assert.deepEqual(clampToPage([500, 700, -20, 900], 612, 792), [0, 700, 500, 792]);
  assert.deepEqual(clampToPage([10, 20, 30, 40], 612, 792), [10, 20, 30, 40]);
  assert.deepEqual(clampToPage([700, 10, 800, 20], 612, 792), [612, 10, 612, 20], "wholly off the page: no width");
});

test("a covered area needs its page units and must be bigger than a click on screen", () => {
  // A scanned page 2550 units wide shown 520 pixels wide: one pixel is about 4.9 units.
  const scan = 520 / 2550;
  assert.equal(isDrawnArea([100, 100, 112, 110], 4, scan, scan), false, "a 2-pixel slip is a click");
  assert.equal(isDrawnArea([100, 100, 300, 160], 4, scan, scan), true, "a real drag");
  // A typed PDF page, 612 points shown 520 pixels wide.
  const pdf = 520 / 612;
  assert.equal(isDrawnArea([100, 100, 103, 160], 4, pdf, pdf), false, "under the engine's four units");
  assert.equal(isDrawnArea([100, 100, 240, 105], 4, pdf, pdf), true, "a thin strip over one line is an area");
});

test("arrow keys move the focus inside a group, wrapping; Home and End go to the ends", () => {
  assert.equal(rovingIndex("ArrowRight", 0, 2), 1);
  assert.equal(rovingIndex("ArrowRight", 1, 2), 0, "wraps");
  assert.equal(rovingIndex("ArrowLeft", 0, 3), 2, "wraps backwards");
  assert.equal(rovingIndex("ArrowDown", 1, 3), 2);
  assert.equal(rovingIndex("Home", 2, 3), 0);
  assert.equal(rovingIndex("End", 0, 3), 2);
  assert.equal(rovingIndex("Enter", 0, 3), null);
  assert.equal(rovingIndex("ArrowRight", 0, 0), null, "an empty group");
  assert.equal(rovingIndex("ArrowDown", -1, 4), 0, "from nowhere, down starts at the top");
  assert.equal(rovingIndex("ArrowUp", -1, 4), 3, "from nowhere, up starts at the bottom");
});

test("a group answers only the arrows of its direction, and a list can stop at its ends", () => {
  assert.equal(rovingIndex("ArrowDown", 0, 2, { orientation: "horizontal" }), null);
  assert.equal(rovingIndex("ArrowRight", 0, 2, { orientation: "vertical" }), null);
  assert.equal(rovingIndex("ArrowDown", 4, 5, { orientation: "vertical", wrap: false }), 4, "stops at the last row");
  assert.equal(rovingIndex("ArrowUp", 0, 5, { orientation: "vertical", wrap: false }), 0, "stops at the first row");
  assert.equal(rovingIndex("Home", 3, 5, { ends: false }), null, "radio buttons do not answer Home");
});

test("a typed code is read as the code when only case, spacing or a look-alike letter differs", () => {
  assert.equal(canonicalCode("[PATIENT-7K3Q9F]"), "[PATIENT-7K3Q9F]");
  assert.equal(canonicalCode("  [patient-7k3q9f] "), "[PATIENT-7K3Q9F]");
  assert.equal(canonicalCode("[ PATIENT - 7K3Q9F ]"), "[PATIENT-7K3Q9F]");
  assert.equal(canonicalCode("[PATIENT-7K3O9I]"), "[PATIENT-7K3091]", "O and I are read as 0 and 1");
  assert.equal(canonicalCode("[PATIENT-7K3Q9L]"), "[PATIENT-7K3Q91]", "L is read as 1");
});

test("nothing is guessed: a piece that is not one whole code is not a code", () => {
  assert.equal(canonicalCode("PATIENT-7K3Q9F"), null, "no brackets");
  assert.equal(canonicalCode("[PATIENT-7K3Q9]"), null, "a character short");
  assert.equal(canonicalCode("[PATIENT-7K3Q9FF]"), null, "a character too many");
  assert.equal(canonicalCode("[PATIENT-7K3Q9U]"), null, "U is in no code");
  assert.equal(canonicalCode("[PATIENT-7K3Q9F] [MRN-Z957CC]"), null, "two codes");
  assert.equal(canonicalCode(""), null);
});

/** A stand-in for a button: on the page or not, disabled or not, shown or not. */
function control(name: string, { on = true, disabled = false, shown = true } = {}) {
  const focused: string[] = [];
  const c: Focusable & { name: string; focused: string[] } = {
    name, focused, isConnected: on, disabled,
    getClientRects: () => ({ length: shown ? 1 : 0 }),
    focus: () => { focused.push(name); },
  };
  return c;
}

test("the focus goes back to the first control that can take it", () => {
  const removed = control("removed", { on: false });
  const off = control("off", { disabled: true });
  const hidden = control("hidden", { shown: false });
  const next = control("next");
  assert.equal(firstFocusable([null, removed, off, hidden, next])?.name, "next");
  assert.equal(firstFocusable([undefined, removed, off]), null, "none can take it");
  assert.equal(firstFocusable([]), null);
});

test("scroll places are numbers per file and view, with the oldest dropped past the limit", () => {
  const places = scrollPlaces(2);
  places.set("a:text", 120.6);
  places.set("b:text", -5);
  assert.equal(places.get("a:text"), 121);
  assert.equal(places.get("b:text"), 0);
  places.set("a:text", 300);            // used again: now the newest
  places.set("c:pages", 40);
  assert.equal(places.size, 2);
  assert.equal(places.get("b:text"), undefined, "the oldest place was dropped");
  assert.equal(places.get("a:text"), 300);
  places.clear();
  assert.equal(places.size, 0);
});
