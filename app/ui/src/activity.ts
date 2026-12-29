// What the screens count from the metadata of the tasks: the band over the history (D-63) and the dashboard (D-64).
import { type Family, familyCounts } from "./labels.ts";
import type { HistoryRecord, RestoredDay } from "./types.ts";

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

// -- the dashboard (D-64): sums over the same metadata ---------------------------------------------
export type Range = 7 | 30 | "all";

export interface Bar {
  /** First and last day the bar stands for; the same for one day. */
  from: Date;
  to: Date;
  files: number;
  /** Of these files, the ones with at least one download. */
  downloaded: number;
  /** Of the others, the ones that wait for a decision now. */
  waiting: number;
  hidden: number;
}

export interface Figures {
  files: number;
  downloaded: number;
  hidden: number;
  shownByYou: number;
  hiddenByYou: number;
  /** AI answers with their names put back, and the codes in them. */
  answers: number;
  codes: number;
}

const WEEKS_FROM = 45;                                           // days: more bars than that are too thin to point at
const daysBefore = (at: Date, days: number) => new Date(at.getFullYear(), at.getMonth(), at.getDate() - days);
/** What the shared versions do not show: everything found but what the reviewer showed as written. */
const hiddenIn = (r: HistoryRecord) => r.entities - r.kept;

/** The first day of a range that ends today; for "all", the day of the oldest file. */
function firstDay(records: readonly HistoryRecord[], now: Date, range: Range): Date {
  if (range !== "all") return daysBefore(now, range - 1);
  const first = Math.min(now.getTime(), ...records.map((r) => new Date(r.created_at).getTime()));
  const at = midnight(new Date(first));
  const least = daysBefore(now, 6);                              // a history of one day still has a week around it
  return at < least ? at : least;
}

export const inRange = (records: readonly HistoryRecord[], now: Date, range: Range) => {
  const first = firstDay(records, now, range);
  return records.filter((r) => new Date(r.created_at) >= first);
};

/** One bar a day, or a week when the range is long; the last one ends today. `waits`: the file is open and has
 * something left to check. */
export function barsOf(records: readonly HistoryRecord[], now: Date, range: Range, waits: (r: HistoryRecord) => boolean = () => false): { step: "day" | "week"; bars: Bar[] } {
  const first = firstDay(records, now, range);
  const days = Math.round((midnight(now).getTime() - first.getTime()) / 86_400_000) + 1;
  const wide = days > WEEKS_FROM ? 7 : 1;
  const bars: Bar[] = [];
  for (let back = Math.ceil(days / wide) - 1; back >= 0; back--) {
    const to = daysBefore(now, back * wide);
    bars.push({ from: daysBefore(to, wide - 1), to, files: 0, downloaded: 0, waiting: 0, hidden: 0 });
  }
  for (const r of inRange(records, now, range)) {
    const day = midnight(new Date(r.created_at));
    const bar = bars.find((b) => day >= b.from && day <= b.to);
    if (!bar) continue;                                          // a clock that was set forward: not in the future's bar
    bar.files += 1;
    if (r.downloads > 0) bar.downloaded += 1;
    else if (waits(r)) bar.waiting += 1;
    bar.hidden += hiddenIn(r);
  }
  return { step: wide === 1 ? "day" : "week", bars };
}

export function figuresOf(records: readonly HistoryRecord[], restored: readonly RestoredDay[], now: Date, range: Range): Figures {
  const mine = inRange(records, now, range);
  const first = firstDay(records, now, range);
  const sum = (of: (r: HistoryRecord) => number) => mine.reduce((n, r) => n + of(r), 0);
  const days = restored.filter((d) => range === "all" || new Date(`${d.day}T00:00:00`) >= first);
  return {
    files: mine.length, downloaded: sum((r) => (r.downloads > 0 ? 1 : 0)), hidden: sum(hiddenIn),
    shownByYou: sum((r) => r.kept), hiddenByYou: sum((r) => r.removed + r.added),
    answers: days.reduce((n, d) => n + d.answers, 0), codes: days.reduce((n, d) => n + d.codes, 0),
  };
}

/** What was found, by type, most first; what is over `most` rows is one number. */
export function typesOf(records: readonly HistoryRecord[], most: number): { top: [category: string, n: number][]; rest: number } {
  const sums = new Map<string, number>();
  for (const r of records) for (const [c, n] of Object.entries(r.by_category)) if (n > 0) sums.set(c, (sums.get(c) ?? 0) + n);
  const all = [...sums].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  return { top: all.slice(0, most), rest: all.slice(most).reduce((n, [, m]) => n + m, 0) };
}

/** Whole, round numbers for a scale from 0 to at least `highest`: two to five of them. */
export function ticksOf(highest: number): number[] {
  const top = Math.max(1, highest);
  for (let ten = 1; ; ten *= 10) {
    for (const step of [1, 2, 5].map((n) => n * ten)) {
      const count = Math.ceil(top / step);
      if (count <= 3) return Array.from({ length: count + 1 }, (_, i) => i * step);
    }
  }
}
