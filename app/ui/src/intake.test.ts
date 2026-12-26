import assert from "node:assert/strict";
import { test } from "node:test";

import { takeFiles } from "./intake.ts";

test("R2.1 files over the limit are counted, never dropped without a word", () => {
  const files = Array.from({ length: 60 }, (_, n) => `n${n}.txt`);
  const { taken, left } = takeFiles(files);
  assert.equal(taken.length, 50);
  assert.equal(taken[49], "n49.txt");
  assert.equal(left, 10);
  assert.deepEqual(takeFiles(["a"]), { taken: ["a"], left: 0 });
});
