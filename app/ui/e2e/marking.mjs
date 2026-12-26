// End-to-end test of marking by hand (R2.7, D-32). In the original pane, hovering a word shows it and
// a click marks it; "Everywhere in this file" replaces every place it is written; "Take back" removes a mark the physician added. On the pages of a PDF, dragging over the
// version to share covers an area, clicking it offers "Uncover", and the PDF download is read back
// with text recognition (Tesseract must be installed). Synthetic data only.
// Run from app/ui after `npm run build`:  node e2e/marking.mjs   (SHOTS=<folder> saves screenshots)
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { approve, openBrowser, PIN, python, removeAllReviewItems, root, setUpVault, shooter, startEngine } from "./harness.mjs";

// Plain words no check reports, but that could point to the patient in a small town.
const NOTE = [
  "Follow-up visit for knee pain.",
  "He drives the only lime-green tractor in the valley; the tractor is parked outside.",
  "He came on his moped today, as the moped is easier on his knee.",
  "Plan: physical therapy twice weekly.",
].join("\n");

const shot = shooter("marking-");
const dir = mkdtempSync(join(tmpdir(), "csa-marking-"));
execFileSync(python, ["-m", "tests.fixtures.synthetic.generate", "--out", dir], { cwd: root });
const gold = JSON.parse(readFileSync(join(dir, "gold.json"), "utf-8"));
const { child, hello } = await startEngine();
const { browser, page, errors, refused } = await openBrowser(hello);
const badge = page.locator(".review .badge");
const shared = async () => (await page.locator(".cell.red").allInnerTexts()).join("\n");
const card = page.getByRole("dialog", { name: "Mark missed information" });

/** The middle of the n-th unmarked place a word is written in the original pane. */
async function wordPoint(word, nth = 0) {
  const point = await page.evaluate(([w, n]) => {
    let seen = 0;
    for (const el of document.querySelectorAll(".cell.orig [data-unit] span[data-start]")) {
      const node = el.firstChild;
      let at = node?.textContent?.indexOf(w) ?? -1;
      while (node && at >= 0) {
        if (seen++ === n) {
          const range = document.createRange();
          range.setStart(node, at);
          range.setEnd(node, at + w.length);
          el.scrollIntoView({ block: "center" });
          const r = range.getBoundingClientRect();
          return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
        }
        at = node.textContent.indexOf(w, at + 1);
      }
    }
    return null;
  }, [word, nth]);
  assert.ok(point, `"${word}" is in the original pane`);
  return point;
}

/** Hover the word (the hover outline appears), click it, and replace it from the card. */
async function clickToMark(word, category, everywhere) {
  const { x, y } = await wordPoint(word);
  await page.mouse.move(x, y);
  await page.locator(".hover-word").waitFor();
  await page.mouse.click(x, y);
  await card.getByText(`“${word}”`).waitFor();
  const box = card.getByLabel("Everywhere in this file");
  assert.ok(await box.isChecked(), "every place is the default");
  if (!everywhere) await box.uncheck();
  await card.locator("select").selectOption(category);
  await shot(page, `card-${word}`);
  await card.getByRole("button", { name: "Replace it" }).click();
  await card.waitFor({ state: "detached" });
}

