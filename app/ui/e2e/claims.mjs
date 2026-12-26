// End-to-end test with a large claims export (D-27): upload, review screen, approve, download.
// Uses E2E_CLAIMS=<path to a synthetic claims CSV>; without it, a generated synthetic export.
// Run from app/ui after `npm run build`:  node e2e/claims.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

import { approve, openBrowser, setUpVault, shooter, startEngine } from "./harness.mjs";

function synthetic(rows = 1500) {
  const lines = ["claim_id,patient_ref,date_of_service,payer_name,provider_name,total_charges,total_receipts,tebra_status,days_since_dos,aging_bucket"];
  const payers = ["Health Net Direct Network", "Caremore Senior Anthem", "Blue Shield Senior"];
  const statuses = ["Completed", "Pending", "Ready"];
  for (let i = 0; i < rows; i++) {
    const days = 10 + (i * 7) % 500;
    lines.push([700001 + i, 500100 + (i * 7) % 400, `2025-${String(1 + (i % 12)).padStart(2, "0")}-${String(1 + (i % 27)).padStart(2, "0")}`,
      payers[i % 3], `"Dr. Lena Ferraro, DO"`, 100 + i, `-${(i * 3.1) % 300}`.slice(0, 7), statuses[i % 3], days,
      days > 120 ? "120+" : days > 90 ? "91-120" : days > 60 ? "61-90" : days > 30 ? "31-60" : "0-30"].join(","));
  }
  return Buffer.from(lines.join("\n") + "\n", "utf-8");
}

const data = process.env.E2E_CLAIMS ? readFileSync(process.env.E2E_CLAIMS) : synthetic();
const shot = shooter("claims-");
const { child, hello } = await startEngine();
const { browser, page, errors, refused } = await openBrowser(hello);
try {
  await page.goto(`http://127.0.0.1:${hello.port}/#token=${hello.token}`);
  await setUpVault(page);
  const t0 = Date.now();
  await page.setInputFiles("input[type=file]", { name: "claims-for-import.csv", mimeType: "text/csv", buffer: data });
  await page.locator(".review .badge").getByText(/Ready to share|Needs your check/).waitFor({ timeout: 180_000 });
  const opened = (Date.now() - t0) / 1000;
  await shot(page, "review");
  assert.equal(await page.locator(".checklist button.item").count(), 0, "no items to check in a claims export");
  await page.getByRole("button", { name: "Side by side" }).click();         // the one grid is tested in sheets.mjs
  // The grid draws the rows in view only. The last row can be reached, both sides show the same rows at the
  // same height and the same column first, and a cut edge says that more follows.
  const rowsHere = (side) => page.evaluate((s) => [...document.querySelectorAll(`.sheet-body .cell.${s} tbody tr`)]
    .map((tr) => `${tr.querySelector("th").textContent}@${Math.round(tr.getBoundingClientRect().top)}`), side);
  assert.ok((await rowsHere("orig")).length < 80, "only the rows in view are drawn");
  assert.ok(await page.evaluate(() => document.querySelector(".sheet-view").classList.contains("more-right")), "the cut edge is shaded");
  await page.evaluate(() => { document.querySelector(".scroll").scrollTop = 1e9; document.querySelector(".sheet-body .orig .sheet-scroll").scrollLeft = 1e9; });
  const total = data.toString("utf-8").trim().split(/\r?\n/).length;
  await page.locator(".sheet-body .cell.red th", { hasText: new RegExp(`^${total}$`) }).waitFor();
  assert.deepEqual(await rowsHere("red"), await rowsHere("orig"), "both sides show the same rows, line by line");
  await page.waitForFunction(() => {
    const at = [...document.querySelectorAll(".sheet-view .sheet-scroll, .sheet-view .sheet-bar")].map((el) => el.scrollLeft);
    return at[0] > 0 && new Set(at).size === 1 && !document.querySelector(".sheet-view").classList.contains("more-right");
  });
  await shot(page, "end");
  // J and K bring an item into view however far away its row is, and a word in the grid can be marked.
  const pickedInView = () => page.waitForFunction(() => {
    const box = document.querySelector(".cell.orig mark.sel")?.getBoundingClientRect();
    const pane = document.querySelector(".sheet-body .cell.orig").getBoundingClientRect();
    return box && box.top > 150 && box.bottom < innerHeight && box.left >= pane.left && box.right <= pane.right;
  });
  await page.keyboard.press("j");
  await pickedInView();
  assert.ok((await rowsHere("orig")).some((r) => r.startsWith("2@")), "the first item is in the second row");
  await page.keyboard.press("k");
  await pickedInView();
  assert.ok((await rowsHere("orig")).some((r) => r.startsWith(`${total}@`)), "K goes round to the last row");
  await page.keyboard.press("Escape");
  await page.evaluate(() => { document.querySelector(".scroll").scrollTop = 0; });
  const word = page.locator(".sheet-body .cell.orig td .u span", { hasText: /^claim_id$/ });
  await word.click();
  const question = page.getByRole("dialog", { name: "Mark missed information" });
  await question.getByText("“claim_id”").waitFor();
  await question.getByRole("button", { name: "Cancel" }).click();
  await approve(page);
  await page.getByText("Business Associate Agreement").waitFor();          // R5.7 reminder
  await page.getByRole("button", { name: "I understand" }).click();
  const [download] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("button", { name: "Download for AI" }).click(),
  ]);
  const text = readFileSync(await download.path(), "utf-8");
  const rows = text.trim().split(/\r?\n/);
  assert.equal(rows.length, data.toString("utf-8").trim().split(/\r?\n/).length, "every row downloaded");
  // The codes themselves are random letters and digits, so one can look like a claim number by
  // chance (about one run in six with 1,900 codes): take the codes out before looking for a leak.
  const bare = text.replace(/\[[A-Z_]+-[0-9A-Z]{6}\]/g, "[]");
  assert.ok(!/\b70000\d\b/.test(bare) && !/\b5\d{5}\b/.test(bare), "claim and patient codes replaced");
  assert.ok((text.match(/\[ID-[0-9A-Z]{6}\]/g) ?? []).length >= rows.length - 1 || process.env.E2E_CLAIMS,
    "one code per claim");
  assert.deepEqual(errors, [], "no page errors");
  console.log(`e2e claims passed: ${rows.length - 1} rows, review screen ready in ${opened.toFixed(1)} s, ` +
              `${refused.length} refused requests`);
} finally {
  await browser.close();
  child.kill();
}
