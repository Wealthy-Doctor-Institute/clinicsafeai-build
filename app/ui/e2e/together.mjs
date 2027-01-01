// End-to-end test of a clinic that starts to work together (R1.3, D-65), from the screen alone: Sarah has used the app on
// one computer, makes it the clinic's server from Shared files, invites Omar, and brings her saved names over; Omar pastes
// the invitation in the app of another computer and restores a file she made before there was a server. Synthetic only.
// Run from app/ui after `npm run build`:  node e2e/together.mjs   (SHOTS=<folder> saves screenshots)
import assert from "node:assert/strict";
import { createHmac } from "node:crypto";
import { readFileSync } from "node:fs";

import { approve, browserName, openBrowser, PASSWORD as VAULT_PASSWORD, PIN, removeAllReviewItems, setUpVault, shooter, startEngine } from "./harness.mjs";

const PASSWORD = "correct horse 42";
const NOTE = "Patient: Rosa Delgado  MRN: 7731904\nDOB: 02/11/1958  Phone: (419) 555-0147\nAssessment: gout; allopurinol 100 mg daily.\n";
const shot = shooter("together-");

async function digits(secret) {
  const bits = [...secret].map((c) => "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567".indexOf(c).toString(2).padStart(5, "0")).join("");
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 30_000)));
  const mac = createHmac("sha1", Buffer.from(bits.match(/.{8}/g).map((b) => parseInt(b, 2)))).update(counter).digest();
  return String((mac.readUInt32BE(mac[19] & 15) & 0x7fffffff) % 1_000_000).padStart(6, "0");
}
const enrol = async (on) => {
  await on.getByRole("heading", { name: "Set up your authenticator app" }).waitFor();
  await on.getByRole("button", { name: "Can’t scan it?" }).click();
  const secret = (await on.locator(".qr .code").innerText()).replaceAll(" ", "");
  await on.getByLabel("Six digits from your authenticator app").fill(await digits(secret));
  await on.getByRole("button", { name: "Finish" }).click();
};
const choosePassword = async (on) => {
  await on.getByLabel("Choose a password (10 or more characters)").fill(PASSWORD);
  await on.getByLabel("Enter the password again").fill(PASSWORD);
  await on.getByRole("button", { name: "Continue", exact: true }).click();
};

/** Its server is on this computer, and each case below answers for it in its own words. */
const answers = (page, now) => Promise.all([
  page.route("**/v1/session", (r) => r.fulfill(now.session())),
  page.route("**/v1/connection", (r) => (r.request().method() === "DELETE" ? now.leave(r)
    : r.request().method() === "PUT" ? now.join(r) : r.fulfill({ json: { mode: "clinic", clinic: "Lake Clinic", address: "clinic-pc", here: true } }))),
  page.route("**/v1/connection/server", (r) => {
    if (r.request().method() === "POST") now.setup = { state: "copying" };
    return r.fulfill({ json: { available: true, ...now.setup } });
  }),
]);
const GONE = { status: 503, json: { code: "clinic_unreachable", message: "The clinic's server does not answer." } };
const OTHER = { status: 409, json: { code: "clinic_other_version", message: "The clinic's server has another version of ClinicSafeAI." } };
const DONE = { state: "done", address: "localhost", check_code: "AAAA-BBBB-CCCC-DDDD" };

