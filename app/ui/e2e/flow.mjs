// End-to-end test of the review screen against a real engine (R2.1-R2.7, R5.1-R5.7, R7.2, R7.3).
// Synthetic data only. Run from app/ui after `npm run build`:  npm run e2e
// Needs Playwright 1.63 with its Chromium (resolved from the global install), and the engine's
// Python environment (PYTHON, default ../../.venv/bin/python). SHOTS=<folder> saves screenshots.
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { mkdirSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");

const here = dirname(fileURLToPath(import.meta.url));
const root = join(here, "..", "..", "..");
const python = process.env.PYTHON ?? join(root, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
const shots = process.env.SHOTS;
if (shots) mkdirSync(shots, { recursive: true });

const NOTE = [
  "Patient: Mary Johnson  MRN: 4482913",
  "DOB: 03/14/1961  Phone: (419) 555-0182",
  "Johnson, Mary was seen for follow-up of seropositive RA.",
  "Spoke with her daughter alicia who manages meds.",
  "Lives near the Tamarack Inn; works at Ely Lumber Co.",
  "Her late husband was the town's only farrier.",
  "Mary will return in six weeks. Methotrexate 15 mg weekly.",
].join("\n");
const SEEDED = ["Mary", "Johnson", "4482913", "03/14/1961", "555-0182", "alicia", "Ely Lumber"];
const PIN = "246813";

function startEngine() {
  const args = [join(root, "tests", "e2e", "serve_e2e.py"), ...(process.env.E2E_MODELS ? ["--models"] : [])];
  const env = { ...process.env, ...(process.env.E2E_MODELS ? {} : { DEID_DEV_UNVERIFIED_MODELS: "1" }) };
  const child = spawn(python, args, { cwd: root, env, stdio: ["ignore", "pipe", "ignore"] });
  return new Promise((resolve, reject) => {
    let buf = "";
    const timer = setTimeout(() => reject(new Error("engine did not start in 180 s")), 180_000);
    child.stdout.on("data", (d) => {
      buf += d;
      const line = buf.split("\n")[0];
      if (buf.includes("\n")) {
        clearTimeout(timer);
        resolve({ child, hello: JSON.parse(line).clinicsafeai_engine });
      }
    });
    child.on("exit", (code) => reject(new Error(`engine exited with ${code}`)));
  });
}

let step = 0;
async function shot(page, name) {
  if (shots) await page.screenshot({ path: join(shots, `${String(++step).padStart(2, "0")}-${name}.png`), fullPage: false });
}

const { child, hello } = await startEngine();
const browser = await chromium.launch();
try {
  const context = await browser.newContext({ acceptDownloads: true, viewport: { width: 1440, height: 900 } });
  await context.grantPermissions(["clipboard-read", "clipboard-write"], { origin: `http://127.0.0.1:${hello.port}` });
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  // The browser also logs refused requests (the wrong PIN below is meant to be refused).
  page.on("console", (m) => m.type() === "error" && !m.text().startsWith("Failed to load resource") && errors.push(m.text()));
  const refused = [];
  page.on("response", (r) => r.status() >= 400 && refused.push(`${r.status()} ${new URL(r.url()).pathname}`));

  // Without the token the screen says where to open it; the API refuses.
  await page.goto(`http://127.0.0.1:${hello.port}/`);
  await page.getByText("Please open ClinicSafeAI from the address shown").waitFor();

  // R2.1 Home: drop zone and file picker; the token leaves the address bar.
  await page.goto(`http://127.0.0.1:${hello.port}/#token=${hello.token}`);
  await page.getByText("Drop a file here").waitFor();
  assert.ok(!page.url().includes("token"), "token removed from the address bar");
  await shot(page, "home");
  await page.setInputFiles("input[type=file]", {
    name: "johnson_mary_4482913.txt", mimeType: "text/plain", buffer: Buffer.from(NOTE, "utf-8"),
  });

  // R2.3-R2.6 Review: two panes, yellow items, "Needs your check".
  await page.locator(".review .badge").getByText("Needs your check").waitFor();
  const shared = page.locator(".cell.red");
  await shot(page, "review");
  const redactedText = (await shared.allInnerTexts()).join("\n");
  for (const value of ["Mary", "Johnson", "4482913", "555-0182", "Ely Lumber"]) {
    assert.ok(!redactedText.includes(value), `shared version hides ${value}`);
  }
  // The rules detector misses "Tamarack Inn"; the models may catch it. Either way, "farrier" (a rare
  // occupation, Safe Harbor R) is left for the reviewer to mark.
  const missed = redactedText.includes("Tamarack Inn") ? "Tamarack Inn" : "farrier";
  assert.ok(!redactedText.includes("alicia"), "a review item is hidden until decided");

  // R2.6 Resolve every review item with Remove.
  while ((await page.locator(".checklist button").count()) > 0) {
    await page.locator(".checklist button").first().click();
    await page.getByRole("button", { name: "Remove", exact: true }).click();
    await page.waitForTimeout(150);
  }
  await shot(page, "reviewed");

  // R2.7 Select missed text in the left pane and replace it.
  const selected = await page.evaluate((target) => {
    for (const el of document.querySelectorAll(".cell.orig [data-unit] [data-start]")) {
      const node = el.firstChild;
      const at = node?.textContent?.indexOf(target) ?? -1;
      if (!node || at < 0 || el.tagName === "MARK") continue;
      const range = document.createRange();
      range.setStart(node, at);
      range.setEnd(node, at + target.length);
      const sel = window.getSelection();
      sel.removeAllRanges();
      sel.addRange(range);
      el.closest(".scroll").dispatchEvent(new MouseEvent("mouseup", { bubbles: true }));
      return true;
    }
    return false;
  }, missed);
  assert.ok(selected, "selected the missed text");
  const addCard = page.locator(".card", { hasText: "Mark missed information" });
  await addCard.getByText(`“${missed}”`).waitFor();
  await addCard.locator("select").selectOption(missed === "farrier" ? "ID" : "ORGANIZATION");
  await shot(page, "add-missed");
  await addCard.getByRole("button", { name: "Replace it" }).click();
  await page.waitForFunction((t) => ![...document.querySelectorAll(".cell.red")].some((c) => c.textContent.includes(t)), missed);

  // R5.1 Approve with the attestation.
  await page.locator(".review .badge").getByText("Ready to share").waitFor();
  const approve = page.getByRole("button", { name: "Approve", exact: true });
  assert.ok(await approve.isDisabled(), "approve needs the attestation");
  await page.getByLabel("I know of no remaining information that could identify the patient.").check();
  await approve.click();
  await page.locator(".review .badge").getByText("Approved").waitFor();

  // R5.7 AI-service reminder before the first download, then R5.2-R5.4 download.
  await page.getByText("Business Associate Agreement").waitFor();
  await shot(page, "reminder");
  await page.getByRole("button", { name: "I understand" }).click();
  const [download] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("button", { name: "Download for AI" }).click(),
  ]);
  assert.match(download.suggestedFilename(), /^deidentified_\d{4}-\d{2}-\d{2}_\d{4}\.md$/, "neutral file name");
  const content = readFileSync(await download.path(), "utf-8");
  for (const value of [...SEEDED, missed]) assert.ok(!content.includes(value), `download hides ${value}`);
  const patient = content.match(/\[PATIENT-[0-9A-Z]{6}\]/g) ?? [];
  assert.ok(patient.length >= 3 && new Set(patient).size === 1, "one code for every mention of the patient");
  await page.getByText(/^Saved as deidentified_/).waitFor();
  await shot(page, "downloaded");

  // R5.6 Copy after approval, with the one-time clipboard note.
  await page.getByRole("button", { name: "Copy", exact: true }).click();
  await page.getByText(/clipboard history/).waitFor();

  // R7.2, R7.3 Restore names with the PIN.
  await page.getByRole("button", { name: "Restore names" }).first().click();
  const answer = `Summary for ${patient[0]}: continue methotrexate; recheck labs in 6 weeks. [PERSON-ZZZZZZ]`;
  await page.getByLabel("AI answer").fill(answer);
  await page.getByLabel("PIN").fill("000000");
  await page.locator(".restore").getByRole("button", { name: "Restore names" }).click();
  await page.getByText("That PIN was not accepted").waitFor();
  await page.getByLabel("PIN").fill(PIN);
  await page.locator(".restore").getByRole("button", { name: "Restore names" }).click();
  await page.locator("pre.result").getByText("Summary for Mary Johnson: continue methotrexate").waitFor();
  await page.getByText("Not found on this computer: [PERSON-ZZZZZZ]").waitFor();
  await shot(page, "restored");

  assert.deepEqual(errors, [], "no errors in the page");
  assert.deepEqual(refused, ["403 /v1/restore"], "only the wrong PIN was refused");
  console.log("e2e flow passed: upload, review, add missed, approve, download, copy, restore");
} finally {
  await browser.close();
  child.kill();
}
