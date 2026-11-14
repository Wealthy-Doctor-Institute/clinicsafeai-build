import assert from "node:assert/strict";
import { test } from "node:test";

import { segment, sliceCodePoints, trimSelection, utf16ToCodePoints } from "./text.ts";

const mark = (start: number, end: number, id = "f") => ({ start, end, id });

test("segments follow code points, not UTF-16 units", () => {
  const text = "😀 Mary Johnson seen"; // the emoji is two UTF-16 units, one code point
  const segs = segment(text, [mark(2, 14)]);
  assert.deepEqual(segs.map((s) => s.text), ["😀 ", "Mary Johnson", " seen"]);
  assert.equal(segs[1].start, 2);
});

test("overlapping marks: the earlier, longer one wins", () => {
  const segs = segment("Patient Mary Johnson", [mark(8, 12, "a"), mark(8, 20, "b"), mark(13, 20, "c")]);
  assert.deepEqual(segs.map((s) => s.mark?.id ?? "-"), ["-", "b"]);
});

test("marks past the end are clipped and empty marks ignored", () => {
  const segs = segment("abc", [mark(1, 9), mark(2, 2)]);
  assert.deepEqual(segs.map((s) => s.text), ["a", "bc"]);
});

test("DOM selection offsets convert from UTF-16 to code points", () => {
  assert.equal(utf16ToCodePoints("😀😀ab", 4), 2);
  assert.equal(utf16ToCodePoints("José", 4), 4);
});

test("selections are trimmed of spaces and punctuation", () => {
  const text = "Seen by (Dr. Okafor), today";
  const [s, e] = trimSelection(text, 8, 21);
  assert.equal(sliceCodePoints(text, s, e), "Dr. Okafor");
});
