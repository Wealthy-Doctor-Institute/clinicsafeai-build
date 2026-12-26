import assert from "node:assert/strict";
import { test } from "node:test";

import { findIn, pattern } from "./find.ts";
import type { UnitView } from "./types.ts";

const unit = (unit_id: string, original: string, redacted = original): UnitView =>
  ({ unit_id, locator: { kind: "text" }, hidden: false, original, redacted, highlights_original: [], highlights_redacted: [] });
const FILE = [unit("a", "Nora Voss, claim (12)"), unit("b", "Paid"), unit("c", "nora  voss", "[PATIENT-7K3Q9F]")];

test("D-63 Find ignores case and extra spaces and keeps the order of the file", () => {
  assert.deepEqual(findIn(FILE, "nora voss").map((h) => h.unitId), ["a", "c"]);
});

test("D-63 Find also finds a code, in the version to share", () => {
  assert.deepEqual(findIn(FILE, "7k3q9f"), [{ unitId: "c", shared: true }]);
});

test("D-63 signs are looked for as they are written, and nothing is found for nothing", () => {
  assert.deepEqual(findIn(FILE, "(12)").map((h) => h.unitId), ["a"]);
  assert.deepEqual(findIn(FILE, "   "), []);
  assert.equal(pattern(""), null);
});
