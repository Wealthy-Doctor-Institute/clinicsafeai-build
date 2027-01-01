// The rules of the clinic's screens (D-62): which screens a person has, and how lists are told.
import assert from "node:assert/strict";
import { test } from "node:test";

import { activityKey, digitsOf, gathered, grouped, noAnswer, patientsLine, pickedAfter, rolesAfter, rolesChanged, screensFor, stillMe, type Activity, type Person, type Session, type SharedFile } from "./clinic.ts";
import { KEYS, translator } from "./i18n.ts";

test("each role has the screens it can use, and no other", () => {
  assert.deepEqual(screensFor(null), ["home", "dashboard", "shared", "history", "restore", "people", "testlab", "settings", "help"]);
  assert.deepEqual(screensFor(["check"]), ["home", "dashboard", "shared", "history", "settings", "help"]);
  assert.deepEqual(screensFor(["restore"]), ["shared", "restore", "settings", "help"]);
  assert.deepEqual(screensFor(["manage"]), ["people", "activity", "settings", "help"]);
  assert.deepEqual(screensFor(["manage", "restore", "check"]),
    ["home", "dashboard", "shared", "restore", "history", "people", "activity", "settings", "help"]);
});

test("a long list of patients is told by two names and a number", () => {
  assert.deepEqual(patientsLine([]), { shown: "", more: 0 });
  assert.deepEqual(patientsLine(["Maria Gonzalez"]), { shown: "Maria Gonzalez", more: 0 });
  assert.deepEqual(patientsLine(["A", "B", "C", "D"]), { shown: "A, B", more: 2 });
});

test("the picked file never becomes another patient's by itself", () => {
  const files = (...ids: string[]) => ids.map((file_id) => ({ file_id }) as SharedFile);
  assert.equal(pickedAfter(files("maria"), null, true), "maria");                       // the list opens, or a search was typed
  assert.equal(pickedAfter(files("novak", "maria"), "maria", false), "maria");         // a colleague shared a newer one
  assert.equal(pickedAfter(files("novak"), "maria", false), null);                     // a colleague took it away
  assert.equal(pickedAfter(files("novak"), "maria", true), "novak");
  assert.equal(pickedAfter(files(), "maria", true), null);
});

test("a pasted code keeps its six digits; a secret is read in fours", () => {
  assert.equal(digitsOf(" 123 456 "), "123456");
  assert.equal(digitsOf("code: 1234567"), "123456");
  assert.equal(grouped("ABCDEFGHIJ"), "ABCD EFGH IJ");
});

const entry = (event: string, more: Partial<Activity> = {}): Activity =>
  ({ ts: "2026-12-23T10:00:00Z", event, outcome: "ok", user_id: "u1", name: "Ann", about: null, ...more });

test("a run of decisions by one person is one line; who opened which file never is", () => {
  const lines = gathered([entry("decision"), entry("finding_added"), entry("decision", { user_id: "u2" }), entry("decision"),
    entry("shared_restore", { shared_id: "f1" }), entry("shared_restore", { shared_id: "f1" }),
    entry("sign_in", { outcome: "denied" }), entry("sign_in", { outcome: "denied", ts: "2026-12-22T10:00:00Z" })]);
  assert.deepEqual(lines.map((l) => [l.event, l.times]), [["decision", 2], ["decision", 1], ["decision", 1],
    ["shared_restore", 1], ["shared_restore", 1], ["sign_in", 1], ["sign_in", 1]]);
});

test("every kind of entry has words of its own in both languages", () => {
  for (const event of ["sign_in", "shared_restore", "shared_original", "patient_deleted", "area_added"]) {
    assert.ok(KEYS.includes(activityKey(event)));
    assert.notEqual(activityKey(event), "act.other");
  }
  assert.equal(translator("en")(activityKey("shared_original")), "Downloaded an original file");
  assert.equal(translator("zh-CN")(activityKey("shared_original")), "下载了原始文件");
  assert.equal(activityKey("something_new"), "act.other");
});

test("a session read again is somebody else's when another tab signed in; other roles are noticed", () => {
  const ann: Person = { account_id: "u1", login: "ann", name: "Ann", roles: ["check"], active: true, waiting: false, last_sign_in: null, created_at: "" };
  const now = (user?: Person, state: Session["state"] = "signed_in"): Session => ({ mode: "clinic", state, user });
  assert.ok(stillMe(now(ann), ann) && !stillMe(now({ ...ann, account_id: "u2" }), ann) && !stillMe(now(undefined, "signed_out"), ann));
  assert.ok(rolesChanged({ ...ann, roles: ["check", "restore"] }, ann) && !rolesChanged({ ...ann, last_sign_in: "x" }, ann));
});

test("a tick on a screen that is old changes that one right and gives back none that was taken away", () => {
  // Omar could check and restore when the page was drawn. Another manager took "restore" away since.
  assert.deepEqual(rolesAfter(["check"], ["check", "restore"], ["check", "restore", "manage"]), ["check", "manage"]);
  assert.deepEqual(rolesAfter(["check", "restore", "manage"], ["check", "restore"], ["check"]), ["check", "manage"]);
  assert.deepEqual(rolesAfter(["check", "restore"], ["check", "restore"], ["check", "restore", "manage"]), ["check", "restore", "manage"]);
  assert.deepEqual(rolesAfter(["restore"], ["check", "restore"], ["check"]), []);
});

test("a call nobody answered is not a refusal of the file", () => {
  assert.ok(noAnswer("offline") && noAnswer("clinic_unreachable"));
  assert.ok(!noAnswer("unreadable_file") && !noAnswer("job_not_found") && !noAnswer("signed_out"));
});
