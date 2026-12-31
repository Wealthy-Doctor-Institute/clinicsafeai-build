// End-to-end test of every supported file type through the review screen (R3.1-R3.5, R2.8, R5.2,
// R5.4; invariant 7). Uses the synthetic fixtures and their gold values from
// tests/fixtures/synthetic/generate.py, plus a synthetic referral letter with a full address
// (tests/e2e/synth_letter.py). For each file: the right release state, hidden content listed but never
// downloaded, and no gold value left in the download (page downloads are read back with text
// recognition, tests/e2e/read_download.py; Tesseract must be installed). Synthetic data only.
// Run from app/ui after `npm run build`:  node e2e/formats.mjs   (SHOTS=<folder> saves screenshots)
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { approve, markMissed, openBrowser, python, removeAllReviewItems, root, setUpVault, shooter, startEngine } from "./harness.mjs";

// Every file downloads in its own type, which is also the format offered first (D-33).
const EXPECT = {
  "note.txt": { state: "review", format: "txt" },
  "note_cp1252.txt": { state: "review", format: "txt" },
  "note.md": { state: "review", format: "md" },
  "patients.csv": { state: "review", format: "csv" },
  "clinic_list.xlsx": { state: "review", format: "xlsx", hidden: true },
  // A workbook with a hidden sheet and row, comments, formulas and names (D-38), and one with macros.
  "patients.xlsx": { state: "review", format: "xlsx", hidden: true },
  "patients_macros.xlsx": { state: "blocked" },
  "record.json": { state: "review", format: "json" },
  "note.docx": { state: "review", format: "docx", hidden: true },
  "letter_picture.docx": { state: "review", format: "docx" },
  "note_embedded.docx": { state: "blocked" },
  "note.pdf": { state: "review", format: "pdf", hidden: true, warning: true },
  // Scanned and picture-only pages are read with text recognition (D-32).
  "note_scanned.pdf": { state: "review", format: "pdf", warning: true },
  "note_scan.pdf": { state: "review", format: "pdf" },
  "note_label.pdf": { state: "review", format: "pdf" },
  // A scan whose own text is what the app reads in it: nothing to warn about (D-72).
  "note_scan_text_layer.pdf": { state: "review", format: "pdf", warning: false },
  // Text drawn as shapes, with no words to read: nothing to check or share, so it is refused when it
  // is added, with the reason, and no task is made (QA-026).
  "note_outlined.pdf": { state: "refused", says: "No text could be read in this file" },
  "scan.png": { state: "review", format: "png" },
  "scan.jpg": { state: "review", format: "jpg", hidden: true },
  "referral_letter.txt": { state: "review", format: "txt" },
};
const READ = ["pdf", "png", "jpg", "tiff", "xlsx", "docx"];   // not plain text (tests/e2e/read_download.py)

const dir = mkdtempSync(join(tmpdir(), "csa-fixtures-"));
execFileSync(python, ["-m", "tests.fixtures.synthetic.generate", "--out", dir], { cwd: root });
execFileSync(python, [join("tests", "e2e", "synth_letter.py"), "--out", dir], { cwd: root });
const gold = JSON.parse(readFileSync(join(dir, "gold.json"), "utf-8"));
const { zip3, ...letter } = JSON.parse(readFileSync(join(dir, "letter_gold.json"), "utf-8"));
Object.assign(gold, letter);
const files = Object.keys(gold);
assert.deepEqual([...files].sort(), Object.keys(EXPECT).sort(), "every fixture has an expectation");

