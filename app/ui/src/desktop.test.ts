import assert from "node:assert/strict";
import { test } from "node:test";

import { saveThroughWindow, SAVED_EVENT } from "./desktop.ts";

const never = () => new Promise<never>(() => {});
const answer = (target: EventTarget, detail: unknown) =>
  target.dispatchEvent(new CustomEvent(SAVED_EVENT, { detail }));

test("the app window's answer arrives as an event when its promise never settles", async () => {
  const target = new EventTarget();
  const calls: string[][] = [];
  const bridge = { save_file: (name: string, data: string, ticket: string) => { calls.push([name, data, ticket]); return never(); } };
  const saving = saveThroughWindow(bridge, "deidentified_2026-11-27_0001.pdf", "eA==", target);
  const ticket = calls[0][2];
  assert.match(ticket, /^save-[0-9a-z]+-\d+$/);
  answer(target, { ticket: "save-other-1", saved: true });            // another download's answer
  answer(target, { ticket, saved: false, error: "write_failed" });
  assert.deepEqual(await saving, { saved: false, error: "write_failed" });
});

test("each download has its own ticket", async () => {
  const target = new EventTarget();
  const tickets: string[] = [];
  const bridge = { save_file: (_n: string, _d: string, ticket: string) => { tickets.push(ticket); return never(); } };
  const first = saveThroughWindow(bridge, "a", "eA==", target);
  const second = saveThroughWindow(bridge, "b", "eA==", target);
  assert.notEqual(tickets[0], tickets[1]);
  answer(target, { ticket: tickets[1], saved: true });
  answer(target, { ticket: tickets[0], saved: false });
  assert.deepEqual(await second, { saved: true });
  assert.deepEqual(await first, { saved: false });
});

test("a window whose promise does settle is answered by it", async () => {
  const target = new EventTarget();
  const bridge = { save_file: async () => ({ saved: true }) };
  assert.deepEqual(await saveThroughWindow(bridge, "a", "eA==", target), { saved: true });
});

test("a bridge call that fails outright is reported, not left waiting", async () => {
  const target = new EventTarget();
  const bridge = { save_file: () => Promise.reject(new Error("no window")) };
  assert.deepEqual(await saveThroughWindow(bridge, "a", "eA==", target), { saved: false, error: "bridge_failed" });
});
