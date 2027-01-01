// End-to-end test of the clinic's server (D-62; R1.3, SEC-8): one person puts out a file, another finds it on
// another computer and has the real names back, or the file as it was. The server runs with its own certificate and a
// temporary vault (serve_e2e.py --clinic). Sarah works in the installed app joined to the server, Omar in a browser. Synthetic only.
// Run from app/ui after `npm run build`:  node e2e/clinic.mjs   (SHOTS=<folder> saves screenshots)
import assert from "node:assert/strict";
import { createHmac } from "node:crypto";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";

import { approve, browserName, openBrowser, removeAllReviewItems, setUpVault, shooter, startEngine } from "./harness.mjs";

const playwright = createRequire(import.meta.url)("playwright");
const PASSWORD = "correct horse 42";
const NOTE = "Patient: Maria Gonzalez  MRN: 4482913\nDOB: 03/14/1961  Phone: (419) 555-0182\nAssessment: seropositive RA; "
  + "methotrexate 15 mg weekly.\n";
const shot = shooter("clinic-");

/** RFC 6238, as an authenticator app does it; `used` keeps each code to one use, as the server does. */
const used = new Map();
async function digits(secret) {
  const bits = [...secret].map((c) => "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567".indexOf(c).toString(2).padStart(5, "0")).join("");
  const key = Buffer.from(bits.match(/.{8}/g).map((b) => parseInt(b, 2)));
  // The code before the present one is taken first, to have two more without a wait. It ends with this half minute.
  const left = 30_000 - (Date.now() % 30_000);
  if (left < 5_000) await new Promise((r) => setTimeout(r, left + 100));
  const now = Math.floor(Date.now() / 30_000);
  const step = Math.max((used.get(secret) ?? 0) + 1, now - 1);
  if (step > now + 1) await new Promise((r) => setTimeout(r, (step - now - 1) * 30_000 - (Date.now() % 30_000) + 500));
  used.set(secret, step);
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(step));
  const mac = createHmac("sha1", key).update(counter).digest();
  return String((mac.readUInt32BE(mac[19] & 15) & 0x7fffffff) % 1_000_000).padStart(6, "0");
}

