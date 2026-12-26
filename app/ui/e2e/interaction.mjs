// End-to-end test of how the screen answers the hand and the keyboard (interaction review, 2026-12-09):
// figures that keep their width, the keyboard focus after each piece of work, one piece of work at a
// time, a held key that decides nothing more, a click that slips is still a click, the place in a file
// kept, radio buttons and the History table, a way back from an empty search, a
// typed code read the way Restore names reads it, and boxes on a page (Mark text and Cover area) that
// ignore a slipped click, stop at the page's edge and can be let go. Synthetic data only.
// Run from app/ui after `npm run build`:  node e2e/interaction.mjs   (SHOTS=<folder> saves screenshots)
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { approve, openBrowser, PIN, python, removeAllReviewItems, root, setUpVault, shooter, startEngine } from "./harness.mjs";

const LINES = [
  "Patient: Mary Johnson  MRN: 4482913",
  "Johnson, Mary was seen for follow-up of hand osteoarthritis.",
  "The splint was adjusted for the right wrist.",
  "Exam notable for Heberden nodes and Bouchard nodes.",
];
for (let i = 1; i <= 140; i++) LINES.push(`Line ${i}: range of motion and grip strength were recorded for both hands.`);
const NOTE = LINES.join("\n");

const shot = shooter("interaction-");
const dir = mkdtempSync(join(tmpdir(), "csa-interaction-"));
execFileSync(python, ["-m", "tests.fixtures.synthetic.generate", "--out", dir], { cwd: root });
// The second check reports both words: two items wait in "Needs your check", with or without the models.
const { child, hello } = await startEngine(["--second-check", "Heberden", "--second-check", "Bouchard"]);
const { browser, page, errors, refused } = await openBrowser(hello);
const nav = page.locator("aside.sidebar");
const badge = page.locator(".review .badge");
const posts = [];
page.on("request", (r) => r.method() !== "GET" && posts.push(new URL(r.url()).pathname));
const focused = () => page.evaluate(() => {
  const el = document.activeElement;
  return { tag: el?.tagName ?? "", focus: el?.getAttribute("data-focus") ?? "", text: el?.textContent?.trim() ?? "" };
});
const settle = () => page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))));

