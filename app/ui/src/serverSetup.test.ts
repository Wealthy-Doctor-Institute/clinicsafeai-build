import assert from "node:assert/strict";
import { test } from "node:test";

import { isThisComputer, mayBeRefusedByTheMac, stepsOf, underWay, type ServerSetup } from "./serverSetup.ts";

const at = (state: ServerSetup["state"]): ServerSetup => ({ available: true, state });

test("D-65: each step is done, now, or still to come", () => {
  assert.deepEqual(stepsOf(at("copying"), false).map((s) => s.how), ["done", "now", "next"]);
  assert.deepEqual(stepsOf(at("done"), false).map((s) => s.how), ["done", "done", "done"]);
  assert.deepEqual(stepsOf(at("copying"), true).map((s) => s.key), ["join.copying", "join.starting"]);
  assert.deepEqual(stepsOf(at("asking"), true).map((s) => s.how), ["now", "next"]);
});

test("D-65: only a set-up that runs is waited for", () => {
  assert.deepEqual((["none", "asking", "copying", "starting", "done", "declined", "failed"] as const).filter((s) => underWay(at(s))),
    ["asking", "copying", "starting"]);
  assert.equal(underWay(null), false);
});

test("D-65: the engine says whether the server is on this very computer; one that does not is asked by its address", () => {
  assert.equal(isThisComputer({ here: true, address: "clinic-pc" }), true);              // joined by the server's name
  assert.equal(isThisComputer({ here: false, address: "localhost:9443" }), false);
  for (const address of ["localhost", "localhost:8443", "127.0.0.1:8443"]) assert.equal(isThisComputer({ address }), true, address);
  for (const address of ["localhost-2:8443", "clinic-pc:8443", undefined]) assert.equal(isThisComputer({ address }), false, String(address));
});

test("D-65: a Mac that does not reach a server on another computer is told where macOS allows it", () => {
  assert.equal(mayBeRefusedByTheMac("clinic_unreachable", false, true), true);
  assert.equal(mayBeRefusedByTheMac("clinic_unreachable", true, true), false);         // its own computer needs no permission
  assert.equal(mayBeRefusedByTheMac("clinic_unreachable", null, true), false);         // not known yet
  assert.equal(mayBeRefusedByTheMac("clinic_unreachable", false, false), false);       // Windows has no such question
  assert.equal(mayBeRefusedByTheMac("clinic_other_version", false, true), false);      // it was reached
});
