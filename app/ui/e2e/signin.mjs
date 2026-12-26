// End-to-end test of the sign-in screens when the saved names are on this computer and the way into
// them is not (D-52, contract 0.11.0; R7.3, R7.5). Found on a tester's Mac on 2026-12-18: every PIN was
// answered with "not set up on this computer yet", with no way on but a recovery form that said nothing.
// The engine's key store holds the key back while a marker file exists (serve_e2e.py --withhold-key),
// as a new computer does, or a Mac that did not pass the key on. Synthetic data only.
// Run from app/ui after `npm run build`:  node e2e/signin.mjs   (SHOTS=<folder> saves screenshots)
import assert from "node:assert/strict";
import { existsSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { openBrowser, PIN, setUpVault, shooter, startEngine } from "./harness.mjs";

const NEW_PIN = "975310";
const WRONG = "0000-0000-0000-0000-0000-0000-0000-0000";
const marker = join(mkdtempSync(join(tmpdir(), "csa-signin-")), "key-held-back");
const holdKeyBack = () => writeFileSync(marker, "");
const passKeyOn = () => rmSync(marker, { force: true });

const shot = shooter("signin-");
const { child, hello } = await startEngine(["--withhold-key", marker]);
const { browser, page, errors, refused } = await openBrowser(hello);
const nav = page.locator("aside.sidebar");
const locked = page.getByRole("heading", { name: "ClinicSafeAI is locked" });
const recovery = page.getByRole("heading", { name: "Use your recovery passphrase" });
const noKey = page.getByText("This computer does not have the key to your saved names");
const tryAgain = page.getByText("Your PIN could not open the saved names on this computer.");
const unlock = async (pin) => {
  await page.getByLabel("PIN").fill(pin);
  await page.getByRole("button", { name: "Unlock" }).click();
};

try {
  await page.goto(`http://127.0.0.1:${hello.port}/#token=${hello.token}`);
  const passphrase = await setUpVault(page);

  // The key and the PIN are here: the lock screen asks for the PIN and says nothing else.
  await nav.getByRole("button", { name: "Lock" }).click();
  await locked.waitFor();
  assert.equal(await noKey.count() + await tryAgain.count(), 0, "no notice while the key is here");
  await unlock(PIN);
  await page.getByText("Drop a file here").waitFor();
  await nav.getByRole("button", { name: "Lock" }).click();
  await locked.waitFor();

  // The key is held back. Unlock leads to the recovery form, which says why; before, the lock screen
  // said "not set up on this computer yet. Please choose your PIN first".
  holdKeyBack();
  await unlock(PIN);
  await recovery.waitFor();
  await noKey.waitFor();
  assert.equal(await page.getByText("not set up on this computer").count(), 0, "the vault is not called \"not set up\"");
  await shot(page, "recovery-needed");

  // Opened again in that state, the app starts on the recovery form.
  await page.reload();
  await recovery.waitFor();
  await noKey.waitFor();

  // A PIN typed into the passphrase field: the note says what the passphrase is not; Recover stays off.
  const recover = page.getByRole("button", { name: "Recover" });
  await page.getByLabel("Recovery passphrase").fill(PIN);
  await page.getByText("6 of 32 entered. It is not your PIN or this computer's password.").waitFor();
  assert.ok(await recover.isDisabled(), "Recover is off for a PIN in the passphrase field");

  // A wrong passphrase is refused. This is the try that used to make the lock-out permanent on a Mac.
  await page.getByLabel("Recovery passphrase").fill(WRONG);
  await page.getByLabel("New PIN (6 or more characters)").fill(NEW_PIN);
  await page.getByLabel("Enter the new PIN again").fill(NEW_PIN);
  await recover.click();
  await page.getByText("That recovery passphrase did not work").waitFor();

  // What to do without the passphrase is one click away, and closes again.
  const without = page.getByRole("button", { name: "I don’t have the passphrase" });
  assert.equal(await without.getAttribute("aria-expanded"), "false");
  await without.click();
  await page.getByText("cannot be opened again").waitFor();
  await page.getByText("Starting again").waitFor();
  assert.equal(await without.getAttribute("aria-expanded"), "true");
  await shot(page, "without-passphrase");

  // Nothing runs past a small window (1920 by 1080 at 200%), with the notice and the help open.
  await page.setViewportSize({ width: 960, height: 540 });
  const wide = await page.evaluate(() => {
    const w = document.documentElement.clientWidth, out = [];
    if (document.documentElement.scrollWidth > w + 1) out.push(`page ${document.documentElement.scrollWidth}px wide in ${w}px`);
    for (const e of document.querySelectorAll(".gate-form h1, .gate-form p, .gate-form label, .gate-form button, .gate-form input, .gate-form .banner")) {
      const r = e.getBoundingClientRect();
      if (r.width && r.right > w + 1) out.push(`${e.tagName.toLowerCase()} "${(e.textContent || "").trim().slice(0, 30)}"`);
    }
    return out;
  });
  assert.deepEqual(wide, [], "the recovery form fits a 960 by 540 window");
  await page.setViewportSize({ width: 1440, height: 900 });
  await without.click();
  assert.equal(await page.getByText("cannot be opened again").count(), 0, "the help closes again");

  // Back to the PIN: it can be tried once more, and the screen says so.
  await page.getByRole("button", { name: "Back" }).click();
  await locked.waitFor();
  await tryAgain.waitFor();
  await shot(page, "pin-again");
  await unlock(PIN);                      // still held back: the recovery form again, no dead end
  await recovery.waitFor();

  // The computer passes the key on this time (on a Mac: its password window was answered). The same
  // PIN opens the saved names, after the wrong recovery passphrase above.
  passKeyOn();
  await page.getByRole("button", { name: "Back" }).click();
  await unlock(PIN);
  await page.getByText("Drop a file here").waitFor();
  await shot(page, "unlocked");

  // From then on the lock screen is the ordinary one, also after the app is opened again.
  await nav.getByRole("button", { name: "Lock" }).click();
  await locked.waitFor();
  await page.reload();
  await locked.waitFor();
  assert.equal(await noKey.count() + await tryAgain.count(), 0, "no notice once the key is back");

  // A new computer: the key never comes. The real passphrase opens the saved names and sets a new PIN.
  holdKeyBack();
  await page.reload();
  await recovery.waitFor();
  await page.getByLabel("Recovery passphrase").fill(passphrase);
  await page.getByLabel("New PIN (6 or more characters)").fill(NEW_PIN);
  await page.getByLabel("Enter the new PIN again").fill(NEW_PIN);
  await page.getByRole("button", { name: "Recover" }).click();
  await page.getByText("Drop a file here").waitFor();
  passKeyOn();                            // recovery put the key and the new PIN on this computer
  await nav.getByRole("button", { name: "Lock" }).click();
  await locked.waitFor();
  assert.equal(await noKey.count() + await tryAgain.count(), 0);
  await unlock(PIN);
  await page.getByText("That PIN was not accepted").waitFor();
  await unlock(NEW_PIN);
  await page.getByText("Drop a file here").waitFor();

  assert.deepEqual(errors, [], "no errors in the page");
  const expected = new Set(["409 /v1/vault/unlock", "403 /v1/vault/recover", "403 /v1/vault/unlock"]);
  assert.deepEqual(refused.filter((r) => !expected.has(r)), [], "only the deliberate refusals");
  assert.equal(refused.filter((r) => r === "409 /v1/vault/unlock").length, 2, "Unlock was answered with recovery_needed twice");
  console.log("e2e signin passed: lock screen with the key here, key held back (recovery form with its reason, " +
    "after a reload too), a PIN in the passphrase field, a wrong passphrase, help without the passphrase, " +
    "960 by 540, PIN tried again, the PIN opens once the key is passed on, recovery on a new computer");
} finally {
  await browser.close();
  child.kill();
  if (existsSync(marker)) rmSync(marker, { force: true });
}