const shot = shooter("format-");
const { child, hello } = await startEngine();
const { browser, page, errors } = await openBrowser(hello);
const results = [];
try {
  await page.goto(`http://127.0.0.1:${hello.port}/#token=${hello.token}`);
  await setUpVault(page);

  for (const name of files) {
    console.log(`checking ${name}`);                 // the log names the file a failure is in
    const expect = EXPECT[name];
    await page.locator("aside.sidebar").getByRole("button", { name: "New file" }).click();
    await page.getByText("Drop a file here").waitFor();
    await page.setInputFiles("input[type=file]", join(dir, name));
    if (expect.state === "refused") {
      await page.locator(".banner.stop", { hasText: expect.says }).waitFor();
      assert.equal(await page.locator(".review").count(), 0, `${name}: not opened`);
      await shot(page, name.replace(/\W/g, "_"));
      results.push(`${name}: refused with the reason, as expected`);
      continue;
    }
    const badge = page.locator(".review .badge");
    // Processing runs in the background. Allow the same time as a download on a busy installer runner.
    await badge.waitFor({ timeout: 120_000 }).catch(async (e) => {
      const status = await page.locator(".banner, .progress-card, .loading").allInnerTexts();
      throw new Error(`${name}: review did not open: ${JSON.stringify({ status, errors })}`, { cause: e });
    });
    await page.waitForFunction(() => document.querySelector(".review .badge")?.textContent !== "");

    if (expect.state === "blocked") {
      await badge.getByText("Can't be shared yet").waitFor();
      await page.locator(".side .banner.stop").getByText(/could not be read|can hold macros|macros/).first().waitFor();       // why
      await page.locator(".side .banner.stop").getByText(/^Remove (it|them) from the file, save it and add it again\.$/).waitFor();   // and what to do
      assert.equal(await page.getByRole("button", { name: "Approve", exact: true }).count(), 0, `${name}: no approve`);
      await page.locator(".topbar").getByRole("button", { name: "Report", exact: true }).click();
      const [pdf] = await Promise.all([page.waitForEvent("download"),
        page.getByRole("button", { name: "Download report (PDF)" }).click()]);
      assert.ok(readFileSync(await pdf.path()).toString("latin1").includes("Can't be shared yet"), `${name}: report says blocked`);
      await shot(page, name.replace(/\W/g, "_"));
      results.push(`${name}: blocked as expected`);
      continue;
    }

    if (expect.warning) await page.locator(".banner.warn").waitFor();
    if (expect.warning === false) assert.equal(await page.locator(".banner.warn").count(), 0, `${name}: no warning`);
    // A PDF or a picture opens on its pages (D-46); the text marking below reads the Text layout.
    const textLayout = page.getByRole("group", { name: "Layout" }).getByRole("button", { name: "Text", exact: true });
    if (await textLayout.count()) await textLayout.click();
    if (expect.hidden) {
      const toggle = page.getByRole("button", { name: /^Hidden content \(\d+\)$/ });
      await toggle.waitFor();
      await toggle.click();
      await page.locator(".hidden-section .row").first().waitFor();
      await page.locator(".hidden-section").getByText("Left out of the download").waitFor();
    }
    await removeAllReviewItems(page);
    // The physician reads the version to share and marks anything still there (R2.7). With rules
    // only, unlabelled names are left for this step; with the models nothing should be.
    const marked = [];
    for (const g of gold[name].filter((x) => !x.hidden && x.category)) {
      const shared = await page.locator(".cell.red").allTextContents();
      if (shared.some((t) => t.includes(g.value)) && await markMissed(page, g.value, g.category)) marked.push(g.value);
    }
    if (process.env.E2E_MODELS) assert.deepEqual(marked, [], `${name}: the models left nothing to mark`);
    await shot(page, name.replace(/\W/g, "_"));
    await page.locator(".review .badge").getByText("Ready to share").waitFor({ timeout: 10_000 });
    await approve(page);
    await page.getByRole("button", { name: "I understand" }).click();   // QA-024: for each approved file
    const select = page.getByLabel("Download format");
    assert.equal(await select.inputValue(), expect.format, `${name}: its own type is offered first`);
    await select.selectOption(expect.format);
    const [download] = await Promise.all([page.waitForEvent("download", { timeout: 120_000 }).catch(async (e) => {
      const said = await page.locator(".banner").allInnerTexts();
      throw new Error(`${name}: no download within 120 s (${String(e).split("\n")[0]}); the screen said: ${JSON.stringify(said)}`);
    }), page.getByRole("button", { name: "Download for AI" }).click()]);
    assert.match(download.suggestedFilename(), new RegExp(`^deidentified_\\d{4}-\\d{2}-\\d{2}_\\d{4}\\.${expect.format}$`));
    let content;
    if (READ.includes(expect.format)) {
      const read = join(dir, `${name}.read.txt`);
      execFileSync(python, [join("tests", "e2e", "read_download.py"), await download.path(), expect.format, read], { cwd: root });
      content = readFileSync(read, "utf-8");
      assert.ok(expect.blank || content.trim().length > 0, `${name}: words read back from the download`);
    } else {
      content = readFileSync(await download.path(), "utf-8");
    }
    const left = gold[name].filter((g) => content.toLowerCase().includes(g.value.toLowerCase()));
    assert.deepEqual(left, [], `${name}: gold values left in the download`);
    if (name === "referral_letter.txt") {
      // Safe Harbor B: the first three digits stay, and the final check lets them through.
      assert.ok(content.includes(`${zip3}**`), "three-digit ZIP kept in the download");
    }
    if (name === "clinic_list.xlsx") {
      const sheet = readFileSync(await download.path());
      assert.equal(sheet.subarray(0, 2).toString("latin1"), "PK", "a workbook");
    }
    if (name === "patients.csv") {
      const lines = content.trim().split(/\r?\n/);
      assert.equal(lines.length, 3, "same rows as the source");
      assert.equal(lines[0], "MRN,Name,DOB,Phone,Email,Address,Member ID,Diagnosis,Notes", "header row kept as is");
    }
    results.push(`${name}: ${gold[name].length} gold values, none in the .${expect.format} download` +
      (expect.hidden ? `, ${gold[name].filter((g) => g.hidden).length} in hidden parts` : "") +
      (marked.length ? `, ${marked.length} marked by hand` : ""));
  }

  assert.deepEqual(errors, [], "no errors in the page");
  console.log(results.join("\n"));
  console.log(`e2e formats passed: ${files.length} files`);
} finally {
  await browser.close();
  child.kill();
  rmSync(dir, { recursive: true, force: true });
}
