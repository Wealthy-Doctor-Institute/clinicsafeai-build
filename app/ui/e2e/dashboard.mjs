// End-to-end test of the main page and the dashboard (D-64): the main page says what to do and leaves room
// round it on a large monitor, the dashboard's figures are the engine's own, an answer restored now is
// counted now, and neither screen scrolls sideways in a small window. Synthetic data only: the history is
// the invented one of serve_e2e.py --past.
// Run from app/ui after `npm run build`:  node e2e/dashboard.mjs   (SHOTS=<folder> saves screenshots)
import assert from "node:assert/strict";

import { approve, openBrowser, PIN, removeAllReviewItems, setUpVault, shooter, startEngine } from "./harness.mjs";

const shot = shooter("dashboard-");
const { child, hello } = await startEngine(["--past", "120", "--drive-encrypted"]);
const { browser, page, errors } = await openBrowser(hello);
const base = `http://127.0.0.1:${hello.port}`;
const history = async () => (await (await fetch(`${base}/v1/history`, { headers: { Authorization: `Bearer ${hello.token}` } })).json());
const go = (name) => page.locator(".sidebar nav").getByRole("button", { name, exact: true }).click();
const tile = (label) => page.locator(".figures-row > div", { has: page.getByText(label, { exact: true }) });
const figure = async (label) => Number((await tile(label).locator("b").textContent()).replaceAll(",", ""));
const sideways = () => page.evaluate(() => {
  const screen = document.querySelector(".screen");
  return [document.documentElement, screen].map((e) => e.scrollWidth - e.clientWidth);
});

