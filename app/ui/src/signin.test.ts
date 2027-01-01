import assert from "node:assert/strict";
import { test } from "node:test";

import { translator } from "./i18n.ts";
import {
  afterRefusal, firstForm, lengthNote, matchNote, onMac, passphraseCount, passphraseNote, passwordReady, pinReady, said, validDays, waitText,
} from "./signin.ts";
import type { VaultStatus } from "./types.ts";

const t = translator("en");
const locked = (more: Partial<VaultStatus> = {}): VaultStatus => ({ state: "locked", retention_days: null, ...more });

test("F-08: the form that fits what this computer knows", () => {
  assert.equal(firstForm(locked({ unlock_with: "password" })), "password");        // the app has started
  assert.equal(firstForm(locked({ unlock_with: "pin" })), "pin");                  // after a lock
  assert.equal(firstForm(locked({ unlock_with: "earlier_pin" })), "pin");          // saved by 1.7.1 or before
  assert.equal(firstForm(locked({ choose_password: true })), "choose");
  assert.equal(firstForm(locked({ recovery_needed: true })), "recover");           // D-52
  assert.equal(firstForm(locked()), "password");
});

test("D-52, F-08: what a refused try leads to", () => {
  assert.equal(afterRefusal("recovery_needed"), "recover");         // nothing else can open it: the passphrase form
  assert.equal(afterRefusal("password_needed"), "password");        // five wrong PINs, twelve hours, a new start
  for (const code of ["pin_locked", "password_locked", "recovery_locked"]) {
    assert.equal(afterRefusal(code, 300), "wait");
    assert.equal(afterRefusal(code), "message");                    // no time given: say what the engine said
  }
  for (const code of ["wrong_pin", "wrong_password", "vault_other_version", "vault_damaged", "key_store_unavailable", "vault_not_set_up", "error", undefined]) {
    assert.equal(afterRefusal(code), "message", String(code));
  }
});

test("a refusal is said in the language of the screen, and never as a code", () => {
  const zh = translator("zh-CN");
  for (const code of ["wrong_password", "wrong_pin", "invalid_password", "invalid_pin", "recovery_failed", "vault_damaged", "vault_other_version",
    "key_store_unavailable", "password_needed"]) {
    assert.doesNotMatch(said({ code, message: "x" }, t), /_|^x$/);
    assert.match(said({ code, message: "x" }, zh), /[\u4e00-\u9fff]/);
  }
  assert.equal(said({ code: "disk_full", message: "The disk is full." }, zh), "The disk is full.");
  assert.equal(said(new TypeError("x is undefined"), t), "Something went wrong. Please try again.");
  assert.equal(said({ code: "password_locked", message: "x", retryAfter: 899 }, t), waitText(900, t));
  assert.equal(waitText(20, t), "Too many wrong tries. Please wait 1 minute, then try again.");
});

test("notes under a new password and PIN", () => {
  assert.deepEqual(lengthNote("", 10, 128, t), [null, "muted"]);
  assert.deepEqual(lengthNote("seven77", 10, 128, t), ["3 more", "muted"]);
  assert.deepEqual(lengthNote("x".repeat(65), 6, 64, t), ["At most 64 characters.", "warn"]);
  assert.deepEqual(matchNote("blue kettle", "blue", t), [null, "muted"]);
  assert.equal(matchNote("blue kettle", "blue kettle", t)[1], "ok");
  assert.equal(matchNote("blue kettle", "blue kettlf", t)[1], "warn");
  assert.ok(passwordReady("blue kettle", "blue kettle") && !passwordReady("blue", "blue") && !passwordReady("blue kettle", "blue"));
  assert.ok(pinReady("246813") && !pinReady("2468") && !pinReady("2".repeat(65)));
  assert.deepEqual(["30", " 7 ", "0", "3651", "2.5", "-1", ""].map(validDays), [30, 7, null, null, null, null, null]);
});

test("the recovery passphrase is counted without dashes, spaces or case", () => {
  assert.equal(passphraseCount("7K3Q-9FHM-2WXC-4RTY-8BNP-6DJG-3SVZ-5AEU"), 32);
  assert.equal(passphraseCount(" 7k3q 9fhm 2wxc 4rty 8bnp 6djg 3svz 5aeu "), 32);
  assert.equal(passphraseCount("246813"), 6);                       // a PIN typed into the passphrase field
  assert.equal(passphraseNote("7K3Q-9FHM-2WXC-4RTY-8BNP-6DJG-3SVZ-5AEU", t), null);
  assert.match(passphraseNote("246813", t) ?? "", /6 of 32 entered\. It is not your password, your PIN or this computer's password/);
});

test("only a Mac is told about the Mac's own password window", () => {
  assert.ok(onMac({ platform: "MacIntel" }) && onMac({ userAgent: "Mozilla/5.0 (Macintosh)" }));
  assert.ok(!onMac({ platform: "Win32", userAgent: "Mozilla/5.0 (Windows NT 10.0)" }) && !onMac(undefined));
});