/** What can go wrong with the server on this computer (D-65), each in a page of its own. */
const cases = {
  "a computer that was never set up becomes the server, without a PIN of its own": async (page, open) => {
    await open();
    await page.getByRole("heading", { name: "Set up ClinicSafeAI" }).waitFor();
    await page.getByRole("button", { name: "Use the clinic’s server" }).click();
    await page.getByLabel("Paste the invitation you were given").waitFor();                             // to connect, or
    await page.getByRole("heading", { name: "Make this computer the clinic's server" }).waitFor();      // to be it
    await shot(page, "either-way");
    await page.getByRole("button", { name: "Back" }).click();
    await page.getByRole("heading", { name: "Set up ClinicSafeAI" }).waitFor();
    await page.getByRole("button", { name: "Use the clinic’s server" }).click();
    await page.getByRole("button", { name: "Set it up" }).click();
    await page.getByText("Permission was not given. Nothing was changed.").waitFor();
    await page.getByRole("button", { name: "Try again" }).click();
    await page.getByRole("heading", { name: "Set up your clinic’s server" }).waitFor();
    assert.equal(await page.getByLabel("Set-up code, shown when the server was installed").count(), 0);
  },
  "an update takes the server away: its steps stay, a failure is told, and the next try brings it back": async (page, open) => {
    const now = { setup: DONE, session: () => OTHER, join: (r) => r.fulfill({ json: { mode: "clinic" } }) };     // `done`: of its first set-up
    await answers(page, now);
    await open();
    await page.getByRole("button", { name: "Update the server on this computer" }).click();
    await page.locator(".server-steps").waitFor();
    now.session = () => GONE;
    await page.waitForTimeout(4000);                                                   // longer than the app waits to ask again
    assert.equal(await page.locator(".server-steps").count(), 1);
    now.setup = { state: "failed", message: "The server is installed and does not start." };
    await page.getByRole("alert").getByText("The server is installed and does not start.").waitFor();
    await page.getByRole("heading", { name: "The clinic’s server does not answer" }).waitFor();
    assert.equal(await page.getByRole("alert").count(), 1);                            // still said when it was looked at again
    await shot(page, "update-failed");
    await page.getByRole("button", { name: "Try again" }).click();
    await page.locator(".server-steps").waitFor();
    now.session = () => ({ json: { mode: "clinic", state: "signed_out", clinic: "Lake Clinic" } });
    now.setup = DONE;
    await page.getByRole("heading", { name: "Sign in to Lake Clinic" }).waitFor();
  },
  "the server on this computer stopped: it is started again from here": async (page, open) => {
    const now = { setup: DONE, session: () => GONE, join: (r) => r.fulfill(GONE) };
    await answers(page, now);
    await open();
    await page.getByText("It runs on this computer").waitFor();
    assert.equal(await page.getByText("The server on this computer is ready.").count(), 0);
    await shot(page, "server-here-gone");
    await page.getByRole("button", { name: "Start the server on this computer again" }).click();
    await page.locator(".server-steps").waitFor();
    now.setup = DONE;
    await page.getByRole("alert").getByText("The clinic's server does not answer.").waitFor();       // set up, and not to be reached
    await page.getByRole("button", { name: "Start the server on this computer again" }).waitFor();
    now.session = () => ({ json: { mode: "clinic", state: "signed_out", clinic: "Lake Clinic" } });
    await page.getByRole("heading", { name: "Sign in to Lake Clinic" }).waitFor();                   // it goes on as soon as it answers
  },
  "a set-up code the server refuses is asked for again": async (page, open) => {
    const old = "OLD0-OLD0-OLD0-OLD0";
    await answers(page, { setup: { ...DONE, setup_code: old }, session: () => ({ json: { mode: "clinic", state: "not_set_up", clinic: "" } }) });
    await page.route("**/v1/clinic/setup", (r) => (r.request().postDataJSON().setup_code === old
      ? r.fulfill({ status: 403, json: { code: "setup_refused", message: "That set-up code did not work." } })
      : r.fulfill({ json: { enrolment: "e", secret: "ABCDEFGH", picture: "data:image/gif;base64,R0lGODlhAQABAAAAACw=" } })));
    await open();
    const code = page.getByLabel("Set-up code, shown when the server was installed");
    await page.getByLabel("Name of the clinic").fill("Lake Clinic");
    await page.getByLabel("Your name").fill("Dr. Priya Nair");
    await page.getByLabel("Your login").fill("priya.nair");
    assert.equal(await code.count(), 0);
    await choosePassword(page);
    await page.getByRole("alert").getByText("That set-up code did not work.").waitFor();
    await code.waitFor();
    assert.equal(await code.inputValue(), "");
    assert.equal(await page.getByLabel("Name of the clinic").inputValue(), "Lake Clinic");
    await page.getByRole("button", { name: "Get the code from this computer" }).waitFor();
    await shot(page, "code-refused");
    await code.fill("NEW1-NEW1-NEW1-NEW1");
    await page.getByRole("button", { name: "Continue", exact: true }).click();
    await page.getByRole("heading", { name: "Set up your authenticator app" }).waitFor();
  },
  "leaving a server that is gone: what is typed meanwhile stays": async (page, open) => {
    let left = false, answered = false;
    const now = { setup: { state: "none" }, session: () => (left ? { json: { mode: "computer" } } : GONE),
      leave: async (r) => {                                                            // the engine has left, and still says goodbye
        const response = await r.fetch();
        left = true;
        await new Promise((ok) => setTimeout(ok, 8000));
        await r.fulfill({ response });
        answered = true;
      } };
    await answers(page, now);
    await open();
    await page.getByRole("button", { name: "Work on this computer only" }).click();
    await setUpVault(page);
    await page.locator("textarea").first().fill("Patient: Rosa Delgado");
    assert.ok(!answered);
    while (!answered) await page.waitForTimeout(200);
    await page.waitForTimeout(1000);
    assert.equal(await page.locator("textarea").first().inputValue(), "Patient: Rosa Delgado");
  },
  "a server that was set up and is gone: it can be set up again": async (page, open) => {
    const now = { setup: DONE, session: () => ({ json: { mode: "computer" } }), join: (r) => r.fulfill(GONE) };
    await answers(page, now);
    await open();
    await page.locator("aside.sidebar nav").getByRole("button", { name: "People" }).click();
    const here = page.locator(".ways .panel").first();
    await here.getByRole("button", { name: "Connect", exact: true }).click();
    await here.getByRole("alert").getByText("The clinic's server does not answer.").waitFor();
    await shot(page, "set-up-and-gone");
    await here.getByRole("button", { name: "Set it up" }).click();
    await here.locator(".server-steps").waitFor();
  },
};

