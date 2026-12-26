import assert from "node:assert/strict";
import { test } from "node:test";

import { family, replacementCounts } from "./labels.ts";

test("only visible, changed text counts as replaced, and organizations have their own group", () => {
  const item = { category: "CITY", status: "auto" as const, original: "Brighton", replacement: "[CITY]", hidden: false };
  assert.deepEqual(replacementCounts([
    item,
    { ...item, category: "ORGANIZATION", replacement: "[ORGANIZATION]" },
    { ...item, category: "URL", hidden: true },
    { ...item, category: "STATE", original: "ON", replacement: "ON" },
    { ...item, replacement: "" },
    { ...item, status: "review" },
    { ...item, status: "kept_by_user" },
    { ...item, category: "WORDING" },
  ]), [["place", 1], ["organization", 1]]);
  assert.equal(family("ID"), "other");
  assert.equal(family("LICENSE"), "id");
});
