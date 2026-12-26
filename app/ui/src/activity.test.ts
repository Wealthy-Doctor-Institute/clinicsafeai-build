import assert from "node:assert/strict";
import { test } from "node:test";

import { daysOf } from "./activity.ts";
import type { HistoryRecord } from "./types.ts";

const NOW = new Date(2026, 11, 26, 14, 0);
const task = (day: number, by_category: Record<string, number>): HistoryRecord => ({
  created_at: new Date(2026, 11, day, 9, 30).toISOString(), by_category, entities: Object.values(by_category).reduce((a, b) => a + b, 0),
} as HistoryRecord);

test("D-63 the band starts at the first day with a file and leaves no day out", () => {
  const days = daysOf([task(22, { PATIENT: 2, DATE: 1 }), task(26, { MRN: 4 }), task(22, { DOCTOR: 1 })], NOW);
  assert.deepEqual(days.map((d) => [d.at.getDate(), d.files, d.found]), [[22, 2, 4], [23, 0, 0], [24, 0, 0], [25, 0, 0], [26, 1, 4]]);
  assert.deepEqual(days[0].counts, [["name", 3], ["date", 1]]);
});

test("D-63 a history of one or two days has no band", () => {
  assert.deepEqual(daysOf([task(25, { PATIENT: 1 }), task(26, { PATIENT: 1 })], NOW), []);
  assert.deepEqual(daysOf([], NOW), []);
});
