// How a task of the history is worded and coloured, the same on every screen that lists tasks.
import type { Key } from "./i18n.ts";
import { stateKey } from "./labels.ts";
import type { HistoryRecord } from "./types.ts";

const UNFINISHED = new Set(["NEEDS_REVIEW", "APPROVED", "BLOCKED"]);

/** Still being worked on by its last state. */
export const unfinished = (r: HistoryRecord) => UNFINISHED.has(r.state);

/** Still being worked on when ClinicSafeAI closed: its file is gone (not kept on disk). */
export const closedEarly = (r: HistoryRecord, open: boolean) => !open && unfinished(r);

export const taskState = (r: HistoryRecord, open: boolean): Key =>
  (closedEarly(r, open) ? "history.state.closed" : stateKey(r.state, r.gate));

export function taskTone(r: HistoryRecord, open: boolean): "ok" | "warn" | "stop" | "quiet" {
  if (closedEarly(r, open) || r.state === "DISCARDED") return "quiet";
  if (r.state === "BLOCKED") return "stop";
  return r.state === "EXPORTED" || r.state === "APPROVED" || r.gate === "PASS" ? "ok" : "warn";
}
