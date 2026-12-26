// End-to-end test of editing in the document's own layout and of several files at once (contract
// 0.8.0, D-46): type over the shared wording (and a refusal when it names a person), change an
// item's type, undo and redo with the keyboard, move between items and decide them with J, K, H and
// S, mark text by drawing a box on a PDF page, the PDF page as it will be saved, a spreadsheet as a
// grid, and three files added together, checked one after another with progress. Contract 0.9.0
// (D-47): the clinic's word lists in Settings, the rows of a table that could point to one person
// and a column made coarser, a face and a QR code found in a picture. Synthetic data only.
// Run from app/ui after `npm run build`:  node e2e/editing.mjs   (SHOTS=<folder> saves screenshots)
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { openBrowser, python, root, setUpVault, shooter, startEngine } from "./harness.mjs";

const NOTE = [
  "Patient: Mary Johnson  MRN: 4482913",
  "Spoke with her daughter about the plan for knee aspiration.",
  "Methotrexate 15 mg weekly.",
].join("\n");

const dir = mkdtempSync(join(tmpdir(), "csa-edit-"));
execFileSync(python, ["-m", "tests.fixtures.synthetic.generate", "--out", dir], { cwd: root });
execFileSync(python, ["-c", "import sys; from tests.documents.test_picture_checks import badge, png; "
  + "open(sys.argv[1], 'wb').write(png(badge()))", join(dir, "badge.png")], { cwd: root });
const TABLE = "MRN,Age,Sex,ZIP,Diagnosis\n4482913,47,F,43604,Rheumatoid arthritis\n5519027,43,F,43604,Rheumatoid arthritis\n"
  + "6603318,41,F,43604,Rheumatoid arthritis\n7730215,45,F,43604,Rheumatoid arthritis\n8812046,48,F,43604,Rheumatoid arthritis\n"
  + "9921357,72,M,43612,Gout\n";

const shot = shooter("edit-");
const { child, hello } = await startEngine();
const { browser, page, errors } = await openBrowser(hello);
const badge = page.locator(".review .badge");
const sharedText = async () => (await page.locator(".cell.red").allInnerTexts()).join("\n");

/** Select `text` inside one side's unit and release the mouse there, as a reviewer does. */
async function select(side, text) {
  const found = await page.evaluate(([where, target]) => {
    for (const el of document.querySelectorAll(`.cell.${where} .u [data-start]`)) {
      const node = el.firstChild;
      const at = node?.textContent?.indexOf(target) ?? -1;
      if (!node || at < 0) continue;
      const range = document.createRange();
      range.setStart(node, at);
      range.setEnd(node, at + target.length);
      const sel = window.getSelection();
      sel.removeAllRanges();
      sel.addRange(range);
      el.dispatchEvent(new MouseEvent("mouseup", { bubbles: true }));
      return true;
    }
    return false;
  }, [side, text]);
  assert.ok(found, `${text} is on the ${side} side`);
}