try {
  await page.goto(`http://127.0.0.1:${hello.port}/#token=${hello.token}`);
  await setUpVault(page);

  // -- text: click a word, every place, one place, take back --------------------------------------
  await page.setInputFiles("input[type=file]", { name: "visit.txt", mimeType: "text/plain", buffer: Buffer.from(NOTE) });
  await badge.waitFor();
  await page.waitForFunction(() => document.querySelector(".review .badge")?.textContent !== "");
  await removeAllReviewItems(page);
  assert.equal((await shared()).split("tractor").length - 1, 2, "both places are shown before marking");

  await clickToMark("tractor", "ID", true);
  await page.waitForFunction(() => ![...document.querySelectorAll(".cell.red")].some((c) => c.textContent.includes("tractor")));

  await clickToMark("moped", "ID", false);
  await page.waitForFunction(() => [...document.querySelectorAll(".cell.red")].map((c) => c.textContent).join("\n")
    .split("moped").length - 1 === 1);
  await shot(page, "marked");

  // Take back the one-place mark: the word is shown in both places again.
  const added = page.locator(".cell.orig mark.s-added_by_user", { hasText: "moped" });
  await added.click();
  await page.locator(".settled").getByRole("button", { name: "Take back" }).click();
  await page.waitForFunction(() => [...document.querySelectorAll(".cell.red")].map((c) => c.textContent).join("\n")
    .split("moped").length - 1 === 2);
  assert.equal(await page.locator(".cell.orig mark.s-added_by_user", { hasText: "moped" }).count(), 0, "mark taken back");
  assert.equal(await page.locator(".cell.orig mark.s-added_by_user", { hasText: "tractor" }).count(), 2, "other mark stays");

  // A click on a word the check already replaced opens that item, not the card.
  await page.locator(".cell.orig mark.s-added_by_user", { hasText: "tractor" }).first().click();
  await page.locator(".settled").getByRole("button", { name: "Take back" }).waitFor();
  assert.equal(await card.count(), 0, "no card over an item");

  await badge.getByText("Ready to share").waitFor();
  await approve(page);
  await page.getByRole("button", { name: "I understand" }).click();
  const [text] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Download for AI" }).click()]);
  assert.match(text.suggestedFilename(), /^deidentified_\d{4}-\d{2}-\d{2}_\d{4}\.txt$/, "a text file downloads as text");
  const content = readFileSync(await text.path(), "utf-8");
  assert.ok(!content.includes("tractor"), "marked word replaced in every place");
  assert.equal(content.split("moped").length - 1, 2, "taken-back word kept");

  // -- Restore names in the downloaded file: the same type comes back (D-33) --------------------------
  await page.locator("aside.sidebar").getByRole("button", { name: "Restore names" }).click();
  await page.getByRole("button", { name: "Choose a file" }).waitFor();
  await page.locator(".restore input[type=file]").setInputFiles({ name: "answer.txt", mimeType: "text/plain",
    buffer: Buffer.from(content) });
  await page.locator(".chosen-file").getByText("answer.txt").waitFor();      // the chosen file is shown by name
  await page.getByRole("button", { name: "Remove this file" }).waitFor();
  await page.getByLabel("PIN").fill(PIN);
  const [restoredFile] = await Promise.all([page.waitForEvent("download"),
    page.locator(".restore").getByRole("button", { name: "Restore names" }).click()]);
  assert.match(restoredFile.suggestedFilename(), /^restored_\d{4}-\d{2}-\d{2}_\d{4}\.txt$/);
  const restoredText = readFileSync(await restoredFile.path(), "utf-8");
  assert.equal(restoredText.split("tractor").length - 1, 2, "both places restored");
  await page.getByText(/codes replaced$/).waitFor();
  await page.getByText("Real patient details: do not send this to an AI service.").waitFor();
  await shot(page, "restored-file");

  // -- pages: cover an area, uncover it, cover again, download the PDF ------------------------------
  await page.locator("aside.sidebar").getByRole("button", { name: "New file" }).click();
  await page.getByText("Drop a file here").waitFor();
  await page.setInputFiles("input[type=file]", join(dir, "note_scan.pdf"));
  await badge.waitFor();
  await page.waitForFunction(() => document.querySelector(".review .badge")?.textContent !== "");
  await removeAllReviewItems(page);
  await page.getByRole("button", { name: "Pages", exact: true }).click();
  for (const alt of ["Page 1 as uploaded", "Page 1 as it will be shared", "Page 2 as it will be shared"]) {
    // Pages are fetched as they come into view.
    await page.locator(".page-row").nth(Number(alt.split(" ")[1]) - 1).scrollIntoViewIfNeeded();
    const img = page.getByAltText(alt);
    await img.waitFor();
    await page.waitForFunction((a) => document.querySelector(`img[alt="${a}"]`)?.naturalWidth > 0, alt);
    assert.match(await img.getAttribute("src"), /^blob:/, "page pictures stay in the browser's memory");
  }
  assert.ok(await page.locator(".page-frame .pbox").count() >= 4, "items are shown on the pages");
  // D-46: the page to share alone, larger, and the tool that covers an area.
  await page.getByRole("button", { name: "To share", exact: true }).click();
  await page.getByRole("button", { name: "Cover area", exact: true }).click();
  await page.locator(".page-row").first().scrollIntoViewIfNeeded();
  await shot(page, "larger");

  const frame = page.locator(".page-frame.shared").first();
  const drag = async () => {
    await frame.scrollIntoViewIfNeeded();
    const b = await frame.boundingBox();
    await page.mouse.move(b.x + b.width * 0.55, b.y + b.height * 0.6);
    await page.mouse.down();
    await page.mouse.move(b.x + b.width * 0.75, b.y + b.height * 0.7, { steps: 6 });
    await page.mouse.up();
  };
  await drag();
  await page.locator(".parea").waitFor();
  await shot(page, "covered");
  await page.locator(".parea").click();
  await page.getByRole("button", { name: "Uncover" }).click();
  await page.locator(".parea").waitFor({ state: "detached" });
  await drag();
  await page.locator(".parea").waitFor();

  await badge.getByText("Ready to share").waitFor();
  await approve(page);
  await page.getByRole("button", { name: "I understand" }).click();   // QA-024: for each approved file
  await page.getByLabel("Download format").selectOption("pdf");
  const [pdf] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Download for AI" }).click()]);
  assert.match(pdf.suggestedFilename(), /^deidentified_\d{4}-\d{2}-\d{2}_\d{4}\.pdf$/);
  const read = join(dir, "pdf.txt");
  execFileSync(python, [join("tests", "e2e", "read_download.py"), await pdf.path(), "pdf", read], { cwd: root });
  const pages = readFileSync(read, "utf-8");
  assert.match(pages, /Rheumatology/, "the PDF download keeps the words that are not identifying");
  const left = gold["note_scan.pdf"].filter((g) => pages.toLowerCase().includes(g.value.toLowerCase()));
  assert.deepEqual(left, [], "no gold value in the PDF download");
  await shot(page, "pdf-downloaded");

  assert.deepEqual(errors, [], "no errors in the page");
  assert.deepEqual(refused, [], "no request refused");
  console.log("e2e marking passed: hover and click a word, every place, one place, take back, pages, cover, " +
    "uncover, PDF download read back, file restored in its own type");
} finally {
  await browser.close();
  child.kill();
  rmSync(dir, { recursive: true, force: true });
}
