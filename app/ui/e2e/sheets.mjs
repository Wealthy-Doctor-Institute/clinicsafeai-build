// End-to-end test of a workbook on the screen (D-63): real names on the tabs, one grid in which a changed
// column has its codes beside it, both versions side by side, the names of the columns kept in view, the
// list of columns, Find across sheets, only the changed columns, a zoom that shows every column, the map
// beside the scroll bar, and a word marked in a column that was shared as written. Synthetic data only.
// Run from app/ui after `npm run build`:  node e2e/sheets.mjs   (SHOTS=<folder> saves screenshots)
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { openBrowser, python, root, setUpVault, shooter, startEngine } from "./harness.mjs";

const NAMES = ["Nora Halvorsen", "Ivan Petrov", "Lucia Marchetti", "Omar Haddad", "Tessa Brandt"];
const file = join(mkdtempSync(join(tmpdir(), "csa-sheets-")), "claims.xlsx");
execFileSync(python, ["-c", `
import sys
from tests.fixtures.synthetic.generate import _xl_cell, _xl_sheet, build_xlsx
names = ${JSON.stringify(NAMES)}
def sheet(rows):
    letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    return _xl_sheet([(n, [_xl_cell(f"{letters[c]}{n}", text) for c, text in enumerate(cells)], False) for n, cells in enumerate(rows, 1)])
head = ["patient_name", "dob", "visit_status"] + [f"measure_{i}" for i in range(1, 9)]
claims = [head] + [[names[i % 5], f"19{50 + i % 40}-03-{10 + i % 18}", "Completed"] + [f"{(i * 7 + k * 3) % 40 / 10:.1f}" for k in range(7)] + ["40.6" if i > 297 else "2.5"] for i in range(300)]
notes = [["note"], ["Seen with grace today."], ["Resubmitted."], [f"Called about {names[0]}."]]
more = [(f"Month {n}", sheet([["patient_name", "amount"], [names[n % 5], str(n)]]), False) for n in range(1, 9)]
open(sys.argv[1], "wb").write(build_xlsx([("Claims 2026", sheet(claims), False), ("Denials", sheet(notes), False)] + more))`, file], { cwd: root });

const shot = shooter("sheets-");
const { child, hello } = await startEngine();
const { browser, page, errors, refused } = await openBrowser(hello);
const tab = (name) => page.getByRole("tab", { name });
const front = () => page.getByRole("tab", { selected: true }).innerText();
const button = (name) => page.getByRole("button", { name, exact: true });
/** The names of the patients that stand where the version to share is drawn; there must be none. */
const leaked = () => page.evaluate((names) => [...document.querySelectorAll(".sheet-view .red")].filter((el) => el.offsetParent !== null)
  .map((el) => el.textContent).filter((text) => names.some((n) => text.includes(n))), NAMES);
const top = () => page.evaluate(() => document.querySelector(".panes .scroll").scrollTop);

