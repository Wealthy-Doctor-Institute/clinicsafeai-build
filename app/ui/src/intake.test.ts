import assert from "node:assert/strict";
import { test } from "node:test";

import { canBeRead, takeFiles } from "./intake.ts";

test("R2.1 files over the limit are counted, never dropped without a word", () => {
  const files = Array.from({ length: 60 }, (_, n) => `n${n}.txt`);
  const { taken, left } = takeFiles(files);
  assert.equal(taken.length, 50);
  assert.equal(taken[49], "n49.txt");
  assert.equal(left, 10);
  assert.deepEqual(takeFiles(["a"]), { taken: ["a"], left: 0 });
});

test("R2.1 a file that is not on the computer now is told apart from an app that has stopped", async () => {
  assert.equal(await canBeRead(new Blob(["Patient: Maria Gonzalez"])), true);
  assert.equal(await canBeRead(new Blob([])), true);                       // an empty file is said by the check itself
  const inTheCloud = { slice: () => ({ arrayBuffer: () => Promise.reject(new DOMException("x", "NotReadableError")) }) };
  assert.equal(await canBeRead(inTheCloud as unknown as Blob), false);
});
