// Items still to check, one row per value (contract 0.12.0, D-53). The engine gives items of the same
// type and value one group; one decision covers the group's open places.

/** What these functions read from an item of the review screen. */
export interface GroupedItem {
  finding_id: string;
  status: string;
  group?: string | null;
}

/** A value still to check: the place shown first and every open place of it. */
export interface CheckGroup<T extends GroupedItem> {
  key: string;
  first: T;
  places: T[];
}

const keyOf = (item: GroupedItem) => item.group ?? `one:${item.finding_id}`;

/**
 * Items still to check, one entry per group, in reading order.
 *
 * Args:
 *   items: Every item of the file, in reading order.
 *
 * Returns:
 *   One entry per group with an item still to check; an item in no group is a group of its own.
 */
export function checkGroups<T extends GroupedItem>(items: T[]): CheckGroup<T>[] {
  const groups = new Map<string, CheckGroup<T>>();
  for (const item of items) {
    if (item.status !== "review") continue;
    const key = keyOf(item);
    const found = groups.get(key);
    if (found) found.places.push(item);
    else groups.set(key, { key, first: item, places: [item] });
  }
  return [...groups.values()];
}

/**
 * The counter of the summary card, in words.
 *
 * Args:
 *   groups: As `checkGroups` gives them.
 *
 * Returns:
 *   "14 to check (140 places)", "2 to check", or "Nothing to check".
 */
export function checkCounter<T extends GroupedItem>(groups: CheckGroup<T>[]): string {
  if (groups.length === 0) return "Nothing to check";
  const places = groups.reduce((n, g) => n + g.places.length, 0);
  return places === groups.length ? `${groups.length} to check` : `${groups.length} to check (${places} places)`;
}

/**
 * The places a decision on one item covers when it is made for every place.
 *
 * Args:
 *   items: Every item of the file.
 *   findingId: The item the reviewer is deciding.
 *
 * Returns:
 *   The open places of its group, or the item alone; empty for an unknown item.
 */
export function openPlaces<T extends GroupedItem>(items: T[], findingId: string): T[] {
  const item = items.find((i) => i.finding_id === findingId);
  if (!item) return [];
  if (!item.group) return [item];
  return items.filter((i) => i.group === item.group && i.status === "review");
}

/**
 * Where J and K stop: the first place of each group, and every item in no group.
 *
 * Args:
 *   items: Every item of the file, in reading order.
 *
 * Returns:
 *   One item per group, in reading order.
 */
export function stepTargets<T extends GroupedItem>(items: T[]): T[] {
  const seen = new Set<string>();
  return items.filter((item) => {
    const key = keyOf(item);
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

/**
 * The item to check after a decision: the next one further on in the file, or from the start again.
 *
 * Args:
 *   items: Every item of the file after the decision, in reading order.
 *   decidedId: The item just decided.
 *
 * Returns:
 *   The next item still to check, or undefined when none is left.
 */
export function nextToCheck<T extends GroupedItem>(items: T[], decidedId: string): T | undefined {
  const at = items.findIndex((i) => i.finding_id === decidedId);
  const open = (i: T) => i.status === "review" && i.finding_id !== decidedId;
  return items.slice(at + 1).find(open) ?? items.find(open);
}
