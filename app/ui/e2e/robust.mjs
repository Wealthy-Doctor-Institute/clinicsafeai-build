// End-to-end test of what goes wrong in ordinary use, found in the audit of 2026-12-21 (D-56): a file
// dropped beside the drop area, more files than are taken at once, an item on another sheet of a
// workbook, a value far from its table, the next item after a decision, Undo of a remembered choice and
// of a word marked in hundreds of places, a change after Approve, a question before a file with
// decisions is discarded, and an engine that stops answering for a moment and for good. Synthetic data only.
// Run from app/ui after `npm run build`:  node e2e/robust.mjs   (SHOTS=<folder> saves screenshots)
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { approve, openBrowser, python, removeAllReviewItems, root, setUpVault, shooter, startEngine } from "./harness.mjs";

const dir = mkdtempSync(join(tmpdir(), "csa-robust-"));
execFileSync(python, ["-c", `
import sys
from tests.fixtures.synthetic.generate import _xl_cell, _xl_sheet, build_xlsx
def rows(*lines): return [(n, [_xl_cell(f"A{n}", text)], False) for n, text in lines]
one = _xl_sheet(rows((1, "Notes"), (2, "Seen with grace today.")))
two = _xl_sheet(rows((1, "Notes"), (2, "Seen with faith today."), (900000, "Seen with hope today.")))
open(sys.argv[1], "wb").write(build_xlsx([("One", one, False), ("Two", two, False)]))`, join(dir, "two.xlsx")], { cwd: root });

const text = (name, body) => ({ name, mimeType: "text/plain", buffer: Buffer.from(body) });
const shot = shooter("robust-");
const { child, hello } = await startEngine();
const { browser, page, errors } = await openBrowser(hello);
const list = page.locator(".checklist > li > button.item");
const hide = page.getByRole("button", { name: "Keep it hidden", exact: true });
const show = page.getByRole("button", { name: "Show it as written", exact: true });
const undo = page.locator(".history button").first();
const picked = page.locator(".cell.orig mark.sel");
const newFile = () => page.getByRole("button", { name: "New file" }).click();
const add = async (file) => {
  await newFile();
  await page.setInputFiles("input[type=file]", file);
  await page.locator(".review .badge").waitFor();
};
const idle = () => page.waitForFunction(() => !document.querySelector(".working"));

