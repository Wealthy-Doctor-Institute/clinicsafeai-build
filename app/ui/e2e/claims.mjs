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
  assert.equal(await page.locator(".checklist button").count(), 0, "no items to check in a claims export");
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
