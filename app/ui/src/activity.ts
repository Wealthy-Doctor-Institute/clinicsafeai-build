// The band over the history (D-63): what was found on each day, from the metadata of the tasks.
import { type Family, familyCounts } from "./labels.ts";
import type { HistoryRecord } from "./types.ts";

export interface Day {
  /** Midnight of the day, on this computer's clock. */
  at: Date;
  files: number;
  found: number;
  counts: [Family, number][];
}

const DAYS = 30;
const midnight = (at: Date) => new Date(at.getFullYear(), at.getMonth(), at.getDate());
const keyOf = (at: Date) => `${at.getFullYear()}-${at.getMonth()}-${at.getDate()}`;

/**
 * The last days up to today, with what was found on each.
 *
 * Args:
 *   records: The tasks of the history.
 *   now: The time to count from.
 *   days: How many days to show at most; fewer when the history starts later.
 *
 * Returns:
 *   One entry a day, oldest first, the days without a file included. Empty for a history that covers
 *   fewer than three days: a band of one bar says nothing.
 */
export function daysOf(records: readonly HistoryRecord[], now: Date, days: number = DAYS): Day[] {
  const by = new Map<string, HistoryRecord[]>();
  for (const r of records) {
    const key = keyOf(new Date(r.created_at));
    by.set(key, [...(by.get(key) ?? []), r]);
  }
  const out: Day[] = [];
  for (let back = days - 1; back >= 0; back--) {
    const at = midnight(now);
    at.setDate(at.getDate() - back);
    const mine = by.get(keyOf(at)) ?? [];
    if (!mine.length && !out.length) continue;                    // starts at the first day with a file
    const sum: Record<string, number> = {};
    for (const r of mine) for (const [c, n] of Object.entries(r.by_category)) sum[c] = (sum[c] ?? 0) + n;
    out.push({ at, files: mine.length, found: mine.reduce((n, r) => n + r.entities, 0), counts: familyCounts(sum) });
  }
  return out.length >= 3 ? out : [];
}
