// End-to-end test of the way into the saved names of this computer (F-08, D-52; R7.3, R7.5). The password when the app has
// started, the PIN after a lock; a computer that does not have the key (found on a tester's Mac on 2026-12-18: every PIN was
// answered with "not set up on this computer yet"); and the first start after an update from 1.7.1, in English and Chinese.
// The engine's key store holds the key back while a marker file exists (serve_e2e.py --withhold-key), as a new computer does,
// or a Mac that did not pass the key on. Five wrong PINs stand for an app that was closed: both leave no key in memory.
// Synthetic data only. Run from app/ui after `npm run build`:  node e2e/signin.mjs   (SHOTS=<folder> saves screenshots)
import assert from "node:assert/strict";
import { existsSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { openBrowser, PASSWORD, PIN, setUpVault, shooter, signIn, startEngine } from "./harness.mjs";

const NEW_PIN = "975310";
const NEW_PASSWORD = "green lamp twelve";
const WRONG = "0000-0000-0000-0000-0000-0000-0000-0000";
const marker = join(mkdtempSync(join(tmpdir(), "csa-signin-")), "key-held-back");
const holdKeyBack = () => writeFileSync(marker, "");
const passKeyOn = () => rmSync(marker, { force: true });
const shot = shooter("signin-");

/** What the steps below need of one app. */
async function app(extra) {
  const engine = await startEngine(extra);
  const opened = await openBrowser(engine.hello);
  const { page } = opened;
  await page.goto(`http://127.0.0.1:${engine.hello.port}/#token=${engine.hello.token}`);
  const heading = (name) => page.getByRole("heading", { name, exact: true });
  const unlock = async (pin) => {
    await page.getByLabel("PIN").fill(pin);
    await page.getByRole("button", { name: "Unlock" }).click();
  };
  return {
    ...engine, ...opened, heading, unlock,
    inside: () => page.getByText("Drop a file here").waitFor(),
    lock: async () => {
      await page.locator("aside.sidebar").getByRole("button", { name: "Lock" }).click();
      await heading("ClinicSafeAI is locked").waitFor();
    },
    forgetKey: async () => {
      for (let i = 0; i < 5; i++) {
        await unlock("000000");
        await (i < 4 ? page.getByText("That PIN was not accepted") : heading("Sign in")).waitFor();
      }
    },
  };
}

/** Nothing runs past a small window (1920 by 1080 at 200%). */
async function fitsSmallWindow(page, what) {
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
  assert.deepEqual(wide, [], `${what} fits a 960 by 540 window`);
  await page.setViewportSize({ width: 1440, height: 900 });
}

const first = await app(["--withhold-key", marker]);
let second;
try {
  const { page, heading, unlock, inside, lock, forgetKey } = first;
  const recovery = heading("Use your recovery passphrase");
  const noKey = page.getByText("This computer does not have the key to your saved names");
  const tryAgain = page.getByText("Your saved names could not be opened on this computer.");
  const passphrase = await setUpVault(page);

  // After a lock the PIN is enough, also after the page is opened again, and nothing else is said.
  await lock();
  assert.equal(await noKey.count() + await tryAgain.count(), 0, "no notice while the key is here");
  await page.reload();
  await heading("ClinicSafeAI is locked").waitFor();
  await shot(page, "pin-after-a-lock");
  await unlock(PIN);
  await inside();

  // Without the key in memory the PIN is not enough: the sign-in says so, and takes the password.
  await lock();
  await forgetKey();
  await page.getByText("Please sign in with your password.").waitFor();
  await page.reload();
  await heading("Sign in").waitFor();
  assert.equal(await page.getByLabel("PIN").count(), 0, "no PIN is asked for when the app has started");
  await fitsSmallWindow(page, "the sign-in");
  await shot(page, "sign-in");
  await signIn(page, "another password");
  await page.getByText("That password was not accepted").waitFor();
  await signIn(page);
  await inside();

  // The key is held back. Sign in leads to the recovery form, which says why.
  await lock();
  await forgetKey();
  holdKeyBack();
  await signIn(page);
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
  const fillRecovery = async (phrase) => {
    await page.getByLabel("Recovery passphrase").fill(phrase);
    await page.getByLabel("Choose a password (10 or more characters)").fill(NEW_PASSWORD);
    await page.getByLabel("Enter the password again").fill(NEW_PASSWORD);
    await page.getByLabel("Choose a PIN (6 or more characters)").fill(NEW_PIN);
  };
  await fillRecovery(PIN);
  await page.getByText("6 of 32 entered. It is not your password, your PIN or this computer's password.").waitFor();
  assert.ok(await recover.isDisabled(), "Recover is off for a PIN in the passphrase field");

  // A wrong passphrase is refused. This is the try that used to make the lock-out permanent on a Mac.
  await fillRecovery(WRONG);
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
  await fitsSmallWindow(page, "the recovery form");
  await without.click();
  assert.equal(await page.getByText("cannot be opened again").count(), 0, "the help closes again");

  // Back to the sign-in: it can be tried once more, and the screen says so.
  // On a Mac the PIN comes first, because that is how a Mac with an old version gets its key; the password is one click away.
  const mac = await page.evaluate(() => /Mac/.test(`${navigator.platform} ${navigator.userAgent}`));
  const back = async () => {
    await page.getByRole("button", { name: "Back" }).click();
    if (mac) await heading("ClinicSafeAI is locked").waitFor();
  };
  await back();
  await tryAgain.waitFor();
  if (mac) await page.getByRole("button", { name: "Use the password instead" }).click();
  await heading("Sign in").waitFor();
  await tryAgain.waitFor();
  await signIn(page);                     // still held back: the recovery form again, no dead end
  await recovery.waitFor();

  // The computer passes the key on this time. The same password opens the saved names, after the wrong passphrase above.
  passKeyOn();
  await back();
  if (mac) {                              // the PIN alone is not enough, and says so
    await unlock(PIN);
    await page.getByText("Please sign in with your password.").waitFor();
  }
  await signIn(page);
  await inside();
  await lock();
  await page.reload();
  await heading("ClinicSafeAI is locked").waitFor();
  assert.equal(await noKey.count() + await tryAgain.count(), 0, "no notice once the key is back");

  // A new computer: the key never comes. The real passphrase opens the saved names with a new password and PIN.
  await forgetKey();
  holdKeyBack();
  await page.reload();
  await recovery.waitFor();
  await fillRecovery(passphrase);
  await recover.click();
  await inside();
  passKeyOn();
  await lock();
  await unlock(PIN);
  await page.getByText("That PIN was not accepted").waitFor();
  await unlock(NEW_PIN);
  await inside();
  await lock();
  await page.getByRole("button", { name: "Use the password instead" }).click();
  await signIn(page);
  await page.getByText("That password was not accepted").waitFor();
  await signIn(page, NEW_PASSWORD);
  await inside();

  // The first start after an update from 1.7.1: its PIN once, then a password before anything else.
  second = await app(["--from-1-7-1"]);
  const late = second.page;
  await second.heading("ClinicSafeAI is locked").waitFor();
  assert.equal(await late.getByRole("button", { name: "Use the password instead" }).count(), 0, "there is no password yet");
  await late.getByRole("button", { name: "Forgot your PIN, or new computer?" }).waitFor();
  await second.unlock("000000");
  await late.getByText("That PIN was not accepted").waitFor();
  await second.unlock(PIN);
  await second.heading("Choose a password").waitFor();
  await late.reload();
  await second.heading("Choose a password").waitFor();
  assert.equal(await late.locator("aside.sidebar").count(), 0, "the app does not go on without a password");
  await late.getByLabel("Choose a password (10 or more characters)").fill("aaaaaaaaaaaa");
  await late.getByLabel("Enter the password again").fill("aaaaaaaaaaaa");
  await late.getByRole("button", { name: "Continue" }).click();
  await late.getByText("harder to guess").waitFor();
  await late.getByLabel("Choose a password (10 or more characters)").fill(PASSWORD);
  await late.getByLabel("Enter the password again").fill(PASSWORD);
  await fitsSmallWindow(late, "the choice of a password");
  await late.waitForTimeout(600);                                 // the shake of the refusal is over
  await shot(late, "choose-a-password");
  await late.getByRole("button", { name: "Continue" }).click();
  await second.inside();
  await second.lock();
  await second.unlock(PIN);                                       // the PIN stays
  await second.inside();

  // The same screens in Simplified Chinese.
  await late.locator("aside.sidebar").getByRole("button", { name: "Settings" }).click();
  await late.getByText("简体中文").click();
  await late.locator("aside.sidebar").getByRole("button", { name: "锁定" }).click();
  await second.heading("ClinicSafeAI 已锁定").waitFor();
  await late.reload();
  await late.getByRole("button", { name: "改用密码" }).click();
  await second.heading("登录").waitFor();
  await late.getByLabel("密码", { exact: true }).fill("another password");
  await late.getByRole("button", { name: "登录" }).click();
  await late.getByText("密码不正确，请重试。").waitFor();
  await shot(late, "sign-in-chinese");
  await late.getByLabel("密码", { exact: true }).fill(PASSWORD);
  await late.getByRole("button", { name: "登录" }).click();
  await late.locator("aside.sidebar").waitFor();

  for (const { errors } of [first, second]) assert.deepEqual(errors, [], "no errors in the page");
  const expected = new Set(["409 /v1/vault/sign-in", "403 /v1/vault/sign-in", "403 /v1/vault/recover", "403 /v1/vault/unlock", "423 /v1/vault/unlock",
    "422 /v1/vault/password"]);
  assert.deepEqual([...first.refused, ...second.refused].filter((r) => !expected.has(r)), [], "only the deliberate refusals");
  console.log("e2e signin passed: PIN after a lock, five wrong PINs, the password, key held back (recovery form with its reason, after a " +
    "reload too), a PIN in the passphrase field, a wrong passphrase, help without the passphrase, 960 by 540, recovery on a new " +
    "computer, a vault of 1.7.1 given its password, Simplified Chinese");
} finally {
  for (const one of [first, second]) {
    await one?.browser.close();
    one?.child.kill();
  }
  if (existsSync(marker)) rmSync(marker, { force: true });
}