try {
  await page.goto(`http://127.0.0.1:${hello.port}/#token=${hello.token}`);
  await setUpVault(page);

  // -- a file dropped beside the drop area stays in the app ------------------------------------------------
  const kept = await page.evaluate(() => {
    const data = new DataTransfer();
    data.items.add(new File(["Patient: synthetic"], "note.txt"));
    return ["dragover", "drop"].map((type) => {
      const event = new DragEvent(type, { bubbles: true, cancelable: true, dataTransfer: data });
      document.querySelector(".sidebar").dispatchEvent(event);
      return event.defaultPrevented;
    });
  });
  assert.deepEqual(kept, [true, true], "the browser never gets a dropped file");

  // -- more files than are taken at once ---------------------------------------------------------------------
  await page.setInputFiles("input[type=file]", Array.from({ length: 53 }, (_, n) => text(`n${n}.txt`, `Visit ${n}: seen today.`)));
  await page.getByText("Not added: 3.").waitFor();
  await page.getByText("50 files added.").waitFor();
  await shot(page, "too-many");

  // -- an item on another sheet, and a value far from its table ------------------------------------------------
  await add(join(dir, "two.xlsx"));
  await list.filter({ hasText: "faith" }).click();
  await picked.getByText("faith").waitFor();                                   // its sheet came to the front
  assert.equal(await page.getByRole("tab", { name: "Two" }).getAttribute("aria-selected"), "true");
  await page.getByText("empty rows").first().waitFor();                        // 899,997 rows drawn as one line
  assert.ok(await page.locator(".cell.orig table.sheet tbody tr").count() < 10);
  await page.getByRole("tab", { name: "One" }).click();                    // the reader can still go elsewhere
  await page.locator(".cell.orig mark", { hasText: "grace" }).waitFor();
  assert.equal(await page.getByRole("tab", { name: "One" }).getAttribute("aria-selected"), "true");
  await shot(page, "sheets");
  await list.filter({ hasText: "grace" }).click();
  await hide.click();
  await picked.getByText("faith").waitFor();                                   // the next item, on the other sheet

  // -- the next item is the next one in the file, then the first one left -----------------------------------------
  await add(text("order.txt", ["grace", "faith", "hope", "joy"].map((w) => `Seen with ${w} today.`).join("\n")));
  await list.nth(2).click();
  await hide.click();
  await picked.getByText("joy").waitFor();
  await hide.click();
  await picked.getByText("grace").waitFor();

  // -- a remembered choice taken back is not used in the next file ---------------------------------------------------
  await page.getByLabel("Do the same in later files").check();
  await show.click();
  await page.getByText("Later files will do the same").waitFor();
  await undo.click();
  await page.getByText("Taken back:").waitFor();
  await add(text("next.txt", "Seen with grace today."));
  await list.filter({ hasText: "grace" }).waitFor();                           // asked, not shown

  // -- a word marked in hundreds of places, and one Undo ------------------------------------------------------------
  const rows = Array.from({ length: 600 }, (_, n) => `${4482913 + n},assigned to zorblat`);
  await add({ name: "queue.csv", mimeType: "text/csv", buffer: Buffer.from(`MRN,Notes\n${rows.join("\n")}\n`) });
  // The grid draws the rows in view only: every place is counted in the text, which has all of them.
  await page.getByRole("button", { name: "Text", exact: true }).click();
  const everyPlace = () => page.waitForFunction(() =>
    [...document.querySelectorAll(".cell.red .u")].filter((c) => c.textContent.includes("zorblat")).length === 600);
  await everyPlace();
  await page.evaluate(() => {
    const el = [...document.querySelectorAll(".cell.orig [data-unit] [data-start]")].find((e) => e.textContent.includes("zorblat"));
    const at = el.firstChild.textContent.indexOf("zorblat");
    const range = document.createRange();
    range.setStart(el.firstChild, at);
    range.setEnd(el.firstChild, at + 7);
    window.getSelection().removeAllRanges();
    window.getSelection().addRange(range);
    el.closest(".scroll").dispatchEvent(new MouseEvent("mouseup", { bubbles: true }));
  });
  await page.getByRole("dialog", { name: "Mark missed information" }).getByRole("button", { name: "Replace it" }).click();
  await page.waitForFunction(() => ![...document.querySelectorAll(".cell.red .u")].some((c) => c.textContent.includes("zorblat")));
  await undo.click();
  await everyPlace();
  await idle();

  // -- a change after Approve, and a question before decisions are thrown away -----------------------------------------
  await add(text("change.txt", "Patient: Maria Gonzalez\nHer daughter alicia drove her in."));
  await list.first().click();
  await show.click();
  await approve(page);
  await page.getByRole("button", { name: "Change this file" }).click();
  await page.getByText("You can change this file again.").waitFor();
  await page.locator(".cell.orig mark", { hasText: "alicia" }).click();
  await hide.click();
  await page.locator(".cell.red mark", { hasText: "[" }).nth(1).waitFor();
  assert.ok(!(await page.locator(".cell.red").allInnerTexts()).join(" ").includes("alicia"));
  await removeAllReviewItems(page);
  await approve(page);
  await page.getByRole("button", { name: "Discard", exact: true }).click();
  await page.getByText("Your decisions on it are not kept.").waitFor();
  await page.getByRole("button", { name: "Keep it open" }).click();
  await page.waitForFunction(() => document.activeElement?.textContent === "Discard");          // the focus goes back to where it was
  await page.locator(".review .badge").getByText("Approved").waitFor();
  await shot(page, "approved");

  // -- a long check says that the automatic lock stops it, once it has run a minute (SEC-7) -------------------------------
  const answering = (change) => async (route) => {
    try {
      const answer = await (await route.fetch()).json();
      await route.fulfill({ json: { ...answer, ...change() } });
    } catch { /* the page was loaded again meanwhile: nobody waits for this answer */ }
  };
  await newFile();
  await page.route(/\/v1\/jobs\/[^/]+$/, answering(() => ({ state: "PROCESSING", progress: { done: 3, total: 10 } })));
  await page.evaluate(() => {
    window.__timeout = window.setTimeout;
    window.setTimeout = (f, ms, ...rest) => window.__timeout(f, ms === 60_000 ? 1500 : ms, ...rest);     // the minute, made short
  });
  await page.locator(".recent .item").first().click();
  await page.getByText("Checking 30%").waitFor();
  const lockStops = page.getByText("ClinicSafeAI locks after 15 minutes without use, and that stops the check.");
  assert.equal(await lockStops.count(), 0, "not before the check has run a minute");
  await lockStops.waitFor();
  await page.evaluate(() => { window.setTimeout = window.__timeout; });
  await page.unrouteAll({ behavior: "ignoreErrors" });      // an answer may still be on its way
  await page.locator(".review .badge").getByText("Approved").waitFor();

  // -- the PIN screen opens while the models load: said as it is, and "Test mode" never by mistake (D-58) -----------------
  let models = { models_loading: true, models_verified: false };
  await page.route("**/v1/health", answering(() => models));
  await page.route(/\/v1\/jobs\/[^/]+$/, answering(() => ({ state: "PROCESSING", progress: { done: 0, total: 0 } })));
  await page.reload();
  await page.locator(".sidebar .starting", { hasText: "Getting ready" }).waitFor();
  assert.equal(await page.getByText("Test mode").count(), 0);
  await page.locator(".recent .item").first().click();
  await page.locator(".progress-card", { hasText: "Getting ready" }).waitFor();
  models = { models_loading: false, models_verified: true };
  await page.locator(".progress-card", { hasText: "Reading" }).waitFor();
  assert.equal(await page.locator(".starting").count() + await page.getByText("Test mode").count(), 0);
  await page.unrouteAll({ behavior: "ignoreErrors" });
  await page.locator(".review .badge").waitFor();

  // -- no answer for a moment, then for good -----------------------------------------------------------------------------
  await page.evaluate(() => { window.__fetch = window.fetch; window.fetch = () => Promise.reject(new TypeError("no answer")); });
  await page.evaluate(() => { window.__now = Date.now; Date.now = () => window.__now() + 61_000; });   // the once-a-minute call is due
  await page.mouse.move(400, 400);
  await page.getByRole("heading", { name: "ClinicSafeAI has stopped" }).waitFor();
  await page.evaluate(() => { window.fetch = window.__fetch; Date.now = window.__now; });
  await page.locator(".review .badge").getByText("Approved").waitFor();        // it goes on where it was
  child.kill("SIGKILL");                                                       // as after a crash
  await page.getByRole("button", { name: "History" }).click();
  await page.getByText(/lose this window and open ClinicSafeAI/).first().waitFor();
  await shot(page, "stopped");

  assert.deepEqual(errors, []);
  console.log("robust: all steps passed");
} finally {
  await browser.close();
  child.kill();
}