const server = await startEngine(["--clinic"]);
const desk = await startEngine([], { models: false });        // joined to the server, it checks nothing itself
const errors = [];
try {
  const { hello } = server;
  // ---- Sarah, in the installed app: a joined app keeps its window and leaves this computer's names alone.
  const sarahs = await openBrowser(desk.hello);
  const { page } = sarahs;
  errors.push(...[sarahs.errors]);
  await page.goto(`http://127.0.0.1:${desk.hello.port}/#token=${desk.hello.token}`);
  await setUpVault(page);
  await page.getByRole("button", { name: "Lock", exact: true }).click();
  await page.getByRole("button", { name: "Use the clinic’s server" }).click();
  await shot(page, "connect");
  await page.getByRole("button", { name: "I have an address and a check code" }).click();
  const join = async (address, code) => {
    await page.getByLabel("Server address").fill(address);
    await page.getByLabel("Check code").fill(code);
    await page.getByRole("button", { name: "Connect", exact: true }).click();
  };
  await join(`localhost:${hello.port}`, "0000-0000-0000-0000");
  await page.getByText("The check code does not match this server.").waitFor();
  await join(`localhost:${hello.port}`, hello.check_code.toLowerCase());

  // The server's first run.
  await page.getByRole("heading", { name: "Set up your clinic’s server" }).waitFor();
  await page.getByLabel("Set-up code, shown when the server was installed").fill(hello.setup_code);
  assert.equal(await page.locator("input[type=number]").count(), 0, "set-up asks for no period (D-69)");
  await page.getByLabel("Name of the clinic").fill("Hill Street Clinic");
  await page.getByLabel("Your name").fill("Sarah Lee");
  await page.getByLabel("Your login").fill("sarah.lee");
  await page.getByLabel("Choose a password (10 or more characters)").fill(PASSWORD);
  await page.getByLabel("Enter the password again").fill(PASSWORD);
  await shot(page, "set-up");
  await page.getByRole("button", { name: "Continue", exact: true }).click();
  const enrol = async (on) => {
    await on.getByRole("heading", { name: "Set up your authenticator app" }).waitFor();
    await on.getByAltText("QR code for the authenticator app").waitFor();
    await on.getByRole("button", { name: "Can’t scan it?" }).click();
    const secret = (await on.locator(".qr .code").innerText()).replaceAll(" ", "");
    await on.getByLabel("Six digits from your authenticator app").fill(await digits(secret));
    await on.getByRole("button", { name: "Finish" }).click();
    return secret;
  };
  await page.getByRole("heading", { name: "Set up your authenticator app" }).waitFor();
  await shot(page, "authenticator");
  const sarahSecret = await enrol(page);
  await page.getByRole("heading", { name: "Save the recovery passphrase" }).waitFor();
  await shot(page, "passphrase");
  await page.getByLabel("I have stored the recovery passphrase somewhere safe.").check();
  await page.getByRole("button", { name: "Continue" }).click();

  // She adds Omar, who may see names, and Ann, who may not.
  const nav = page.locator("aside.sidebar nav");
  const addPerson = async (name, login, roles) => {
    await nav.getByRole("button", { name: "People" }).click();
    await page.getByRole("button", { name: "Add a person" }).first().click();
    await page.getByLabel("Name", { exact: true }).fill(name);
    await page.getByLabel("Login", { exact: true }).fill(login);
    for (const [label, on] of Object.entries(roles)) await page.locator("form .roles").getByLabel(label).setChecked(on);
    await page.locator("form").getByRole("button", { name: "Add a person" }).click();
    const code = (await page.locator(".start-code .passphrase").innerText()).trim();
    if (login === "omar.diaz") await shot(page, "people");
    await page.getByRole("button", { name: "Done" }).click();
    return code;
  };
  const omarCode = await addPerson("Omar Diaz", "omar.diaz", {});
  const annCode = await addPerson("Ann Wu", "ann.wu", { "See real names": false });

  // In a small window the list of people has no part out of view.
  await page.setViewportSize({ width: 960, height: 540 });
  await page.getByRole("row", { name: /Omar Diaz.*Not signed in yet/ }).waitFor();
  const outside = (on) => on.evaluate(() => {
    const table = document.querySelector(".tablewrap");
    return [table.scrollWidth - table.clientWidth, document.scrollingElement.scrollHeight - window.innerHeight];
  });
  assert.deepEqual(await outside(page), [0, 0]);
  await shot(page, "people-small");
  await page.setViewportSize({ width: 1440, height: 900 });

  // She checks a note and downloads it.
  await nav.getByRole("button", { name: "New file" }).click();
  await page.locator('input[type="file"]').first().setInputFiles({ name: "gonzalez.txt", mimeType: "text/plain", buffer: Buffer.from(NOTE) });
  await page.locator(".review").waitFor();
  await removeAllReviewItems(page);
  await approve(page);
  await page.getByRole("button", { name: "I understand" }).click();
  await page.getByText("Everyone at Hill Street Clinic finds it in Shared files too.").waitFor();
  const save = async (on, press) => {
    const [file] = await Promise.all([on.waitForEvent("download"), press()]);
    return { name: file.suggestedFilename(), text: readFileSync(await file.path(), "utf-8") };
  };
  const coded = await save(page, () => page.getByRole("button", { name: "Download for AI" }).click());
  assert.match(coded.name, /^deidentified_\d{4}-\d\d-\d\d_0001\.txt$/);
  assert.ok(!/Gonzalez|4482913|555-0182/.test(coded.text));

  // The network goes away for a moment while a file is checked: the file is not given up, and opens once it is back.
  const LOST = { status: 503, json: { code: "clinic_unreachable", message: "The clinic's server does not answer." } };
  for (const files of [["one.txt"], ["two.txt", "three.txt"]]) {                       // opened at once, and followed in the list
    await nav.getByRole("button", { name: "New file" }).click();
    await page.route("**/v1/jobs/*", (r) => (r.request().method() === "GET" ? r.fulfill(LOST) : r.continue()));
    await page.locator('input[type="file"]').first().setInputFiles(files.map((name) => (
      { name, mimeType: "text/plain", buffer: Buffer.from("Assessment: gout; allopurinol 100 mg daily.\n") })));
    await page.getByText(LOST.json.message).first().waitFor();
    await page.waitForTimeout(1500);
    assert.equal(await page.locator(".item.refused").count(), 0);
    if (files.length === 1) await shot(page, "network-away");
    await page.unroute("**/v1/jobs/*");
    if (files.length === 1) await page.locator(".review").waitFor();
    else await page.locator(".recent .badge.busy").first().waitFor({ state: "detached" });
    assert.equal(await page.getByText(LOST.json.message).count(), 0);
  }

  // ---- Omar, in a browser on another computer.
  const browser = await playwright[browserName].launch();
  const visitor = async (login, code, tab) => {
    const on = await (await browser.newContext({ ignoreHTTPSErrors: true, acceptDownloads: true, viewport: { width: 1440, height: 900 } })).newPage();
    const seen = [];
    on.on("pageerror", (e) => seen.push(String(e)));
    on.on("console", (m) => m.type() === "error" && !m.text().startsWith("Failed to load resource") && seen.push(m.text()));
    errors.push(seen);
    await on.goto(`https://localhost:${hello.port}/`);
    await on.getByRole("heading", { name: "Sign in to Hill Street Clinic" }).waitFor();
    if (tab) await shot(on, "sign-in");
    assert.equal(await on.getByRole("button", { name: "Work on this computer only" }).count(), 0);   // a browser has none
    await on.getByRole("button", { name: "First time here, or a new phone?" }).click();
    await on.getByLabel("Login").fill(login);
    await on.getByLabel("First sign-in code").fill(code);
    await on.getByLabel("Choose a password (10 or more characters)").fill(PASSWORD);
    await on.getByLabel("Enter the password again").fill(PASSWORD);
    await on.getByRole("button", { name: "Continue", exact: true }).click();
    return { on, secret: await enrol(on) };
  };
  const { on: omar, secret: omarSecret } = await visitor("omar.diaz", omarCode, true);
  const omarNav = omar.locator("aside.sidebar nav");
  await omarNav.getByRole("button", { name: "Shared files" }).click();
  await omar.getByRole("searchbox").fill("gonzalez, maria");
  await omar.getByRole("cell", { name: "Maria Gonzalez" }).waitFor();
  assert.equal(await omar.locator("tbody tr").count(), 1);
  assert.ok(await omar.getByRole("cell", { name: "Sarah Lee" }).isVisible());
  await shot(omar, "shared-files");
  const restored = await save(omar, () => omar.getByRole("button", { name: "Download with real names" }).click());
  assert.ok(restored.name.startsWith("restored_") && /Maria Gonzalez/.test(restored.text) && /4482913/.test(restored.text));
  await omar.getByText(`Saved as ${restored.name}.`).waitFor();
  const original = await save(omar, () => omar.getByRole("button", { name: "Download the original" }).click());
  assert.match(original.name, /^original_\d{4}-\d\d-\d\d_0001\.txt$/);
  assert.equal(original.text, NOTE);
  await omar.getByText(`Saved as ${original.name}.`).waitFor();
  const again = await save(omar, () => omar.getByRole("button", { name: "Download for AI" }).click());
  assert.equal(again.text, coded.text);
  assert.equal(await omar.getByRole("button", { name: "Stop sharing" }).count(), 0);                // it is Sarah's
  await omar.getByRole("searchbox").fill("nobody");
  await omar.getByText("Nothing matches this search.").waitFor();
  await omar.getByRole("button", { name: "Clear the search" }).click();
  await omar.getByRole("cell", { name: "Maria Gonzalez" }).waitFor();

  // He restores an answer of the AI to Sarah's file: no PIN, his sign-in says he may.
  await omarNav.getByRole("button", { name: "Restore names" }).click();
  assert.equal(await omar.locator("[data-focus='pin']").count(), 0);
  await omar.getByLabel("AI answer").fill(`Dear ${coded.text.match(/\[PATIENT-\w{6}\]/)[0]}, your results are in. [PATIENT-000000]`);
  await omar.getByRole("button", { name: "Restore names" }).last().click();
  await omar.getByText("Dear Maria Gonzalez, your results are in.").waitFor();
  await omar.getByText("Not found in the clinic’s names: [PATIENT-000000].").waitFor();
  await shot(omar, "restore");
  await omar.reload();                                                          // the sign-in outlasts a reload
  await omarNav.getByRole("button", { name: "Shared files" }).waitFor();
  assert.equal(await omarNav.getByRole("button", { name: "People" }).count(), 0);

  // ---- Ann may check files and find coded ones, and sees no name anywhere.
  const { on: ann, secret: annSecret } = await visitor("ann.wu", annCode);
  await ann.getByRole("button", { name: "Check this text" }).waitFor();                            // New file offers only what the server answers her
  assert.equal(await ann.getByRole("button", { name: "Use an example" }).count(), 0);
  assert.equal(await ann.getByRole("button", { name: "Restore names" }).count(), 0);
  await ann.locator("aside.sidebar nav").getByRole("button", { name: "Shared files" }).click();
  await ann.getByRole("cell", { name: coded.name }).waitFor();
  assert.ok(!/Gonzalez/.test(await ann.locator("body").innerText()));
  await ann.setViewportSize({ width: 960, height: 540 });
  assert.deepEqual(await outside(ann), [0, 0]);
  await ann.setViewportSize({ width: 1440, height: 900 });
  assert.equal(await ann.getByRole("button", { name: "Download with real names" }).count(), 0);
  assert.equal(await ann.getByRole("button", { name: "Download the original" }).count(), 0);
  assert.equal(await ann.locator("aside.sidebar nav").getByRole("button", { name: "Restore names" }).count(), 0);

  // ---- Two people change the word lists: the word one adds is still there after the other saves lists read before it.
  const addWord = async (on, word, type) => {
    await on.getByLabel("Word or name to always replace").fill(word);
    await on.getByLabel("Replace it as").selectOption({ label: type });
    await on.locator("form.add-word").first().getByRole("button", { name: "Add" }).click();
    await on.locator(".words").getByText(word, { exact: true }).waitFor();
  };
  await omarNav.getByRole("button", { name: "Settings" }).click();
  await omar.getByLabel("Word or name to always replace").waitFor();
  await nav.getByRole("button", { name: "Settings" }).click();
  await addWord(page, "Tom Reed", "Patient name");
  await addWord(omar, "Bluebird House", "Employer or organization");
  await omar.locator(".words").getByText("Tom Reed", { exact: true }).waitFor();
  const annNav = ann.locator("aside.sidebar nav");
  await annNav.getByRole("button", { name: "Settings" }).click();
  await ann.locator(".words").getByText("Bluebird House", { exact: true }).waitFor();
  await ann.getByText("1 more are names, which your sign-in does not show.").waitFor();
  assert.ok(!/Tom Reed/.test(await ann.locator("body").innerText()));

  // Her list is old: another manager has taken a right from Ann since. Her tick gives Ann the one thing and not that right again.
  await page.route("**/v1/accounts", async (route) => {
    const response = await route.fetch();
    const { items } = await response.json();
    await route.fulfill({ response, json: { items: items.map((p) => (p.login === "ann.wu" ? { ...p, roles: ["check", "restore"] } : p)) } });
  }, { times: 1 });
  await nav.getByRole("button", { name: "People" }).click();
  await page.getByRole("row", { name: /Ann Wu/ }).click();
  const [given] = await Promise.all([page.waitForRequest((r) => r.method() === "PUT" && /\/v1\/accounts\//.test(r.url())),
    page.locator("aside.details").getByLabel("Manage the server").click()]);
  assert.deepEqual(given.postDataJSON(), { roles: ["check", "manage"] });
  await page.locator("aside.details").getByLabel("See real names").and(page.locator(":not(:checked)")).waitFor();
  await page.locator("aside.details").getByLabel("Manage the server").click();
  await page.locator("aside.details").getByLabel("Manage the server").and(page.locator(":not(:checked)")).waitFor();
  await ann.reload();
  await ann.getByRole("heading", { name: "Sign in to Hill Street Clinic" }).waitFor();      // a right was taken: she signs in again
  await ann.getByLabel("Login").fill("ann.wu");
  await ann.getByLabel("Password").fill(PASSWORD);
  await ann.getByLabel("Six digits from your authenticator app").fill(await digits(annSecret));
  await ann.getByRole("button", { name: "Sign in", exact: true }).click();
  await annNav.getByRole("button", { name: "Shared files" }).waitFor();

  // Something more to do does not sign a person out.
  await nav.getByRole("button", { name: "People" }).click();
  await page.getByRole("row", { name: /Ann Wu/ }).click();
  await page.locator("aside.details").getByLabel("See real names").click();
  await page.getByRole("row", { name: /Ann Wu.*see names/ }).waitFor();
  await ann.reload();
  await annNav.getByRole("button", { name: "Restore names" }).waitFor();
  await annNav.getByRole("button", { name: "Shared files" }).click();

  // ---- Sarah sees who did what; she stops Ann, who is out at her next step.
  await nav.getByRole("button", { name: "Activity" }).click();
  await page.getByRole("row", { name: /Omar Diaz.*Downloaded a shared file with real names/ }).waitFor();
  await page.getByRole("row", { name: /Omar Diaz.*Downloaded an original file/ }).waitFor();
  assert.ok(!/Gonzalez|PATIENT-/.test(await page.locator(".tablewrap").innerText()));
  await shot(page, "activity");
  await nav.getByRole("button", { name: "People" }).click();
  await page.getByRole("row", { name: /Ann Wu/ }).click();
  await page.getByRole("button", { name: "Stop their sign-in" }).click();
  await page.getByRole("row", { name: /Ann Wu.*Stopped/ }).waitFor();
  assert.equal(await page.getByRole("button", { name: "New first sign-in code" }).count(), 0);       // it would be refused
  await ann.getByRole("searchbox").fill("x");
  await ann.getByRole("heading", { name: "Sign in to Hill Street Clinic" }).waitFor();

  await nav.getByRole("button", { name: "Settings" }).click();
  assert.equal((await page.locator(".check-code").innerText()).trim(), hello.check_code);
  await shot(page, "settings");
  // Files are kept until somebody removes them; a clinic that wants a period can set one, and take it back (D-69).
  const all = page.getByRole("button", { name: "Keep until removed" }), after = page.getByRole("button", { name: "Delete after a time" });
  assert.equal(await all.getAttribute("aria-pressed"), "true");
  await after.click();
  await page.getByRole("spinbutton", { name: "Delete after a time" }).fill("30");
  await page.locator(".setting", { has: after }).getByRole("button", { name: "Save", exact: true }).click();
  await page.locator(".setting", { has: after }).getByRole("status").waitFor();
  await nav.getByRole("button", { name: "Shared files" }).click();
  await nav.getByRole("button", { name: "Settings" }).click();
  await page.locator(".setting", { has: after }).locator("input[type=number]").waitFor();
  assert.equal(await page.locator(".setting", { has: after }).locator("input[type=number]").inputValue(), "30");
  await all.click();
  await page.locator(".setting", { has: all }).getByRole("status").waitFor();
  assert.equal(await page.locator(".setting", { has: all }).locator("input[type=number]").count(), 0);

  // Both languages: nothing on the new screens is left untranslated or broken.
  await page.getByRole("radio", { name: "简体中文" }).click();
  await nav.getByRole("button", { name: "共享文件" }).click();
  await page.getByRole("button", { name: "下载原始文件" }).waitFor();
  await page.getByRole("button", { name: "下载含真实姓名的文件" }).waitFor();
  await shot(page, "shared-files-chinese");
  await nav.getByRole("button", { name: "设置" }).click();
  await page.getByRole("radio", { name: "English" }).click();

  // She stops sharing, signs out and in again, and goes back to the names of her own computer.
  await omarNav.getByRole("button", { name: "Shared files" }).click();
  await omar.getByRole("cell", { name: "Maria Gonzalez" }).waitFor();
  // A newer file of hers comes first in his list. The one he was shown stays picked: its name on the disk names no patient.
  await nav.getByRole("button", { name: "New file" }).click();
  const NOVAK = NOTE.replace("Maria Gonzalez", "Peter Novak").replace("4482913", "7719024");
  await page.locator('input[type="file"]').first().setInputFiles({ name: "novak.txt", mimeType: "text/plain", buffer: Buffer.from(NOVAK) });
  await page.locator(".review").waitFor();
  await removeAllReviewItems(page);
  await approve(page);
  await page.getByRole("button", { name: "I understand" }).click();
  // She closes the save window of the app: the file is not on her computer, and it is shared.
  await page.evaluate(() => { window.pywebview = { api: { save_file: async () => ({ saved: false }) } }; });
  await page.getByRole("button", { name: "Download for AI" }).click();
  await page.getByText("Not saved on this computer: the save window was closed. The file is in Shared files.").waitFor({ timeout: 10_000 });
  await page.evaluate(() => { delete window.pywebview; });
  const novak = await save(page, () => page.getByRole("button", { name: "Download for AI" }).click());
  await omar.evaluate(() => window.dispatchEvent(new Event("focus")));
  await omar.getByRole("cell", { name: "Peter Novak" }).waitFor();
  assert.equal((await save(omar, () => omar.getByRole("button", { name: "Download the original" }).click())).text, NOTE);
  await nav.getByRole("button", { name: "Shared files" }).click();
  await page.getByRole("cell", { name: "Maria Gonzalez" }).click();
  await page.getByRole("button", { name: "Stop sharing" }).click();
  await page.getByRole("button", { name: "Remove it" }).click();
  await page.getByText("The file is no longer shared.").waitFor();
  await omar.getByRole("button", { name: "Download for AI" }).click();               // Omar still had it on his screen
  await omar.getByText("That file is no longer shared.").waitFor();
  await omar.getByRole("cell", { name: "Maria Gonzalez" }).waitFor({ state: "detached" });
  assert.equal(await omar.getByRole("button", { name: "Download the original" }).count(), 0);        // not the next one's
  await omar.getByRole("cell", { name: "Peter Novak" }).click();
  await omar.getByRole("button", { name: "Download the original" }).waitFor();

  // He has a file of a patient open whose records she deletes. It says so at his next step, shows nothing of it any more, and
  // can be closed (R7.4).
  await omarNav.getByRole("button", { name: "New file" }).click();
  await omar.locator('input[type="file"]').first().setInputFiles({ name: "novak again.txt", mimeType: "text/plain", buffer: Buffer.from(NOVAK) });
  await omar.locator(".review").waitFor();
  await removeAllReviewItems(omar);
  await nav.getByRole("button", { name: "Settings" }).click();
  await page.locator(".delete-patient input").first().fill(novak.text.match(/\[PATIENT-\w{6}\]/)[0]);
  await page.locator(".delete-patient input[type=password]").fill(PASSWORD);
  await page.locator(".delete-patient input[type=checkbox]").check();
  await page.locator(".delete-patient button.danger").click();
  await page.getByText("Deleted: 1 shared files").waitFor();
  await omar.getByLabel("I know of no remaining information that could identify the patient.").check();
  await omar.getByRole("button", { name: "Approve", exact: true }).click();
  await omar.getByText("This file is no longer open.").waitFor();
  await omar.getByRole("button", { name: "Back to files" }).click({ timeout: 10_000 });
  assert.ok(!/Novak/i.test(await omar.locator("body").innerText()));
  await omarNav.getByRole("button", { name: "Shared files" }).click();
  await page.getByRole("button", { name: "Sign out" }).click();
  await page.getByLabel("Login").fill("sarah.lee");
  await page.getByLabel("Password").fill("not my password");
  await page.getByLabel("Six digits from your authenticator app").fill("000000");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await page.getByText("That did not match.").waitFor();
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByLabel("Six digits from your authenticator app").fill(await digits(sarahSecret));
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await nav.getByRole("button", { name: "Shared files" }).waitFor();
  await page.getByRole("button", { name: "Sign out" }).click();

  // The server goes off: the app says so, and offers this computer. A browser that signs out is told it was not heard.
  server.child.kill();
  await omar.getByRole("button", { name: "Sign out" }).click();
  await omar.getByText("The clinic’s server did not hear that you signed out.").waitFor();
  await page.getByLabel("Login").fill("sarah.lee");
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByLabel("Six digits from your authenticator app").fill("123456");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await page.getByText("The clinic's server does not answer.").waitFor();
  // On the server's own computer, as here, it says so; on any other one there is nothing to start.
  await page.route("**/v1/connection", (route) => route.fulfill({ json: { mode: "clinic", clinic: "Hill Street Clinic", address: "clinic-pc" } }));
  await page.reload();
  await page.getByText("ClinicSafeAI goes on as soon as it answers.").waitFor();
  assert.equal(await page.getByText("It runs on this computer").count(), 0);
  await page.unroute("**/v1/connection");
  await page.reload();
  await page.getByText("It runs on this computer").waitFor();
  assert.equal(await page.getByText("ClinicSafeAI goes on as soon as it answers.").count(), 0);
  await page.getByRole("heading", { name: "The clinic’s server does not answer" }).waitFor();
  await shot(page, "server-off");
  // Something else answers in its place: said as that, with what to do.
  await page.route("**/v1/session", (route) => (route.request().method() === "GET" ? route.fulfill({ status: 503, json: {
    code: "clinic_unreachable", message: "This is not the server this computer was connected to.", reasons: { other_server: 1 } } }) : route.continue()));
  await page.getByRole("heading", { name: "The clinic’s server could not be recognized" }).waitFor();
  await page.getByText("This is not the server this computer was connected to.").waitFor();
  await shot(page, "another-server");
  await page.unroute("**/v1/session");
  await page.getByRole("button", { name: "Work on this computer only" }).click();
  await page.getByRole("heading", { name: "Sign in", exact: true }).waitFor();                  // this computer's own (F-08)

  assert.ok(omarSecret !== sarahSecret);
  assert.deepEqual(errors.flat(), []);
  await browser.close();
  await sarahs.browser.close();
  console.log("e2e clinic passed");
} finally {
  server.child.kill();
  desk.child.kill();
}
process.exit(0);
