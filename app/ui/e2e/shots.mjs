// Photographs every screen and every state a physician meets, for looking at the layout, and counts the
// words on each. Not a test. Synthetic files only.
//   python scripts/make_demo_files.py --out demo_files
//   cd app/ui && npm run build && DEMO=../../demo_files SHOTS=<folder> node e2e/shots.mjs
// E2E_MODELS=1 with DEID_MODELS_DIR uses the models; WIDTH and HEIGHT set the window (1440 by 900).
import { mkdirSync, readdirSync } from "node:fs";
import { join } from "node:path";

import { openBrowser, PASSWORD, PIN, removeAllReviewItems, startEngine } from "./harness.mjs";

const demo = process.env.DEMO;
const out = process.env.SHOTS;
if (!demo || !out) throw new Error("DEMO and SHOTS name the folder of files and the folder for the pictures");
mkdirSync(out, { recursive: true });
const file = (start) => join(demo, readdirSync(demo).find((n) => n.startsWith(`${start} `)));
// An invented note with several things to check: a lower-case name in five places, words that can be
// names, and an eponym the stand-in second check reports.
const NOTE = [
  "Patient: Mary Johnson  MRN: 4482913", "DOB: 03/14/1961  Phone: (419) 555-0182",
  "Johnson, Mary was seen for follow-up of seropositive RA.",
  "Spoke with her daughter alicia, who manages her medicines.", "Her daughter alicia drove her in today.",
  "Seen with grace and her sister nayeli.", "Plan reviewed with her daughter alicia; her daughter alicia agrees.",
  "Lives near the Tamarack Inn; works at Ely Lumber Co.", "Her late husband was the town's only farrier.",
  "Exam notable for Heberden nodes.", "Lewis drain pulled yesterday.", "Methotrexate 15 mg weekly. Mary will return in six weeks; her daughter alicia will call.",
].join("\n");

const { child, hello } = await startEngine(process.env.E2E_MODELS ? [] : ["--second-check", "Heberden"]);     // without the models, one question to show
const { browser, page, errors } = await openBrowser(hello);
await page.setViewportSize({ width: Number(process.env.WIDTH ?? 1440), height: Number(process.env.HEIGHT ?? 900) });

// The words of the interface on the whole screen: what the file itself says (the text, the sheet's cells,
// the picked item's words, a restored answer) is left out, so a longer file does not count as a longer screen.
const words = {};
const countWords = () => {
  const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  let count = 0;
  for (let node = walk.nextNode(); node; node = walk.nextNode()) {
    const el = node.parentElement;
    if (!el || el.closest(".u, table.sheet, .quote, pre.result, option, script, style, [aria-hidden='true']")) continue;
    if (!el.checkVisibility({ visibilityProperty: true }) || !el.getClientRects().length) continue;
    count += (node.textContent.match(/[\p{L}\p{N}][\p{L}\p{N}'’.,:/%-]*/gu) ?? []).length;
  }
  for (const s of document.querySelectorAll("select")) if (s.getClientRects().length) count += (s.selectedOptions[0]?.textContent.match(/[\p{L}\p{N}]+/gu) ?? []).length;
  for (const i of document.querySelectorAll("input, textarea")) if (!i.value && i.getClientRects().length) count += (i.placeholder?.match(/[\p{L}\p{N}]+/gu) ?? []).length;
  return count;
};
const shot = async (number, name, still = true) => {
  if (still) await page.mouse.move(2, 2);
  await page.waitForTimeout(350);
  await page.screenshot({ path: join(out, `${String(number).padStart(2, "0")}-${name}.png`) });
  words[name] = await page.evaluate(countWords);
};
const nav = (name) => page.locator("aside.sidebar nav").getByRole("button", { name, exact: true }).click();
const add = async (path) => {
  await nav("New file");
  await page.setInputFiles("input[type=file]", path);
  await page.locator(".review .badge").waitFor({ timeout: 300_000 });
};
/** Selects `text` on one side of the document and lets the mouse go there, as a reviewer does. */
const select = (side, text) => page.evaluate(([where, target]) => {
  const el = [...document.querySelectorAll(`.cell.${where} .u [data-start]`)].find((e) => e.firstChild?.textContent.includes(target));
  const at = el.firstChild.textContent.indexOf(target);
  const range = document.createRange();
  range.setStart(el.firstChild, at);
  range.setEnd(el.firstChild, at + target.length);
  window.getSelection().removeAllRanges();
  window.getSelection().addRange(range);
  el.dispatchEvent(new MouseEvent("mouseup", { bubbles: true }));
}, [side, text]);
/** The next answer to `what` is `body` instead of the engine's. */
const answer = (what, status, body) => page.route(what, (route) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) }), { times: 1 });