try {
  await page.goto(`${base}/#token=${hello.token}`);
  await setUpVault(page);

  // -- the main page: what to do, at a size a person can take in ---------------------------------------------
  await page.getByRole("heading", { name: "Hide patient details before a file goes to AI" }).waitFor();
  assert.deepEqual(await page.locator(".way h2").allTextContents(),
    ["Add a file or paste text", "Check what was found", "Approve it and give the copy to your AI", "Paste the answer, and the names come back"]);
  await page.setViewportSize({ width: 2560, height: 1392 });
  const sizes = await page.evaluate(() => [".drop", ".paste textarea", ".way", ".ways-in"].map((s) => {
    const box = document.querySelector(s).getBoundingClientRect();
    return { s, share: (box.width * box.height) / (window.innerWidth * window.innerHeight), bottom: box.bottom };
  }));
  for (const { s, share, bottom } of sizes) assert.ok(share < 0.25 && bottom < 1392 * 0.75, `${s} takes ${share} of a large screen, down to ${bottom}`);
  await shot(page, "main");
  await page.locator(".way").getByRole("button", { name: "Restore names" }).click();
  await page.getByRole("textbox", { name: "AI answer" }).waitFor();
  await go("New file");

  // -- the last files lead to their line in the history -----------------------------------------------------
  const before = await history();
  await page.locator(".last-files tbody tr").first().click();
  await page.locator(".history tr.on", { hasText: before.items[0].task_id }).waitFor();

  // -- the dashboard's figures are the engine's ------------------------------------------------------------
  await page.keyboard.press("Control+2");
  await page.getByRole("heading", { name: "Dashboard" }).waitFor();
  await tile("Files checked").waitFor();
  const from = (days) => { const at = new Date(); return new Date(at.getFullYear(), at.getMonth(), at.getDate() - days + 1); };
  for (const days of [30, 7]) {
    await page.getByRole("button", { name: `${days} days`, exact: true }).click();
    const mine = before.items.filter((r) => new Date(r.created_at) >= from(days));
    assert.equal(await figure("Files checked"), mine.length, `files in ${days} days`);
    assert.equal(await figure("Details hidden"), mine.reduce((n, r) => n + r.entities - r.kept, 0), `hidden in ${days} days`);
    assert.equal(await figure("AI answers restored"),
      before.restored.filter((d) => new Date(`${d.day}T00:00:00`) >= from(days)).reduce((n, d) => n + d.answers, 0), `restored in ${days} days`);
    assert.equal(await page.locator(".plot li").count(), days, "a place for every day");
    // D-67: every file is a dot of its own, and the parts under the figure add up to it.
    assert.equal(await page.locator(".plot.of-dots i").count(), mine.length, `a dot for every file in ${days} days`);
    const parts = await page.locator(".parts .figures").allTextContents();
    assert.equal(parts.reduce((n, p) => n + Number(p), 0), mine.length, `the parts of ${days} days`);
  }
  await page.getByRole("button", { name: "30 days", exact: true }).click();
  const bar = page.locator(".plot li", { has: page.locator(".stack .downloaded") }).first();
  await bar.hover();
  await page.locator(".tip", { hasText: "Details hidden" }).waitFor();
  assert.equal(await page.locator(".guard li.ok", { hasText: "Drive encryption" }).count(), 1, "a confirmed drive is shown as on");
  assert.equal(await page.locator(".guard li.warn", { hasText: "Detection models" }).count(), process.env.E2E_MODELS ? 0 : 1, "models that are not verified are not shown as in place");
  await shot(page, "figures");

  // -- a file, its download and the answer with the names back, counted as they happen --------------------------
  const files = await figure("Files checked"), answers = await figure("AI answers restored");
  await go("New file");
  await page.setInputFiles("input[type=file]", { name: "Smith visit.txt", mimeType: "text/plain", buffer: Buffer.from("Patient: Mary Johnson\nMRN: 4482913\nSeen today.") });
  await page.locator(".review .badge").waitFor();
  const code = /\[PATIENT-[0-9A-Z]{6}\]/.exec(await page.locator(".review").textContent())?.[0];
  assert.ok(code, "the patient has a code");
  await approve(page);
  await go("Restore names");
  await page.getByRole("textbox", { name: "AI answer" }).fill(`Please call ${code}.`);
  await page.locator("[data-focus='pin']").fill(PIN);
  await page.locator(".restore form").getByRole("button", { name: "Restore names" }).click();
  await page.locator(".result", { hasText: "Mary Johnson" }).waitFor();
  await go("Dashboard");
  await tile("Files checked").waitFor();
  assert.equal(await figure("Files checked"), files + 1);
  assert.equal(await figure("AI answers restored"), answers + 1);
  await page.locator(".last-files tbody tr", { hasText: "Smith visit.txt" }).click();         // open: its name, and the file itself
  await page.locator(".review .badge").waitFor();

  // -- a file that waits for the reviewer is the yellow dot, for as long as it waits (D-67) ----------------------
  await go("New file");
  await page.setInputFiles("input[type=file]", { name: "Daughter.txt", mimeType: "text/plain", buffer: Buffer.from("Patient: Mary Johnson\nSpoke with her daughter alicia.") });
  await page.locator(".review .badge").getByText("Needs your check").waitFor();
  await go("Dashboard");
  await page.locator(".parts li", { hasText: "Needs your check" }).waitFor();
  assert.equal(await page.locator(".of-dots .waiting i").count(), 1);
  await page.locator(".sidebar .open-files button", { hasText: "Daughter.txt" }).click();
  await page.locator(".checklist button.item").first().waitFor();
  await removeAllReviewItems(page);
  await page.locator(".review .badge").getByText("Ready to share").waitFor();
  await go("Dashboard");
  await page.locator(".plot.of-dots").waitFor();
  assert.equal(await page.locator(".of-dots .waiting").count(), 0, "decided: nothing waits");

  // -- every screen starts at the same place (D-67) ---------------------------------------------------------------
  const starts = new Map();
  for (const name of ["New file", "Dashboard", "Shared files", "History", "Restore names", "People", "Test lab", "Settings", "How it works"]) {
    await go(name);
    await page.waitForTimeout(150);
    starts.set(name, await page.locator(".screen h1").evaluate((h) => { const box = h.getBoundingClientRect(); return `${Math.round(box.left)},${Math.round(box.top + box.height / 2)}`; }));
  }
  assert.equal(new Set(starts.values()).size, 1, `titles at ${JSON.stringify([...starts])}`);

  // -- small windows -----------------------------------------------------------------------------------------
  for (const [width, height] of [[1280, 800], [960, 540], [700, 900]]) {
    await page.setViewportSize({ width, height });
    for (const name of ["New file", "Dashboard", "Restore names"]) {
      await go(name);
      await page.waitForTimeout(150);
      assert.deepEqual(await sideways(), [0, 0], `${name} at ${width} by ${height} scrolls sideways`);
      if (name !== "Restore names") {
        const cut = await page.evaluate(() => [...document.querySelectorAll(".panel, .ways-in, .way li")].filter((e) => e.scrollWidth > e.clientWidth + 1).map((e) => e.className));
        assert.deepEqual(cut, [], `${name} at ${width} by ${height} cuts something off`);
      }
    }
  }

  // -- Chinese: both screens in words of their own --------------------------------------------------------------
  await page.setViewportSize({ width: 1440, height: 900 });
  await go("Settings");
  await page.getByRole("radio", { name: "简体中文" }).click();
  await go("总览");
  await page.getByText("已检查的文件", { exact: true }).first().waitFor();
  await go("新建文件");
  await page.getByRole("heading", { name: "文件交给 AI 之前，先隐藏患者信息" }).waitFor();

  assert.deepEqual(errors, []);
  console.log("dashboard: passed");
} finally {
  await browser.close();
  child.kill();
}
