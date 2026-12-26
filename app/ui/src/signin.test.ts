import assert from "node:assert/strict";
import { test } from "node:test";

import {
  NO_KEY_ON_MAC, NO_KEY_PIN, NO_KEY_RECOVER, WITHOUT_PASSPHRASE, afterUnlockRefusal, onMac, passphraseCount,
  passphraseNote, recoveryFirst,
} from "./signin.ts";

test("D-52: a locked vault whose key is not on this computer opens on the recovery form", () => {
  assert.equal(recoveryFirst({ state: "locked", retention_days: null, recovery_needed: true }), true);
  assert.equal(recoveryFirst({ state: "locked", retention_days: null }), false);
  assert.equal(recoveryFirst({ state: "locked", retention_days: null, pin_wait_seconds: 120 }), false);
  assert.equal(recoveryFirst({ state: "not_set_up", retention_days: null, recovery_needed: true }), false);
  assert.equal(recoveryFirst(undefined), false);
});

test("D-52: what a refused Unlock leads to", () => {
  assert.equal(afterUnlockRefusal("recovery_needed"), "recover");   // no PIN can open it: the passphrase form
  assert.equal(afterUnlockRefusal("pin_locked", 300), "wait");
  assert.equal(afterUnlockRefusal("pin_locked"), "message");        // no time given: say what the engine said
  for (const code of ["wrong_pin", "vault_other_version", "key_store_unavailable", "vault_not_set_up", "error", undefined]) {
    assert.equal(afterUnlockRefusal(code), "message", String(code));
  }
});

test("the recovery passphrase is counted without dashes, spaces or case", () => {
  assert.equal(passphraseCount("7K3Q-9FHM-2WXC-4RTY-8BNP-6DJG-3SVZ-5AEU"), 32);
  assert.equal(passphraseCount(" 7k3q 9fhm 2wxc 4rty 8bnp 6djg 3svz 5aeu "), 32);
  assert.equal(passphraseCount("246813"), 6);                       // a PIN typed into the passphrase field
  assert.equal(passphraseCount(""), 0);
});

test("D-52: the note under the passphrase says when a PIN or a password was typed instead", () => {
  assert.match(passphraseNote(""), /Eight groups of four characters/);
  assert.match(passphraseNote("7K3Q-9FHM"), /8 of 32 entered/);
  assert.match(passphraseNote("7K3Q-9FHM"), /not your PIN/);
  assert.match(passphraseNote("7K3Q-9FHM-2WXC-4RTY-8BNP-6DJG-3SVZ-5AEU"), /with or without the dashes/);
  assert.match(passphraseNote("7K3Q-9FHM-2WXC-4RTY-8BNP-6DJG-3SVZ-5AEU-XXXX"), /36 of 32 entered/);
});

test("the Mac sentence is shown on a Mac only", () => {
  assert.equal(onMac({ platform: "MacIntel", userAgent: "" }), true);
  assert.equal(onMac({ platform: "", userAgent: "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15" }), true);
  assert.equal(onMac({ platform: "Win32", userAgent: "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Edg/131.0" }), false);
  assert.equal(onMac({ platform: "Linux x86_64", userAgent: "Mozilla/5.0 (X11; Linux x86_64)" }), false);
  assert.equal(onMac(undefined), false);
});

test("spec 7: the sign-in texts use no technical terms and make no promise the app cannot keep", () => {
  for (const text of [NO_KEY_RECOVER, NO_KEY_PIN, NO_KEY_ON_MAC, ...WITHOUT_PASSPHRASE]) {
    assert.doesNotMatch(text, /keychain|key store|credential manager|database|vault|sqlcipher|token/i, text);
    assert.doesNotMatch(text, /HIPAA|de-identified/i, text);
  }
  assert.match(NO_KEY_RECOVER, /recovery passphrase/);
  assert.match(WITHOUT_PASSPHRASE.join(" "), /cannot be opened again/);
  assert.match(WITHOUT_PASSPHRASE.join(" "), /Starting again/);     // the section of the install guide
});
