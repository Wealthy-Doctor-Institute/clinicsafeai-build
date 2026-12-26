import assert from "node:assert/strict";
import { test } from "node:test";

import { itemsOf, replacedValues, sharedToOriginal, staysVisible } from "./screens/review/model.ts";
import type { Highlight, UnitView } from "./types.ts";

const at = (finding_id: string, start: number, end: number, status: Highlight["status"] = "auto", category = "PATIENT"): Highlight =>
  ({ finding_id, start, end, status, category });
// "Seen with Mary Johnson today" is shared as "Seen with [PATIENT-7K3Q9F] today".
const unit: UnitView = {
  unit_id: "u1", locator: { kind: "text" }, hidden: false,
  original: "Seen with Mary Johnson today", redacted: "Seen with [PATIENT-7K3Q9F] today",
  highlights_original: [at("a", 10, 22)], highlights_redacted: [at("a", 10, 26)],
};

test("D-46: a selection in the version to share is found in the original", () => {
  assert.deepEqual(sharedToOriginal(unit, 0, 4), [0, 4]);               // before the code
  assert.deepEqual(sharedToOriginal(unit, 27, 32), [23, 28]);           // after it: "today"
  assert.deepEqual(sharedToOriginal(unit, 15, 32), [10, 28]);           // a code cut by the selection is taken whole
  assert.deepEqual(sharedToOriginal(unit, 5, 12), [5, 22]);
});

test("an item has its text on both sides", () => {
  const [item] = itemsOf([unit]);
  assert.equal(item.original, "Mary Johnson");
  assert.equal(item.replacement, "[PATIENT-7K3Q9F]");
  assert.equal(staysVisible(item), false);
});

test("a type that leaves the value visible is told from a value the reviewer kept", () => {
  const same: UnitView = { ...unit, original: "Age 47", redacted: "Age 47",
    highlights_original: [at("b", 4, 6, "auto", "AGE")], highlights_redacted: [at("b", 4, 6, "auto", "AGE")] };
  assert.equal(staysVisible(itemsOf([same])[0]), true);
  const kept = { ...same, highlights_original: [at("b", 4, 6, "kept_by_user", "AGE")] };
  assert.equal(staysVisible(itemsOf([kept])[0]), false);
});

test("D-63 a replaced value is listed once with every place it stands", () => {
  const again: UnitView = { ...unit, unit_id: "u2", highlights_original: [at("b", 10, 22)], highlights_redacted: [at("b", 10, 26)] };
  const open: UnitView = { ...unit, unit_id: "u3", highlights_original: [at("c", 10, 22, "review")], highlights_redacted: [at("c", 10, 26, "review")] };
  assert.deepEqual([...replacedValues(itemsOf([unit, again, open]))], [["name", [
    { key: "[PATIENT-7K3Q9F]\nMary Johnson", original: "Mary Johnson", replacement: "[PATIENT-7K3Q9F]", places: ["a", "b"] }]]]);
});
