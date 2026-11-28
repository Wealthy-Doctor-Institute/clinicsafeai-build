import assert from "node:assert/strict";
import { test } from "node:test";

import { copyText } from "./clipboard.ts";

function fakeDocument(works: boolean) {
  const seen = { value: "", removed: false, appended: false };
  const area = {
    value: "", style: {} as Record<string, string>,
    setAttribute() {}, select() {}, remove() { seen.removed = true; },
  };
  const doc = {
    createElement: () => area,
    execCommand: (command: string) => { seen.value = area.value; return works && command === "copy"; },
    body: { appendChild: () => { seen.appended = true; return area; } },
  };
  return { doc: doc as never, seen };
}

test("the clipboard of the browser or web view is used when it is there", async () => {
  let written = "";
  const nav = { clipboard: { writeText: async (text: string) => { written = text; } } };
  assert.equal(await copyText("[PATIENT-ABC123] seen today", nav, undefined), true);
  assert.equal(written, "[PATIENT-ABC123] seen today");
});

test("without it, or when it refuses, the older copy command is used and the text is taken out of the page", async () => {
  for (const nav of [undefined, {}, { clipboard: { writeText: async () => { throw new Error("NotAllowedError"); } } }]) {
    const { doc, seen } = fakeDocument(true);
    assert.equal(await copyText("checked text", nav, doc), true);
    assert.deepEqual(seen, { value: "checked text", removed: true, appended: true });
  }
});

test("when nothing can copy, the answer is false", async () => {
  const { doc, seen } = fakeDocument(false);
  assert.equal(await copyText("checked text", {}, doc), false);
  assert.equal(seen.removed, true);
  assert.equal(await copyText("checked text", {}, undefined), false);
});