try {
  await page.goto(`http://127.0.0.1:${hello.port}/#token=${hello.token}`);
  await page.getByRole("heading", { name: "Set up ClinicSafeAI" }).waitFor();
  await shot(1, "set-up");
  const typed = page.locator("form input[type=password]");
  await typed.nth(0).fill(PASSWORD);
  await typed.nth(1).fill(PASSWORD);
  await page.locator("form button[type=submit]").click();
  await page.getByLabel(/^Choose a PIN/).fill(PIN);
  await page.locator("form button[type=submit]").click();
  await page.locator("p.passphrase").waitFor();
  await shot(2, "passphrase");
  await page.locator("input[type=checkbox]").check();
  await page.getByRole("button", { name: "Continue" }).click();
  await page.locator(".drop").waitFor();
  await shot(3, "new-file");
  await page.getByRole("button", { name: "Use an example" }).click();
  await shot(4, "paste");

  await add(file(1));
  await shot(5, "review-note");
  await page.locator(".cell.red mark").first().click();
  await shot(6, "review-replaced-item");
  await add(file(4));
  await shot(7, "review-sheet");
  await add(file(5));
  await page.locator(".page-frame.shared img").first().waitFor();
  await shot(8, "review-pdf");
  await add(file(7));
  await shot(9, "review-blocked");

  // -- a file with items to check -----------------------------------------------------------------------------
  await add({ name: "Visit note.txt", mimeType: "text/plain", buffer: Buffer.from(NOTE) });
  await shot(25, "item-picked");
  await page.keyboard.press("Escape");
  await shot(24, "items-to-check");
  await select("orig", "farrier");
  await page.getByRole("dialog").waitFor();
  await shot(26, "mark-missed-word");
  await page.keyboard.press("Escape");
  await select("red", "the town's only");
  await page.getByRole("dialog").waitFor();
  await shot(27, "change-wording");
  await page.keyboard.press("Escape");
  await page.locator(".checklist button.item").first().click();
  await page.getByRole("button", { name: "Keep it hidden", exact: true }).click();
  await page.locator(".side-foot .banner").waitFor();
  await shot(28, "after-a-decision");
  await answer("**/findings/*", 500, { code: "internal_error", message: "Something went wrong while checking this file. Please try again or contact support." });
  await page.getByRole("button", { name: "Keep it hidden", exact: true }).click();
  await page.locator(".side-foot .banner.stop").waitFor();
  await shot(29, "error");
  await page.getByRole("button", { name: "Discard", exact: true }).click();
  await page.getByText("Your decisions on it are not kept.").waitFor();
  await shot(30, "discard-question");
  await page.getByRole("button", { name: "Keep it open" }).click();
  const jobId = await page.evaluate(() => JSON.parse(sessionStorage.getItem("clinicsafeai.open-files"))[0].id);
  const job = await page.evaluate(async (id) => (await fetch(`/v1/jobs/${id}`, { headers: { Authorization: `Bearer ${sessionStorage.getItem("clinicsafeai.token")}` } })).json(), jobId);
  await page.getByRole("button", { name: "← All files" }).click();
  await answer(`**/v1/jobs/${jobId}`, 200, { ...job, state: "PROCESSING", progress: { done: 45, total: 100 } });
  await page.locator(".recent .item").first().click();
  await page.locator(".progress-card").waitFor();
  await page.screenshot({ path: join(out, "31-checking.png") });
  words.checking = await page.evaluate(countWords);
  await page.locator(".recent .item, .review .badge").first().waitFor();

  // The same, a minute later: the page's own clock is moved on, the engine keeps answering "still checking".
  const still = (route) => route.fulfill({ status: 200, contentType: "application/json",
    body: JSON.stringify({ ...job, state: "PROCESSING", progress: { done: 62, total: 100 } }) });
  await page.keyboard.press("Control+1");
  await page.route(`**/v1/jobs/${jobId}`, still);
  await page.evaluate(() => {
    window.__timeout = window.setTimeout;
    window.setTimeout = (f, ms, ...rest) => window.__timeout(f, ms === 60_000 ? 200 : ms, ...rest);
  });
  await page.locator(".recent .item").first().click();
  await page.getByText("and that stops the check.").waitFor();
  await shot(38, "checking-long");
  await page.evaluate(() => { window.setTimeout = window.__timeout; });
  await page.unroute(`**/v1/jobs/${jobId}`, still);
  await page.locator(".review .badge").waitFor();

  await add(file(3));
  await shot(10, "review-word");
  await removeAllReviewItems(page);
  await page.locator(".attest input").check();
  await shot(11, "approve");
  await page.getByRole("button", { name: "Approve", exact: true }).click();
  await page.locator("[data-focus='share']").waitFor();
  await shot(12, "share-reminder");
  await page.locator("button[data-focus='share']").click();
  await page.locator("select[data-focus='share']").waitFor();
  await shot(13, "share");
  const code = await page.locator(".cell.red mark").first().innerText();
  await page.getByRole("button", { name: "Report", exact: true }).click();
  await page.locator(".report-pane").waitFor();
  await shot(14, "report");

  await nav("New file");
  await shot(15, "new-file-with-files");
  await nav("Dashboard");
  await page.locator(".work").waitFor();
  await shot(40, "dashboard");
  await nav("Shared files");
  await page.locator(".clinic-map").waitFor();
  await shot(41, "shared-files-without-a-server");
  await nav("History");
  await page.locator("table.data tbody tr").first().waitFor();
  await shot(16, "history");
  // The same screen after a month of work: invented records.
  const month = Array.from({ length: 64 }, (_, i) => {
    const at = new Date(Date.now() - Math.floor(i / 2.4) * 86_400_000 - (i % 5) * 3_600_000).toISOString();
    const by = { PATIENT: 3 + (i * 7) % 90, DATE: 2 + (i * 5) % 60, MRN: (i * 3) % 40, PHONE: i % 9, CITY: i % 6, ORGANIZATION: i % 4 };
    return { task_id: `T-${(1_000_000 + i * 76_543).toString(36).toUpperCase()}`, created_at: at, updated_at: at, source: ["xlsx", "docx", "xlsx", "pdf", "csv", "paste"][i % 6],
      state: i % 9 === 4 ? "BLOCKED" : i % 5 ? "EXPORTED" : "APPROVED", gate: "PASS", entities: Object.values(by).reduce((a, b) => a + b, 0), by_category: by, review_open: 0,
      kept: i % 3, removed: i % 4, added: i % 2, residual: 0, downloads: 1, last_format: "xlsx", approved: true, engine_version: "1.7.0" };
  });
  await answer("**/v1/history*", 200, { items: month });
  await nav("New file");
  await page.locator(".last-files").waitFor();
  await answer("**/v1/history*", 200, { items: month });
  await nav("History");
  await page.locator(".activity").waitFor();
  await shot(39, "history-month");
  await nav("Restore names");
  await page.getByLabel("AI answer").waitFor();
  await shot(32, "restore-empty");
  await page.getByLabel("AI answer").fill(`Summary for ${code}: continue methotrexate, review in six weeks. Unknown: [PATIENT-000000].`);
  await page.locator(".restore input[type=password]").fill("000000");
  await page.locator(".restore button.primary").click();
  await page.locator(".restore .banner.stop").waitFor();
  await shot(33, "restore-wrong-pin");
  await page.locator(".restore input[type=password]").fill(PIN);
  await page.locator(".restore button.primary").click();
  await page.locator("pre.result").waitFor();
  await shot(17, "restore");
  await nav("Test lab");
  await page.locator(".lab").waitFor();
  await shot(18, "test-lab");
  await page.locator("button.primary").first().click();
  await page.locator(".results").waitFor({ timeout: 600_000 });
  await shot(19, "test-lab-result");
  await nav("Settings");
  await page.locator(".word-lists .setting").first().waitFor();
  await shot(20, "settings");
  await page.evaluate(() => document.querySelector(".screen").scrollTo(0, 99999));
  await shot(21, "settings-end");
  await nav("How it works");
  await shot(22, "how-it-works");
  await page.evaluate(() => document.querySelector(".screen").scrollTo(0, 99999));
  await shot(34, "how-it-works-end");

  // -- the automatic lock, a wrong PIN and recovery ------------------------------------------------------------
  await nav("New file");
  await page.locator(".recent .item").first().waitFor();
  await page.waitForTimeout(400);
  await page.evaluate(() => { window.__now = Date.now; const late = 14 * 60_000 + 12_000; Date.now = () => window.__now() + late; });
  await page.locator(".idle").waitFor();
  await shot(35, "about-to-lock", false);
  await page.evaluate(() => { Date.now = window.__now; });
  await page.mouse.move(400, 400);
  await page.locator(".sidebar .lock").click();
  await page.locator("form input[type=password]").waitFor();
  await shot(23, "locked");
  await page.locator("form input[type=password]").fill("000000");
  await page.getByRole("button", { name: "Unlock" }).click();
  await page.locator(".gate .banner.stop").waitFor();
  await shot(36, "wrong-pin");
  await page.getByRole("button", { name: "Use the password instead" }).click();
  await page.getByRole("button", { name: /^Forgot the password/ }).click();
  await page.getByLabel("Recovery passphrase").waitFor();
  await shot(37, "recovery");
  console.log(`${Object.keys(words).length} pictures in ${out}`);
  console.log(Object.entries(words).map(([name, count]) => `${name}\t${count}`).join("\n"));
  if (errors.length) console.log("errors on the page:", errors);
} finally {
  await browser.close();
  child.kill();
}
