import assert from "node:assert/strict";
import { test } from "node:test";
import { inText } from "./screens/review/selection.ts";

// Just enough of a page: elements with children, and texts.
const text = (words: string) => ({ nodeType: 3, textContent: words, childNodes: [], firstChild: null, lastChild: null }) as unknown as Node;
const element = (...children: Node[]) =>
  ({ nodeType: 1, childNodes: children, firstChild: children[0] ?? null, lastChild: children.at(-1) ?? null }) as unknown as Node;

test("F-44: a selection that ends on an element reaches to the end of the text before it", () => {
  const [name, mark, rest] = [text("Maria "), text("Gonzalez"), text(" today")];
  const line = element(name, element(mark), rest);
  assert.deepEqual(inText(line, 2), [mark, 8]);                       // it counted as the start of the line before
  assert.deepEqual(inText(line, 3), [rest, 6]);
  assert.deepEqual(inText(line, 0), [name, 0]);
  assert.deepEqual(inText(rest, 4), [rest, 4]);
  const empty = element();
  assert.deepEqual(inText(empty, 0), [empty, 0]);
});