try {
  await page.goto(`http://127.0.0.1:${hello.port}/#token=${hello.token}`);
  await setUpVault(page);

  // -- type over the shared wording ------------------------------------------------------------------
  await page.setInputFiles("input[type=file]", { name: "note.txt", mimeType: "text/plain", buffer: Buffer.from(NOTE) });
  await badge.waitFor();
  await page.getByRole("toolbar", { name: "View and tools" }).waitFor();
  await select("red", "her daughter");
  const edit = page.getByRole("dialog", { name: "Change the wording" });
  assert.equal(await edit.getByLabel("New wording").inputValue(), "her daughter", "the words to change");
  await edit.getByLabel("New wording").fill("Call Mary Johnson at (419) 555-0182");
  await edit.getByRole("button", { name: "Use this wording" }).click();
  await edit.getByRole("alert").getByText("identifies a person").waitFor();         // refused: it names a person
  await shot(page, "wording-refused");
  await edit.getByLabel("New wording").fill("a family member");
  await edit.getByRole("button", { name: "Use this wording" }).click();
  await edit.waitFor({ state: "detached" });
  assert.ok((await sharedText()).includes("Spoke with a family member about the plan"), "wording used");
  assert.match(await page.locator(".counts li", { hasText: "Your wording" }).innerText(), /Your wording\s*1$/, "own wording is counted");
  await shot(page, "wording");

  // -- undo and redo with the keyboard ---------------------------------------------------------------
  await page.locator("body").click({ position: { x: 5, y: 5 } });
  await page.keyboard.press("Control+z");
  await page.waitForFunction(() => [...document.querySelectorAll(".cell.red")].some((c) => c.textContent.includes("her daughter")));
  await page.keyboard.press("Control+Shift+z");
  await page.waitForFunction(() => [...document.querySelectorAll(".cell.red")].some((c) => c.textContent.includes("a family member")));

  // -- change an item's type, then take it back -----------------------------------------------------
  await page.locator(".cell.orig mark", { hasText: "Mary Johnson" }).first().click();
  await page.getByLabel("Type of this item").selectOption("PERSON");
  await page.waitForFunction(() => [...document.querySelectorAll(".cell.red")].some((c) => c.textContent.includes("[PERSON-")));
  await page.getByRole("button", { name: /Undo/ }).click();
  await page.waitForFunction(() => ![...document.querySelectorAll(".cell.red")].some((c) => c.textContent.includes("[PERSON-")));
  await shot(page, "retype-undone");

  // -- J, K, H and S ---------------------------------------------------------------------------------
  await page.locator("body").click({ position: { x: 5, y: 5 } });
  await page.keyboard.press("j");
  const first = await page.locator(".cell.orig mark.sel").first().getAttribute("data-finding");
  await page.keyboard.press("j");
  const second = await page.locator(".cell.orig mark.sel").first().getAttribute("data-finding");
  assert.notEqual(first, second, "J moves to the next item");
  await page.keyboard.press("k");
  assert.equal(await page.locator(".cell.orig mark.sel").first().getAttribute("data-finding"), first, "K moves back");
  await page.keyboard.press("s");
  await page.getByText("is now shown as written.").waitFor();
  await page.keyboard.press("h");
  await page.getByText("stays hidden.").waitFor();

  // -- a PDF: pages first, a box drawn round missed words, the page as it will be saved -------------
  await page.getByRole("button", { name: "← All files" }).click();
  await page.setInputFiles("input[type=file]", join(dir, "note.pdf"));
  await badge.waitFor({ timeout: 120000 });
  await page.locator(".head-red").getByText("To share").waitFor();
  await page.locator(".page-frame.shared img").first().waitFor();
  const boxes = await page.locator(".page-frame .pbox").count();
  await page.getByRole("button", { name: "Mark text", exact: true }).click();
  const frame = page.locator(".page-frame.orig").first();
  const at = await frame.boundingBox();
  // "seropositive" sits on the sixth line of the synthetic note (tests/fixtures/synthetic/generate.py).
  const word = await page.evaluate(() => {
    const line = 720 - 18 * 5;                     // text_stream(): 18 points apart from 720
    return { left: 72 + 63, top: 792 - line - 10, right: 72 + 125, bottom: 792 - line + 3 };
  });
  const sx = at.width / 612;
  const sy = at.height / 792;
  await page.mouse.move(at.x + word.left * sx, at.y + word.top * sy);
  await page.mouse.down();
  await page.mouse.move(at.x + word.right * sx, at.y + word.bottom * sy, { steps: 5 });
  await page.mouse.up();
  const markBox = page.getByRole("dialog", { name: "Mark missed information" });
  await markBox.waitFor();
  await page.locator(".page-row").first().locator(".pdraw.mark").waitFor();          // the box stays in view while it is asked about
  await markBox.locator("select").selectOption("PERSON");
  await markBox.getByRole("button", { name: "Replace it" }).click();
  await markBox.waitFor({ state: "detached" });
  await page.waitForFunction((n) => document.querySelectorAll(".page-frame .pbox").length > n, boxes);
  await shot(page, "pdf-marked");

  // -- a workbook as a grid --------------------------------------------------------------------------
  await page.getByRole("button", { name: "← All files" }).click();
  await page.setInputFiles("input[type=file]", join(dir, "patients.xlsx"));
  await badge.waitFor({ timeout: 120000 });
  await page.locator("table.sheet").first().waitFor();
  assert.ok(await page.locator("table.sheet thead th").count() >= 3, "column letters");
  await shot(page, "sheet");
  // A spreadsheet can also be read as text: one row per cell, with its place (2026-12-12).
  await page.getByRole("button", { name: "Text", exact: true }).click();
  await page.locator(".heads", { hasText: "To share" }).waitFor();
  assert.equal(await page.locator("table.sheet").count(), 0, "the grid gives way to the text");
  assert.ok(await page.locator(".cell.red .block").count() >= 3, "each cell is a row of the text");
  await page.getByRole("button", { name: "Grid", exact: true }).click();
  await page.locator("table.sheet").first().waitFor();

  // -- three files at once ----------------------------------------------------------------------------
  await page.getByRole("button", { name: "← All files" }).click();
  await page.setInputFiles("input[type=file]", [
    { name: "a.txt", mimeType: "text/plain", buffer: Buffer.from(NOTE) },
    { name: "b.txt", mimeType: "text/plain", buffer: Buffer.from(NOTE.replace("Mary", "Rose")) },
    { name: "note.docx", mimeType: "application/octet-stream", buffer: readFileSync(join(dir, "note.docx")) },
  ]);
  await page.getByText("3 files added.").waitFor();
  await shot(page, "queue");
  for (const name of ["a.txt", "b.txt", "note.docx"]) {
    const row = page.locator(".recent li", { hasText: name });
    await row.locator(".badge", { hasText: /Needs your check|Ready to share/ }).waitFor({ timeout: 120000 });
  }
  await page.locator(".recent li", { hasText: "b.txt" }).getByRole("button").click();
  await badge.waitFor();
  assert.ok(!(await sharedText()).includes("Rose"), "the second file opens checked");

  // -- the clinic's word lists (D-47) ---------------------------------------------------------------
  await page.locator("aside.sidebar").getByRole("button", { name: "Settings" }).click();
  await page.getByRole("heading", { name: "Word lists" }).waitFor();
  const listsSaved = page.getByText("The lists are used for every file you add from now on.");
  await page.getByLabel("Word or name to always replace").fill("Larkspur Wing");
  await page.getByLabel("Replace it as").selectOption("LOCATION");
  await page.locator(".word-lists").getByRole("button", { name: "Add", exact: true }).first().click();
  await page.locator(".word-lists .words li", { hasText: "Larkspur Wing" }).waitFor();     // saved as it is added
  await page.getByLabel("Word never to replace").fill("Heberden");
  await page.locator(".word-lists .add-word").nth(1).getByRole("button", { name: "Add" }).click();
  await page.locator(".word-lists .words li", { hasText: "Heberden" }).waitFor();
  await listsSaved.waitFor();
  await shot(page, "word-lists");
  await page.locator("aside.sidebar").getByRole("button", { name: "New file" }).click();
  await page.setInputFiles("input[type=file]", { name: "ward.txt", mimeType: "text/plain",
    buffer: Buffer.from("Seen in the Larkspur Wing. Exam notable for Heberden nodes.") });
  await badge.waitFor();
  const ward = await sharedText();
  assert.ok(!ward.includes("Larkspur") && ward.includes("[LOCATION-") && ward.includes("Heberden"), "the lists are used");

  // -- one decision per value, remembered for the next file (contract 0.12.0, D-53) -----------------
  // A synthetic sheet with 140 places over 14 values is approved with 14 decisions, and the next file
  // with the same names asks nothing that the first one settled.
  const NAMES = ["alicia", "beatriz", "carmen", "dolores", "esperanza", "fernanda", "graciela", "hortensia", "ines",
    "julieta", "katalina", "leonor", "marisol", "nayeli"];
  const visits = (n) => ["Patient: Mary Johnson  MRN: 4482913",
    ...Array.from({ length: n }, (_, v) => NAMES.map((name) => `Visit ${v}: spoke with her daughter ${name} about meds.`)).flat()]
    .join("\n");
  await page.getByRole("button", { name: "← All files" }).click();
  await page.setInputFiles("input[type=file]", { name: "visits.txt", mimeType: "text/plain", buffer: Buffer.from(visits(10)) });
  await badge.waitFor();
  await page.locator(".cell.orig").getByText("Visit 9").first().waitFor();
  // The rules ask about every one of these lower-case names; the models are sure of some of them.
  const asked = await page.locator(".checklist > li").count();
  if (process.env.E2E_MODELS) assert.ok(asked <= NAMES.length, "at most one question per value");
  else await page.getByText("14 to check (140 places)").waitFor();
  const checklist = page.locator(".tocheck");
  if (asked) await page.getByRole("button", { name: `${asked} to check before you approve` }).waitFor();
  if (!process.env.E2E_MODELS) {        // the picked value counts its places, and each one can be looked at
    await page.getByLabel("All 10 places").waitFor();
    const at = () => page.locator(".cell.orig mark.sel").first().getAttribute("data-finding");
    const firstPlace = await at();
    await page.getByRole("button", { name: "Next place" }).click();
    await page.locator(".stepper").getByText("2/10").waitFor();
    assert.notEqual(await at(), firstPlace, "the next place is picked in the document");
  }
  let decisions = 0;
  while (await checklist.count()) {
    await checklist.locator("ol.checklist > li > button.item").first().click();
    await page.getByRole("button", { name: "Keep it hidden", exact: true }).click();
    decisions += 1;
    await page.waitForFunction((left) => document.querySelectorAll(".checklist > li").length === left,
      asked - decisions);
    assert.ok(decisions <= asked, "one decision per value");
  }
  assert.equal(decisions, asked, "one decision settles every place of a value");
  assert.ok(!(await page.getByLabel(/I know of no remaining information/).isDisabled()), "the file can be approved");
  const settled = await sharedText();
  for (const name of NAMES) assert.ok(!settled.includes(` ${name} `), `${name} hidden everywhere`);
  await shot(page, "groups-settled");
  await page.getByRole("button", { name: "← All files" }).click();
  await page.setInputFiles("input[type=file]", { name: "visits2.txt", mimeType: "text/plain", buffer: Buffer.from(visits(2)) });
  await badge.waitFor();
  assert.equal(await page.locator(".tocheck").count(), 0, "the next file asks nothing settled before");
  if (!process.env.E2E_MODELS) {          // with the models none of these names is asked about, so none is remembered
    await page.locator("aside.sidebar").getByRole("button", { name: "Settings" }).click();
    await page.getByRole("heading", { name: "Remembered from your reviews" }).waitFor();
    assert.equal(await page.locator(".word-lists li", { hasText: "hidden" }).count(), NAMES.length, "remembered in Settings");
    await page.getByRole("button", { name: "Remove alicia" }).click();
    await listsSaved.waitFor();
    assert.equal(await page.getByRole("button", { name: "Remove alicia" }).count(), 0, "removed");
    await page.locator("aside.sidebar").getByRole("button", { name: "New file" }).click();
    await page.setInputFiles("input[type=file]", { name: "visits3.txt", mimeType: "text/plain", buffer: Buffer.from(visits(1)) });
    await badge.waitFor();
    await page.locator(".checklist button.item", { hasText: "alicia" }).waitFor();    // removed: asked again
    assert.equal(await page.locator(".checklist > li").count(), 1, "only the removed value is asked again");
    await shot(page, "groups-remembered");
  }

  // -- rows of a table that could point to one person (D-47) ---------------------------------------
  await page.getByRole("button", { name: "← All files" }).click();
  await page.setInputFiles("input[type=file]", { name: "ages.csv", mimeType: "text/csv", buffer: Buffer.from(TABLE) });
  await badge.waitFor();
  const riskCard = page.locator(".side .risk");
  await riskCard.getByText("6 of 6 rows").waitFor();
  await riskCard.getByRole("button", { name: "Group “Age” in ten-year bands" }).click();
  await riskCard.getByText("1 of 6 rows").waitFor();
  assert.ok((await sharedText()).includes("40-49"), "ages in bands");
  await shot(page, "risk");

  // -- a face and a QR code in a picture (D-47) ------------------------------------------------------
  await page.getByRole("button", { name: "← All files" }).click();
  await page.setInputFiles("input[type=file]", join(dir, "badge.png"));
  await badge.waitFor({ timeout: 120000 });
  await page.locator(".banner.warn", { hasText: "shows a face and a QR code" }).waitFor();
  await page.locator(".pmark.k-face").first().waitFor();
  await page.locator(".pmark.k-qr").first().waitFor();
  await shot(page, "marks");

  assert.deepEqual(errors, [], "no errors in the page");
  console.log("editing: all checks passed");
} finally {
  await browser.close();
  child.kill();
}
