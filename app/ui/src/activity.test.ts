import assert from "node:assert/strict";
import { test } from "node:test";

import { barsOf, daysOf, figuresOf, ticksOf, typesOf } from "./activity.ts";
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

// -- the dashboard (D-64) ------------------------------------------------------------------------
const checked = (day: number, more: Partial<HistoryRecord> = {}): HistoryRecord => ({ ...task(day, { PATIENT: 3, DATE: 2 }), kept: 0, removed: 0, added: 0,
  downloads: 0, ...more });

test("D-64 a range shows every day of it, also the days without a file", () => {
  const week = barsOf([checked(26, { downloads: 2 }), checked(26), checked(22)], NOW, 7);
  assert.equal(week.step, "day");
  assert.deepEqual(week.bars.map((b) => [b.from.getDate(), b.files, b.downloaded]), [[20, 0, 0], [21, 0, 0], [22, 1, 0], [23, 0, 0], [24, 0, 0], [25, 0, 0], [26, 2, 1]]);
  assert.equal(barsOf([], NOW, 30).bars.length, 30);
  // A file that waits for the reviewer is counted apart, unless it was downloaded already (D-67).
  const waiting = barsOf([checked(26, { downloads: 2 }), checked(26), checked(22)], NOW, 7, () => true).bars;
  assert.deepEqual(waiting.map((b) => b.waiting), [0, 0, 1, 0, 0, 0, 1]);
});

test("D-64 a long history is shown by the week, and every file is in one of the bars", () => {
  const records = Array.from({ length: 90 }, (_, i) => ({ ...checked(26), created_at: new Date(2026, 11, 26 - i, 12).toISOString() }));
  const { step, bars } = barsOf(records, NOW, "all");
  assert.equal(step, "week");
  assert.equal(bars.reduce((n, b) => n + b.files, 0), 90);
  assert.equal(bars.at(-1)?.to.getDate(), 26);
});

test("D-64 the figures: what was shown as written is not counted as hidden", () => {
  const records = [checked(26, { kept: 1, removed: 2, downloads: 3 }), checked(25, { added: 1 }), checked(1, { kept: 5 })];
  const sums = figuresOf(records, [{ day: "2026-12-26", answers: 2, codes: 9 }, { day: "2026-12-02", answers: 7, codes: 70 }], NOW, 7);
  assert.deepEqual(sums, { files: 2, downloaded: 1, hidden: 9, shownByYou: 1, hiddenByYou: 3, answers: 2, codes: 9 });
});

test("D-64 the types, most found first, the rare ones together", () => {
  const { top, rest } = typesOf([{ ...checked(26), by_category: { PATIENT: 5, DATE: 9, MRN: 1, PHONE: 2 } }, { ...checked(26), by_category: { PATIENT: 5 } }], 2);
  assert.deepEqual(top, [["PATIENT", 10], ["DATE", 9]]);
  assert.equal(rest, 3);
});

test("D-64 the scale of the bars ends on a round number at or over the highest", () => {
  assert.deepEqual(ticksOf(0), [0, 1]);
  assert.deepEqual(ticksOf(1), [0, 1]);
  assert.deepEqual(ticksOf(3), [0, 1, 2, 3]);
  assert.deepEqual(ticksOf(14), [0, 5, 10, 15]);
  assert.deepEqual(ticksOf(41), [0, 20, 40, 60]);
  for (let n = 1; n < 3000; n += 7) {
    const ticks = ticksOf(n);
    assert.ok(ticks.at(-1)! >= n && ticks.length <= 5 && ticks.every((t) => Number.isInteger(t)), String(n));
  }
});
