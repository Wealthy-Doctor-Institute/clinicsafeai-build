import assert from "node:assert/strict";
import { test } from "node:test";

import { restoredNote } from "./restored.ts";

const saved = (name: string, restored: number, unknown: number) => restoredNote({ name, restored, unknown }, false);

test("a file in which no code was found says that no name was put back", () => {
  const word = saved("restored_2026-12-28_0001.docx", 0, 0);
  assert.match(word ?? "", /^No codes were found in this file, so no names were put back\.$/);
  for (const kind of ["pdf", "png", "jpg", "tiff"]) {
    const page = saved(`restored_2026-12-28_0001.${kind}`, 0, 0) ?? "";
    assert.match(page, /^No codes could be read in this file, so no names were put back\./);
    assert.match(page, /\[PATIENT\]/);
  }
});

test("codes left in a file are counted, and nothing is said when all came back", () => {
  assert.equal(saved("restored_1.pdf", 3, 0), null);
  assert.match(saved("restored_1.pdf", 3, 1) ?? "", /^1 code was not restored and stays as it is: not made on this computer/);
  assert.match(saved("restored_1.pdf", 3, 1) ?? "", /standing for different details in different files\.$/);       // F-19
  assert.match(restoredNote({ name: "a.docx", restored: 0, unknown: 2 }, true) ?? "", /^2 codes were not restored and stay as they are: not made at this clinic/);
});
