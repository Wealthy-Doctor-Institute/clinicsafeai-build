import assert from "node:assert/strict";
import { test } from "node:test";

import { checkCounter, checkGroups, nextToCheck, openPlaces, stepTargets } from "./review_groups.ts";

type Row = { finding_id: string; status: string; group?: string | null; group_size?: number; original: string };

const row = (finding_id: string, original: string, group: string | null, status = "review"): Row =>
  ({ finding_id, original, group, status, group_size: 1 });

const SHEET: Row[] = [
  row("f1", "alicia", "g1"), row("f2", "grace", "g2"), row("f3", "alicia", "g1"),
  row("f4", "Alicia", "g1", "auto"), row("f5", "ortiz", null), row("f6", "alicia", "g1", "kept_by_user"),
  row("f7", "alicia", "g1"),
];

test("items still to check are listed once per group, in reading order, with their places", () => {
  const groups = checkGroups(SHEET);
  assert.deepEqual(groups.map((g) => [g.first.finding_id, g.places.map((p) => p.finding_id)]), [
    ["f1", ["f1", "f3", "f7"]], ["f2", ["f2"]], ["f5", ["f5"]],
  ]);
});

test("the counter says how many values and, when they differ, how many places", () => {
  assert.equal(checkCounter(checkGroups(SHEET)), "3 to check (5 places)");
  assert.equal(checkCounter(checkGroups([row("a", "x", "g1"), row("b", "y", "g2")])), "2 to check");
  assert.equal(checkCounter([]), "Nothing to check");
  const many = Array.from({ length: 140 }, (_, n) => row(`f${n}`, `v${n % 14}`, `g${n % 14}`));
  assert.equal(checkCounter(checkGroups(many)), "14 to check (140 places)");
});

test("a decision on a group item covers its open places, and one place can be decided alone", () => {
  assert.deepEqual(openPlaces(SHEET, "f3").map((p) => p.finding_id), ["f1", "f3", "f7"]);
  assert.deepEqual(openPlaces(SHEET, "f4").map((p) => p.finding_id), ["f1", "f3", "f7"]);
  assert.deepEqual(openPlaces(SHEET, "f5").map((p) => p.finding_id), ["f5"]);
  assert.deepEqual(openPlaces(SHEET, "nope"), []);
});

test("J and K step from group to group: one stop per group, the place picked first", () => {
  assert.deepEqual(stepTargets(SHEET).map((r) => r.finding_id), ["f1", "f2", "f5"]);
  const decided = SHEET.map((r) => ({ ...r, status: "removed_by_user" }));
  assert.deepEqual(stepTargets(decided).map((r) => r.finding_id), ["f1", "f2", "f5"]);
});

test("R2.6 after a decision the next item further on is shown, then the first one left", () => {
  const items = [
    { finding_id: "a", status: "review" }, { finding_id: "b", status: "removed_by_user" },
    { finding_id: "c", status: "auto" }, { finding_id: "d", status: "review" },
  ];
  assert.equal(nextToCheck(items, "b")?.finding_id, "d");
  assert.equal(nextToCheck([...items.slice(0, 3), { finding_id: "d", status: "removed_by_user" }], "d")?.finding_id, "a");
  assert.equal(nextToCheck(items.filter((i) => i.status !== "review"), "b"), undefined);
  assert.equal(nextToCheck(items, "gone")?.finding_id, "a");      // the item is no longer in the file
});