try {
  await page.goto(`http://127.0.0.1:${hello.port}/#token=${hello.token}`);
  await setUpVault(page);
  await page.setInputFiles("input[type=file]", file);
  await page.locator(".review .badge").getByText("Needs your check").waitFor({ timeout: 180_000 });

  // -- the tabs: real names, what is still to check, and the sheet of the first item in front ------------
  assert.match(await front(), /^Denials\s*1$/, "the first item to check is on this sheet");
  await tab("Claims 2026").click();
  assert.equal(await front(), "Claims 2026");

  // -- one grid: a changed column stands twice, any other once -----------------------------------------------
  const row = await page.evaluate(() => [...document.querySelectorAll('.sheet-body tr[data-line="1"] td')].slice(0, 6)
    .map((td) => [td.className.replace(" alike", ""), td.textContent]));
  assert.deepEqual(row.map(([kind]) => kind), ["cell orig twice", "cell red twice", "cell orig twice", "cell red twice", "cell orig", "cell orig"]);
  assert.equal(row[0][1], NAMES[0]);
  assert.match(row[1][1], /^\[PATIENT-[0-9A-Z]{6}\]$/);
  assert.equal(row[3][1], "1950", "a date keeps its year");
  assert.equal(row[4][1], "Completed", "a column that is shared as written stands once");
  assert.deepEqual(await leaked(), [], "no name stands in a cell of the version to share");
  await shot(page, "one-grid");

  // -- both versions side by side, and each alone: the right version in the right place -------------------------
  await button("Side by side").click();
  await page.locator(".sheet-body .cell.red mark").first().waitFor();
  assert.deepEqual(await leaked(), [], "no name on the side to share");
  assert.ok((await page.locator(".sheet-body .cell.orig").innerText()).includes(NAMES[0]));
  await button("To share").click();
  await page.locator(".sheet-body .cell.red mark").first().waitFor();
  const alone = await page.locator(".sheet-view").innerText();
  assert.ok(!NAMES.some((n) => alone.includes(n)), "alone, the version to share shows no name anywhere");
  assert.deepEqual(await leaked(), []);
  assert.equal(await front(), "Sheet1", "the tab has the name of the download");
  await button("Original").click();
  assert.equal(await page.locator(".sheet-body .cell.red").count(), 0);
  await button("One grid").click();

  // -- the names of the columns stay in view, and every column is one click away ------------------------------------
  await page.evaluate(() => { document.querySelector(".panes .scroll").scrollTop = 4000; });
  await page.locator(".sheet-pair.kept").getByText("visit_status").waitFor();
  await page.locator(".columns button", { hasText: "measure_8" }).click();
  await page.waitForFunction(() => {
    const letter = document.querySelector("table.sheet thead th.found")?.getBoundingClientRect();
    const grid = document.querySelector(".sheet-body .sheet-scroll").getBoundingClientRect();
    return letter && letter.left >= grid.left && letter.right <= grid.right + 1;
  });
  assert.equal(await page.locator("table.sheet thead th.found").innerText(), "K");
  assert.ok(await top() > 3500, "the rows stay where they were");
  assert.match(await page.locator(".columns h2").innerText(), /2 of 11 changed/);

  // -- a zoom that shows every column, and back ------------------------------------------------------------------------
  await button("Fit").click();
  await page.waitForFunction(() => !document.querySelector(".sheet-view").classList.contains("more-right") && !document.querySelector(".sheet-view").classList.contains("more-left"));
  assert.ok(parseInt(await page.locator(".zoom button").nth(1).innerText(), 10) < 100);
  await button("Fit").click();
  await button("Zoom in").click();
  await button("110%").waitFor();
  await button("110%").click();
  await button("100%").waitFor();

  // -- only the changed columns -------------------------------------------------------------------------------------------
  await button("Changed columns only").click();
  assert.deepEqual(await page.locator(".sheet-top thead th[scope=col]").allInnerTexts(), ["A", "B"]);
  await page.locator(".columns button", { hasText: "visit_status" }).click();  // a column that is left out comes back when it is asked for
  await page.locator("table.sheet thead th.found", { hasText: "C" }).waitFor();
  assert.equal(await button("Changed columns only").getAttribute("aria-pressed"), "false");

  // -- Find: rows that are not drawn, other sheets, and a column that was left out ------------------------------------------
  await page.keyboard.press("Control+f");
  await page.getByLabel("Find in this file").fill("about nora");
  await page.locator(".find").getByText("1 of 1").waitFor();
  for (let i = 0; i < 100 && !(await front()).startsWith("Denials"); i++) await page.waitForTimeout(50);   // the count shows a moment before the sheet
  assert.match(await front(), /^Denials/, "the place found is on another sheet");
  await page.locator("td.found").first().waitFor();
  await page.getByLabel("Find in this file").fill("40.6");                     // near the end of the sheet
  for (let i = 0; i < 100 && await front() !== "Claims 2026"; i++) await page.waitForTimeout(50);   // the search before had "1 of 1" too
  await page.locator(".find").getByText(/^1 of \d+$/).waitFor();
  assert.equal(await front(), "Claims 2026");
  await page.keyboard.press("Shift+Enter");                                      // back from the first is the last
  await page.locator(".sheet-body tr[data-line='299'] td.found, .sheet-body tr[data-line='300'] td.found").first().waitFor();
  await shot(page, "found");
  await page.keyboard.press("Escape");
  await page.locator(".find").waitFor({ state: "detached" });
  assert.equal(await page.locator("td.found").count(), 0);

  // -- the map beside the scroll bar: a click goes to that part of the sheet -------------------------------------------------
  const map = await page.locator(".map").boundingBox();
  await page.mouse.click(map.x + map.width / 2, map.y + map.height / 2);
  const [at, whole] = [await top(), await page.evaluate(() => document.querySelector(".panes .scroll").scrollHeight)];
  assert.ok(Math.abs(at / whole - 0.5) < 0.1, `the middle of the sheet (${at} of ${whole})`);

  // -- from sheet to sheet with the keyboard, and all of them in a list ---------------------------------------------------------
  await page.keyboard.press("Control+PageDown");
  assert.match(await front(), /^Denials/);
  await page.keyboard.press("Control+PageUp");
  assert.equal(await front(), "Claims 2026");
  await button("All sheets").click();
  await page.getByRole("dialog", { name: "All sheets" }).getByRole("button", { name: "Month 8" }).click();
  assert.equal(await front(), "Month 8");
  await page.waitForFunction(() => {
    const mine = document.querySelector(".sheet-tabs .on").getBoundingClientRect(), row = document.querySelector(".sheet-tabs").getBoundingClientRect();
    return mine.left >= row.left - 1 && mine.right <= row.right + 1;
  });
  assert.equal(await page.getByRole("dialog", { name: "All sheets" }).count(), 0);

  // -- a word marked in a column that was shared as written: it gets its place for the code, and keeps it ---------------------------
  await tab("Claims 2026").click();
  await page.evaluate(() => { document.querySelector(".panes .scroll").scrollTop = 0; });
  await page.locator('.sheet-body tr[data-line="1"] td .u span', { hasText: /^Completed$/ }).click();
  const question = page.getByRole("dialog", { name: "Mark missed information" });
  await question.getByText("“Completed”").waitFor();
  await question.getByLabel("Everywhere in this file").uncheck();
  await question.getByRole("button", { name: /^Replace/ }).click();
  await question.waitFor({ state: "detached" });
  const third = () => page.evaluate(() => [...document.querySelectorAll('.sheet-body tr[data-line="1"] td')].slice(4, 6).map((td) => td.textContent));
  assert.match((await third())[1], /^\[PATIENT-/, "the code stands beside the word");
  await page.locator(".history button").first().click();
  await page.waitForFunction(() => document.querySelectorAll('.sheet-body tr[data-line="1"] td')[5].textContent === "Completed");
  assert.deepEqual(await third(), ["Completed", "Completed"], "taken back, the grid does not move");

  // -- the narrow sidebar leaves its width to the sheet -----------------------------------------------------------------------------------
  const before = (await page.locator(".sheet-view").boundingBox()).width;
  await page.keyboard.press("Control+b");
  await page.waitForFunction((w) => document.querySelector(".sheet-view").getBoundingClientRect().width > w + 100, before);
  await page.locator(".open-files button").first().waitFor();
  await shot(page, "narrow");
  await page.keyboard.press("Control+b");

  assert.deepEqual(errors, [], "no errors in the page");
  assert.deepEqual(refused, [], "no request was refused");
  console.log("e2e sheets passed: real tab names, one grid, side by side, names kept in view, list of columns, zoom, changed columns only, " +
    "Find across sheets, the map, keys and list for the sheets, a word marked in an unchanged column, narrow sidebar");
} finally {
  await browser.close();
  child.kill();
}