const running = [];                                            // never more than two computers at a time: each takes its memory
const start = async (...how) => {
  const engine = await startEngine(...how);
  running.push(engine.child);
  return engine;
};
const stop = () => running.splice(0).forEach((child) => child.kill());

const first = await start(["--server-setup"]);
const second = await start([], { models: false });
try {
  const sarahs = await openBrowser(first.hello);
  const { page } = sarahs;
  const nav = page.locator("aside.sidebar nav");
  const go = (name) => nav.getByRole("button", { name, exact: true }).click();
  await page.goto(`http://127.0.0.1:${first.hello.port}/#token=${first.hello.token}`);
  await setUpVault(page);

  // ---- One computer: a file with codes of this computer's own, saved before there is a server.
  await page.locator('input[type="file"]').first().setInputFiles({ name: "delgado.txt", mimeType: "text/plain", buffer: Buffer.from(NOTE) });
  await page.locator(".review").waitFor();
  await removeAllReviewItems(page);
  await approve(page);
  await page.getByRole("button", { name: "I understand" }).click();
  const [file] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Download for AI" }).click()]);
  const coded = readFileSync(await file.path(), "utf-8");
  assert.ok(!/Delgado|7731904/.test(coded) && /\[PATIENT-\w{6}\]/.test(coded));

  // ---- Shared files and People are there, and say how to have them.
  await go("People");
  await page.getByRole("heading", { name: "People" }).waitFor();
  await page.getByText("Each person signs in with a login of their own").waitFor();
  await shot(page, "people-before");
  await page.keyboard.press("Control+3");
  await page.getByRole("heading", { name: "Shared files" }).waitFor();
  await page.getByText("One file is open. It is closed when this computer connects.").waitFor();
  await shot(page, "shared-before");
  await page.getByRole("button", { name: "Connect", exact: true }).click();                 // the other way in, and back
  await page.getByRole("heading", { name: "Use the clinic’s server" }).waitFor();
  await page.getByRole("button", { name: "Back" }).click();
  if (await page.getByRole("heading", { name: "ClinicSafeAI is locked" }).count()) {
    await page.locator("[data-focus='pin'], input[type='password']").first().fill(PIN);
    await page.getByRole("button", { name: "Unlock", exact: true }).click();
  }
  await go("Shared files");

  // ---- She sets it up. The first time she says no to Windows.
  await page.getByRole("button", { name: "Set it up" }).click();
  // WebKit stands for the app on a Mac, which asks for no permission.
  const asks = await page.evaluate(() => !/Mac/.test(navigator.userAgent));
  if (asks) await page.getByText("Windows asks for your permission").waitFor();
  await page.getByText("Permission was not given. Nothing was changed.").waitFor();
  await page.getByRole("button", { name: "Try again" }).click();
  await page.locator(".server-steps li.now", { hasText: "Copying ClinicSafeAI" }).waitFor();
  await shot(page, "copying");
  await page.locator(".server-steps li.now", { hasText: "Starting the server" }).waitFor();
  await page.getByRole("heading", { name: "Set up your clinic’s server" }).waitFor();
  assert.equal(await page.getByLabel("Set-up code, shown when the server was installed").count(), 0);     // it knows it
  await page.getByLabel("Name of the clinic").fill("Hill Street Clinic");
  await page.getByLabel("Your name").fill("Dr. Sarah Lee");
  await page.getByLabel("Your login").fill("sarah.lee");
  await shot(page, "set-up");
  await choosePassword(page);
  await enrol(page);
  await page.getByLabel("I have stored the recovery passphrase somewhere safe.").check();
  await page.getByRole("button", { name: "Continue" }).click();

  // ---- The app opens on People, and she invites Omar.
  await page.getByRole("heading", { name: "People" }).waitFor();
  await page.getByRole("button", { name: "Add a person" }).first().click();
  await page.getByLabel("Name", { exact: true }).fill("Omar Diaz");
  await page.getByLabel("Login", { exact: true }).fill("omar.diaz");
  await page.locator("form").getByRole("button", { name: "Add a person" }).click();
  await page.getByRole("heading", { name: "ClinicSafeAI invitation for Omar Diaz" }).waitFor();
  await page.evaluate(() => {                                                      // no browser lets a test read what was copied
    navigator.clipboard.writeText = (text) => { window.copied = text; return Promise.resolve(); };
  });
  await page.getByRole("button", { name: "Copy the invitation" }).click();
  await page.getByText("Copied.").waitFor();
  await shot(page, "invitation");
  const written = await page.evaluate(() => window.copied);
  assert.equal(written.split("\n").length, 5);
  // The server's own name and number are of the clinic's network; in this test both computers are one.
  const invitation = written.replace(/(?<=Server address: ).*/, `no-such-pc.invalid, localhost:${/:(\d+)/.exec(written)[1]}`);
  await page.getByRole("row", { name: /Omar Diaz.*Not signed in yet/ }).waitFor();
  await page.getByRole("button", { name: "Done" }).click();

  // ---- She brings the names of before over.
  await go("Shared files");
  await page.getByRole("button", { name: "Bring over the names saved on this computer" }).click();
  await page.getByLabel("This computer's password").fill("another password");
  await page.getByRole("button", { name: "Bring them over" }).click();
  await page.getByText("That password was not accepted.").waitFor();
  await page.getByLabel("This computer's password").fill(VAULT_PASSWORD);
  await page.getByRole("button", { name: "Bring them over" }).click();
  await page.getByText(/\d+ names and numbers were added to the clinic's\./).waitFor();
  await shot(page, "names");
  await page.route("**/v1/connection/names", (r) => r.fulfill({ json: { added: 5, already: 0, left: 0, deleted: 2, clashes: [] } }), { times: 1 });
  await page.getByLabel("This computer's password").fill(VAULT_PASSWORD);
  await page.getByRole("button", { name: "Bring them over" }).click();
  await page.getByText("2 were left out: their patients were deleted at the clinic.").waitFor();

  // ---- Omar, in the app of another computer that was never set up: the invitation is all he needs.
  const omars = await openBrowser(second.hello);
  const omar = omars.page;
  await omar.goto(`http://127.0.0.1:${second.hello.port}/#token=${second.hello.token}`);
  await omar.getByRole("button", { name: "Use the clinic’s server" }).click();
  await omar.getByLabel("Paste the invitation you were given").fill(invitation.split("\n").slice(0, 3).join("\n"));
  await omar.getByText("This is not a whole invitation.").waitFor();
  assert.ok(await omar.getByRole("button", { name: "Connect", exact: true }).isDisabled());
  await omar.getByLabel("Paste the invitation you were given").fill(`Hi Omar,\n\n${invitation}\n\nSarah`);
  await omar.getByText("✓ For omar.diaz").waitFor();
  await shot(omar, "connect");
  await omar.getByRole("button", { name: "Connect", exact: true }).click();
  await omar.getByRole("heading", { name: "Your first sign-in" }).waitFor();
  assert.equal(await omar.getByLabel("Login").inputValue(), "omar.diaz");
  assert.match(await omar.getByLabel("First sign-in code").inputValue(), /^\w{4}(-\w{4}){3}$/);
  await choosePassword(omar);
  await enrol(omar);
  const his = omar.locator("aside.sidebar nav");
  await his.getByRole("button", { name: "Restore names" }).click();
  await omar.getByLabel("AI answer").fill(`Plan for ${coded.match(/\[PATIENT-\w{6}\]/)[0]}, record ${coded.match(/\[MRN-\w{6}\]/)[0]}`);
  await omar.getByRole("button", { name: "Restore names" }).last().click();
  await omar.getByText("Plan for Rosa Delgado, record 7731904").waitFor();
  assert.equal(await omar.locator("body").getByText("Names saved on this computer").count(), 0);
  await his.getByRole("button", { name: "Settings" }).click();
  await omar.getByRole("button", { name: "Change password" }).waitFor();
  assert.equal(await omar.getByLabel("This computer's password").count(), 0);                       // nothing is saved on his

  assert.deepEqual([...sarahs.errors, ...omars.errors], []);
  await sarahs.browser.close();
  await omars.browser.close();

  // ---- What the review found: the set-up goes on while she looks at another page; the app is closed before the first set-up;
  // the app gets another version than the server on the same computer. Priya's computer, with a server of its own.
  stop();
  const third = await start(["--server-setup"], { models: false });
  const priyas = await openBrowser(third.hello);
  const priya = priyas.page;
  const hers = priya.locator("aside.sidebar nav");
  await priya.goto(`http://127.0.0.1:${third.hello.port}/#token=${third.hello.token}`);
  await setUpVault(priya);
  await hers.getByRole("button", { name: "People" }).click();
  await priya.getByRole("button", { name: "Set it up" }).click();
  await priya.getByText("Permission was not given. Nothing was changed.").waitFor();
  await priya.getByRole("button", { name: "Try again" }).click();
  await priya.locator(".server-steps li.now", { hasText: "Copying ClinicSafeAI" }).waitFor();
  await hers.getByRole("button", { name: "Dashboard" }).click();
  await priya.waitForTimeout(6000);
  await hers.getByRole("button", { name: "People" }).click();
  await priya.getByText("The server on this computer is ready.").waitFor();
  assert.equal(await priya.getByRole("button", { name: "Set it up" }).count(), 0);
  await priya.locator(".ways .panel").first().getByRole("button", { name: "Connect", exact: true }).click();
  await priya.getByRole("heading", { name: "Set up your clinic’s server" }).waitFor();
  assert.equal(await priya.getByLabel("Set-up code, shown when the server was installed").count(), 0);

  // An app that was closed and opened again knows no code: it is asked for on the same screen.
  let forgotten = true;
  await priya.route("**/v1/connection/server", async (route) => {
    if (route.request().method() === "POST") forgotten = false;
    if (forgotten) await route.fulfill({ json: { available: true, state: "none" } });
    else await route.continue();
  });
  await priya.reload();
  await priya.getByLabel("Set-up code, shown when the server was installed").waitFor();
  await priya.getByRole("button", { name: "Get the code from this computer" }).click();
  await priya.getByLabel("Set-up code, shown when the server was installed").waitFor({ state: "detached" });
  await priya.getByLabel("Name of the clinic").fill("Lake Clinic");
  await priya.getByLabel("Your name").fill("Dr. Priya Nair");
  await priya.getByLabel("Your login").fill("priya.nair");
  await choosePassword(priya);
  await enrol(priya);
  await priya.getByLabel("I have stored the recovery passphrase somewhere safe.").check();
  await priya.getByRole("button", { name: "Continue" }).click();
  await priya.getByRole("heading", { name: "People" }).waitFor();
  await priya.getByRole("button", { name: "Sign out" }).click();
  await priya.getByRole("heading", { name: "Sign in to Lake Clinic" }).waitFor();

  // Another version: this computer updates its own server, and she signs in as always, not for the first time.
  let older = true;
  forgotten = true;
  await priya.route("**/v1/session", (route) => (older
    ? route.fulfill({ status: 409, json: { code: "clinic_other_version", message: "The clinic's server has another version of ClinicSafeAI." } })
    : route.continue()));
  await priya.reload();
  await priya.getByRole("heading", { name: "Another version is on the server" }).waitFor();
  await priya.getByRole("button", { name: "Update the server on this computer" }).click();
  await priya.locator(".server-steps").waitFor();
  older = false;
  await priya.getByRole("heading", { name: "Sign in to Lake Clinic" }).waitFor();
  assert.deepEqual(priyas.errors, []);
  await priyas.browser.close();

  stop();
  const fourth = await start(["--server-setup"], { models: false });
  for (const [name, check] of Object.entries(cases)) {
    const { browser, page: own, errors } = await openBrowser(fourth.hello);
    await check(own, () => own.goto(`http://127.0.0.1:${fourth.hello.port}/#token=${fourth.hello.token}`));
    assert.deepEqual(errors, [], name);
    await browser.close();
  }
  console.log(`e2e together passed (${browserName})`);
} finally {
  stop();
}
process.exit(0);