try {
  await page.goto(`http://127.0.0.1:${hello.port}/#token=${hello.token}`);
  await setUpVault(page);
  await page.setInputFiles("input[type=file]", { name: "hands.txt", mimeType: "text/plain", buffer: Buffer.from(NOTE) });
  await badge.getByText("Needs your check").waitFor();
  await page.waitForFunction(() => document.querySelectorAll(".checklist button.item").length === 2);

  // -- figures: every digit has one width, so a count that runs does not shake ----------------------
  const widths = await page.evaluate(async () => {
    await document.fonts.ready;
    const b = document.querySelector(".counts b");
    const probe = b.cloneNode();
    b.parentElement.append(probe);
    // The text's own width (a range round it), not the box: the count sits in a grid that stretches boxes.
    const width = (s) => {
      probe.textContent = s;
      const range = document.createRange();
      range.selectNodeContents(probe);
      return range.getBoundingClientRect().width;
    };
    const out = [width("111"), width("000"), width("888")];
    probe.remove();
    return out;
  });
  assert.ok(Math.abs(widths[0] - widths[1]) < 0.01 && Math.abs(widths[1] - widths[2]) < 0.01,
    `the counts use figures of one width (${widths.join(", ")})`);

  // -- a click that slips a few pixels marks the word under the press ------------------------------
  const points = await page.evaluate((word) => {
    for (const el of document.querySelectorAll(".cell.orig [data-unit] span[data-start]")) {
      const node = el.firstChild;
      const at = node?.textContent?.indexOf(word) ?? -1;
      if (!node || at < 0) continue;
      el.scrollIntoView({ block: "center" });
      const box = (a, b) => { const r = document.createRange(); r.setStart(node, at + a); r.setEnd(node, at + b); return r.getBoundingClientRect(); };
      // The narrowest letter inside the word: press just before it and let go four pixels on, past its
      // middle where the letter is narrow. In Chromium (WebView2) that slip selects the letter alone;
      // it is still a click. Mouse events give whole pixels: pressing at a pixel's start makes the
      // release read as four pixels on.
      let letter = null;
      for (let k = 1; k < word.length; k++) {
        const r = box(k, k + 1);
        if (!letter || r.width < letter.width) letter = r;
      }
      const y = letter.top + letter.height / 2;
      const x = Math.floor(letter.left - 0.3) + 0.1;
      return { down: { x, y }, up: { x: x + 4, y } };
    }
    return null;
  }, "splint");
  assert.ok(points, "the word is in the original pane");
  assert.ok(Math.hypot(points.up.x - points.down.x, points.up.y - points.down.y) < 5, "the slip is under five pixels");
  await page.mouse.move(points.down.x, points.down.y);
  await page.mouse.down();
  await page.mouse.move(points.up.x, points.up.y, { steps: 2 });
  await page.mouse.up();
  const card = page.getByRole("dialog", { name: "Mark missed information" });
  await card.waitFor();
  assert.equal(await card.locator(".quote").innerText(), "“splint”", "the whole word, not the letters the slip selected");
  await shot(page, "slipped-click");
  await card.getByRole("button", { name: "Cancel" }).click();
  await card.waitFor({ state: "detached" });
  assert.equal(await page.evaluate(() => window.getSelection().toString()), "", "Cancel leaves nothing selected");

  // -- the keyboard focus after a decision: the next item's safe choice, then the item itself --------
  await page.locator(".checklist button.item").first().click();
  const first = await page.locator(".checklist li.open button.item .quote").innerText();
  await page.getByRole("button", { name: "Keep it hidden", exact: true }).focus();
  await page.keyboard.down("Enter");                                   // decides the first item
  await page.waitForFunction(() => document.querySelectorAll(".checklist button.item").length === 1);
  await page.waitForFunction(() => document.activeElement?.getAttribute("data-focus") === "hide");
  const second = await page.locator(".checklist li.open button.item .quote").innerText();
  assert.notEqual(second, first, "the next item to check is picked");
  // The key is still held: its repeats must not decide the next item too.
  await page.keyboard.down("Enter");
  await page.keyboard.down("Enter");
  await page.waitForTimeout(800);
  await page.keyboard.up("Enter");
  assert.equal(await page.locator(".checklist button.item").count(), 1, "a held Enter decided one item only");
  await page.keyboard.press("Enter");                                  // a new press decides the second
  await page.waitForFunction(() => document.querySelectorAll(".checklist button.item").length === 0);
  await page.waitForFunction(() => document.activeElement?.getAttribute("data-focus") === "item");
  assert.notEqual((await focused()).tag, "BODY", "the focus is never left on the page itself");
  await shot(page, "focus-after-decisions");

  // -- the place in the file is kept: after the report, and after another screen --------------------
  const pane = page.locator(".panes .scroll");
  await pane.evaluate((el) => { el.scrollTop = 900; });
  await page.waitForFunction(() => document.querySelector(".panes .scroll")?.scrollTop >= 890);
  await settle();
  const place = await pane.evaluate((el) => el.scrollTop);
  await page.locator(".topbar").getByRole("button", { name: "Report", exact: true }).click();
  await page.locator(".report").waitFor();
  await page.getByRole("button", { name: "Back to the file" }).click();
  await page.locator(".panes .heads .head-red").waitFor();
  assert.ok(Math.abs((await pane.evaluate((el) => el.scrollTop)) - place) <= 2, "back from the report at the same place");
  await page.getByRole("button", { name: "← All files" }).click();
  await page.locator(".recent .item").first().click();
  await page.locator(".panes .heads .head-red").waitFor();
  await page.waitForFunction((p) => Math.abs(document.querySelector(".panes .scroll").scrollTop - p) <= 2, place);

  // -- approve with the keyboard: the focus moves on to the next step -------------------------------
  await badge.getByText("Ready to share").waitFor();
  await page.getByLabel("I know of no remaining information that could identify the patient.").check();
  await page.getByRole("button", { name: "Approve", exact: true }).focus();
  await page.keyboard.press("Enter");
  await badge.getByText("Approved").waitFor();
  await page.waitForFunction(() => document.activeElement?.textContent?.trim() === "I understand");
  await page.keyboard.press("Enter");
  await page.waitForFunction(() => document.activeElement?.tagName === "SELECT"
    && document.activeElement.getAttribute("data-focus") === "share");
  const [download] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Download for AI" }).click()]);
  assert.ok(await download.path(), "downloaded");
  const code = (await page.locator(".cell.red mark", { hasText: "[PATIENT-" }).first().innerText()).trim();
  assert.match(code, /^\[PATIENT-[0-9A-Z]{6}\]$/);

  // -- Restore names: Enter pressed twice sends the PIN once ----------------------------------------
  await nav.getByRole("button", { name: "Restore names" }).click();
  await page.getByLabel("AI answer").fill(`Summary for ${code}: continue the splint.`);
  const pin = page.getByLabel("PIN");
  await pin.fill(PIN);
  const before = posts.filter((p) => p === "/v1/restore").length;
  await pin.press("Enter");
  await pin.press("Enter");
  await page.locator("pre.result").getByText("Summary for Mary Johnson: continue the splint.").waitFor();
  await page.waitForTimeout(500);
  assert.equal(posts.filter((p) => p === "/v1/restore").length - before, 1, "one restore for two presses of Enter");
  await page.waitForFunction(() => document.activeElement?.getAttribute("data-focus") === "restored");

  // -- Delete one patient's records: a code typed in lower case is read as that code ----------------
  await nav.getByRole("button", { name: "Settings" }).click();
  const deleteCard = page.locator(".setting", { hasText: "Delete one patient" });
  await deleteCard.getByLabel("Patient code").fill(code.toLowerCase().replace("-", " - "));
  await deleteCard.getByText(`Read as ${code}.`).waitFor();
  await deleteCard.getByLabel("PIN").fill(PIN);
  await deleteCard.getByLabel(/permanently deletes/).check();
  await deleteCard.getByRole("button", { name: "Delete records" }).click();
  const deleted = (await page.getByText(/^Deleted: \d+ file record\(s\) and \d+ code\(s\)\.$/).innerText());
  assert.ok(!/and 0 code/.test(deleted), `the patient's codes were deleted (${deleted})`);
  assert.notEqual((await focused()).tag, "BODY", "the focus stays in the card after the work");

  // -- radio buttons: one Tab stop, the arrows choose -----------------------------------------------
  const english = page.getByRole("radio", { name: "English" });
  await english.focus();
  await page.keyboard.press("ArrowRight");
  await nav.getByRole("button", { name: "历史记录" }).waitFor();
  assert.equal(await page.getByRole("radio", { name: "简体中文" }).getAttribute("aria-checked"), "true");
  assert.equal((await focused()).text, "简体中文", "the focus moved with the choice");
  await page.keyboard.press("ArrowLeft");
  await nav.getByRole("button", { name: "History" }).waitFor();
  assert.equal(await english.getAttribute("tabindex"), "0", "the chosen language is the Tab stop");
  assert.equal(await page.getByRole("radio", { name: "简体中文" }).getAttribute("tabindex"), "-1");

  // -- New file: a file and pasted text have their places side by side, with nothing to switch (D-63) -----
  await nav.getByRole("button", { name: "New file" }).click();
  await page.getByText("Drop a file here").waitFor();
  await page.getByLabel("Paste the clinical text").waitFor();

  // -- boxes on a page: a slipped click covers nothing, Escape and a cancelled pointer let go, and a
  //    drag past the edge stops at the edge ------------------------------------------------------
  await page.setInputFiles("input[type=file]", join(dir, "scan.png"));
  await badge.waitFor();
  await page.waitForFunction(() => document.querySelector(".review .badge")?.textContent !== "");
  await page.getByRole("button", { name: "Pages", exact: true }).click();
  const original = page.locator(".page-frame.orig").first();
  await original.scrollIntoViewIfNeeded();
  await page.getByAltText("Page 1 as uploaded").waitFor();
  // Mark text (D-46): a slipped click on the page as uploaded opens nothing.
  await page.getByRole("button", { name: "Mark text", exact: true }).click();
  const o = await original.boundingBox();
  await page.mouse.move(o.x + o.width * 0.45, o.y + o.height * 0.45);
  await page.mouse.down();
  await page.mouse.move(o.x + o.width * 0.45 + 2, o.y + o.height * 0.45 + 2, { steps: 2 });
  await page.mouse.up();
  await page.waitForTimeout(600);
  assert.equal(await page.getByRole("dialog", { name: "Mark missed information" }).count(), 0, "a slipped click marks nothing");
  // Cover area: the same on the page to share, then Escape, a cancelled pointer and the edge.
  await page.getByRole("button", { name: "Cover area", exact: true }).click();
  const frame = page.locator(".page-frame.shared").first();
  await frame.scrollIntoViewIfNeeded();
  await page.getByAltText("Page 1 as it will be shared").waitFor();
  const covers = () => posts.filter((p) => p.endsWith("/areas")).length;
  const b = await frame.boundingBox();
  const from = { x: b.x + b.width * 0.45, y: b.y + b.height * 0.45 };
  await page.mouse.move(from.x, from.y);
  await page.mouse.down();
  await page.mouse.move(from.x + 2, from.y + 2, { steps: 2 });
  await page.mouse.up();
  await page.waitForTimeout(600);
  assert.equal(covers(), 0, "a click that slipped two pixels covers nothing");

  await page.mouse.move(from.x, from.y);
  await page.mouse.down();
  await page.mouse.move(from.x + 80, from.y + 30, { steps: 5 });
  await page.locator(".pdraw").waitFor();
  await page.keyboard.press("Escape");
  await page.locator(".pdraw").waitFor({ state: "detached" });
  await page.mouse.up();

  await page.mouse.move(from.x, from.y);
  await page.mouse.down();
  await page.mouse.move(from.x + 80, from.y + 30, { steps: 5 });
  await page.locator(".pdraw").waitFor();
  await frame.dispatchEvent("pointercancel", { pointerId: 1, pointerType: "mouse", isPrimary: true });
  await page.locator(".pdraw").waitFor({ state: "detached" });
  await page.mouse.up();
  await page.waitForTimeout(600);
  assert.equal(covers(), 0, "a box let go with Escape or a cancelled pointer covers nothing");

  await page.mouse.move(b.x + b.width * 0.7, b.y + b.height * 0.5);
  await page.mouse.down();
  await page.mouse.move(b.x + b.width + 150, b.y + b.height + 90, { steps: 6 });
  const inside = await page.evaluate(() => {
    const d = document.querySelector(".pdraw").getBoundingClientRect();
    const f = document.querySelector(".page-frame.shared").getBoundingClientRect();
    return d.right <= f.right + 1 && d.bottom <= f.bottom + 1;
  });
  assert.ok(inside, "the box being drawn stops at the edge of the page");
  await page.mouse.up();
  await page.locator(".parea").waitFor();
  assert.equal(covers(), 1, "one area covered");
  assert.equal(await page.locator(".side .banner.stop").count(), 0, "no error");
  await shot(page, "covered-to-the-edge");

  // -- History: the arrows move through the tasks; an empty search offers the way back ---------------
  await nav.getByRole("button", { name: "History" }).click();
  await page.waitForFunction(() => document.querySelectorAll("table.data tbody tr").length >= 2);
  const rows = page.locator("table.data tbody tr");
  await rows.first().click();
  await rows.first().focus();             // WebKit does not focus a row on a click
  await page.keyboard.press("ArrowDown");
  await page.waitForFunction(() => document.activeElement === document.querySelectorAll("table.data tbody tr")[1]);
  assert.match(await rows.nth(1).getAttribute("class"), /\bon\b/, "the row in focus is the one shown");
  const task = (await rows.nth(1).locator("td.code").innerText()).trim();
  assert.ok((await page.locator(".details").getAttribute("aria-label")).endsWith(task), "its details are shown");
  await page.keyboard.press("ArrowUp");
  await page.waitForFunction(() => document.activeElement === document.querySelector("table.data tbody tr"));
  await page.getByRole("searchbox").fill("zzzz");
  await page.getByText("Nothing matches this search.").waitFor();
  await page.getByRole("button", { name: "Clear the search and the filter" }).click();
  await page.waitForFunction(() => document.querySelectorAll("table.data tbody tr").length >= 2);
  assert.equal(await page.getByRole("searchbox").inputValue(), "", "the search is empty again");
  await shot(page, "history");

  // NFR-008 (plan rerun of 2026-12-10): a 1920×1080 display at 200% gives the screen 960×540. No screen may
  // scroll sideways or let text run past the window's edge (the Settings word lists did).
  await page.setViewportSize({ width: 960, height: 540 });
  for (const name of ["New file", "History", "Restore names", "Test lab", "Settings", "How it works"]) {
    await nav.getByRole("button", { name }).click();
    await page.waitForTimeout(400);
    const wide = await page.evaluate(() => {
      const w = document.documentElement.clientWidth, out = [];
      if (document.documentElement.scrollWidth > w + 1) out.push(`page ${document.documentElement.scrollWidth}px wide in ${w}px`);
      for (const e of document.querySelectorAll("main h1, main h2, main h3, main p, main label, main button, main li, main input, main select")) {
        const r = e.getBoundingClientRect();
        if (r.width && r.right > w + 1) out.push(`${e.tagName.toLowerCase()} "${(e.textContent || e.getAttribute("aria-label") || "").trim().slice(0, 30)}"`);
      }
      return out;
    });
    assert.deepEqual(wide, [], `${name} at 960×540`);
  }
  await shot(page, "settings-960");
  // The next action stays in view on the review screen, whatever the step and the length of the file.
  const inView = async (step, name) => {
    const box = await page.locator(".side-foot").getByRole("button", { name }).boundingBox();
    assert.ok(box && box.y + box.height <= 540 && box.x + box.width <= 960, `${step} is in view at 960×540`);
    const wide = await page.evaluate(() => document.querySelector(".review").scrollWidth > document.querySelector(".review").clientWidth + 1);
    assert.equal(wide, false, `${step}: nothing runs past the window's edge`);
  };
  await nav.getByRole("button", { name: "New file" }).click();
  await page.setInputFiles("input[type=file]", { name: "small.txt", mimeType: "text/plain", 
    buffer: Buffer.from(`${NOTE}\nSpoke with her daughter alicia and her sister nayeli.`) });
  await badge.getByText("Needs your check").waitFor();
  await inView("what is left to check", /^\d to check before you approve$/);
  await removeAllReviewItems(page);
  await badge.getByText("Ready to share").waitFor();
  await inView("Approve", "Approve");
  await approve(page);
  await inView("the reminder", "I understand");
  await page.getByRole("button", { name: "I understand" }).click();
  await inView("the download", "Download for AI");
  await shot(page, "review-960");
  await page.setViewportSize({ width: 1440, height: 900 });

  assert.deepEqual(errors, [], "no errors in the page");
  assert.deepEqual(refused, [], "no request was refused");
  console.log("e2e interaction passed: no screen scrolls sideways and the next action stays in view at 960×540 (200% of 1920×1080), tabular figures, slipped click, focus after decisions, held Enter, place kept, " +
    "approve by keyboard, one restore per Enter, typed code read as the code, radio arrows, page boxes " +
    "(slip on Mark text and Cover area, Escape, cancel, edge), History arrows and the way back from an empty search");
} finally {
  await browser.close();
  child.kill();
}
