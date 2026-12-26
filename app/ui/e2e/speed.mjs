// How long a large file takes to open and to scroll on the review screen. Not a test: it prints numbers.
// A 1,500-row sheet and a 100-page PDF, made here; synthetic data only. Rules only.
//   cd app/ui && npm run build && node e2e/speed.mjs
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { openBrowser, python, root, setUpVault, startEngine } from "./harness.mjs";

const RUNS = Number(process.env.RUNS ?? 3);
const dir = mkdtempSync(join(tmpdir(), "csa-speed-"));
execFileSync(python, ["-c", `
import sys
from tests.fixtures.synthetic.generate import PdfBuilder, pdf_builder, text_stream
b = PdfBuilder()
names = ["Mary Johnson", "Rosa Delgado", "Owen Bradley", "Lena Ferraro"]
for p in range(100):
    b.page(text_stream([f"Patient: {names[p % 4]}  MRN: {4482913 + p}", f"DOB: 03/{1 + p % 27:02d}/1961  Phone: (419) 555-{1000 + p}"]
        + [f"Visit {p + 1}, line {n}: range of motion and grip strength were recorded for both hands." for n in range(1, 26)]))
open(sys.argv[1], "wb").write(b.build())`, join(dir, "long.pdf")], { cwd: root });
const rows = ["MRN,Name,DOB,Phone,Email,City,Diagnosis,Medicine,Dose,Notes"];
for (let i = 0; i < 1500; i++) {
  rows.push([4482913 + i, ["Mary Johnson", "Rosa Delgado", "Owen Bradley"][i % 3], `${1 + i % 12}/${1 + i % 27}/19${40 + i % 50}`,
    `(419) 555-${1000 + i}`, `person${i}@example.org`, "Toledo", "Rheumatoid arthritis", "Methotrexate", `${10 + i % 15} mg weekly`, `Follow-up in ${4 + i % 9} weeks`].join(","));
}

const { child, hello } = await startEngine();
const { browser, page, errors } = await openBrowser(hello);
await page.addInitScript(() => {
  window.__long = [];
  try { new PerformanceObserver((l) => l.getEntries().forEach((e) => window.__long.push(e.duration))).observe({ entryTypes: ["longtask"] }); } catch { /* not in WebKit */ }
});
const median = (list) => [...list].sort((a, b) => a - b)[Math.floor(list.length / 2)];
const line = (what, list, unit = "ms") => console.log(`${what}: ${Math.round(median(list))} ${unit}  (${list.map((v) => Math.round(v)).join(", ")})`);

/** Opens the first file of the list and waits until `ready` is on the screen; milliseconds and blocked time. */
const open = async (ready) => {
  await page.keyboard.press("Control+1");
  await page.locator(".recent .item").first().waitFor();
  await page.waitForTimeout(700);
  return page.evaluate(async (what) => {
    const frame = () => new Promise((r) => requestAnimationFrame(r));
    window.__long.length = 0;
    const t0 = performance.now();
    document.querySelector(".recent .item").click();
    const there = () => [...document.querySelectorAll(what)].some((e) => (e.tagName !== "IMG" || e.naturalWidth > 0) && e.getClientRects().length);
    while (!there()) await frame();
    await frame(); await frame();
    const ms = performance.now() - t0;
    await new Promise((r) => setTimeout(r, 1200));
    return { ms, blocked: window.__long.reduce((a, b) => a + b, 0), nodes: document.querySelectorAll("*").length };
  }, ready);
};
/** Scrolls the document from the top to the end in steps, one a frame: the frames it took. */
const scroll = () => page.evaluate(async () => {
  const el = [...document.querySelectorAll(".panes .scroll, .panes .sheet-scroll")].sort((a, b) => (b.scrollHeight - b.clientHeight) - (a.scrollHeight - a.clientHeight))[0];
  const frame = () => new Promise((r) => requestAnimationFrame(r));
  el.scrollTop = 0;
  await frame(); await frame();
  window.__long.length = 0;
  const steps = 160;
  const far = el.scrollHeight - el.clientHeight;
  const times = [];
  let last = performance.now();
  for (let i = 1; i <= steps; i++) {
    el.scrollTop = (far * i) / steps;
    await frame();
    const now = performance.now();
    times.push(now - last);
    last = now;
  }
  times.sort((a, b) => a - b);
  await new Promise((r) => setTimeout(r, 300));
  return { p95: times[Math.floor(steps * 0.95)], worst: times[steps - 1], total: times.reduce((a, b) => a + b, 0), far,
    blocked: window.__long.reduce((a, b) => a + b, 0) };
});
/** A click on an item until it is shown as picked. */
const pickItem = (selector) => page.evaluate(async (what) => {
  const frame = () => new Promise((r) => requestAnimationFrame(r));
  const items = [...document.querySelectorAll(what)].filter((e) => { const r = e.getBoundingClientRect(); return r.width && r.top > 150 && r.bottom < innerHeight - 40; });
  const el = items.find((e) => !e.classList.contains("sel"));
  const t0 = performance.now();
  el.click();
  while (!document.querySelector(`${what}.sel`)) await frame();
  await frame(); await frame();
  return performance.now() - t0;
}, selector);

async function measure(name, ready, item) {
  const opens = [], scrolls = [], picks = [];
  for (let i = 0; i < RUNS; i++) {
    opens.push(await open(ready));
    scrolls.push(await scroll());
    picks.push(await pickItem(item));
    await page.keyboard.press("Escape");
  }
  line(`${name}: open`, opens.map((o) => o.ms));
  line(`${name}: open, screen blocked`, opens.map((o) => o.blocked));
  line(`${name}: elements on the page`, opens.map((o) => o.nodes), "");
  line(`${name}: scroll end to end in 160 steps, total`, scrolls.map((s) => s.total));
  line(`${name}: scroll, slow frame (95th)`, scrolls.map((s) => s.p95));
  line(`${name}: scroll, slowest frame`, scrolls.map((s) => s.worst));
  line(`${name}: scroll, screen blocked`, scrolls.map((s) => s.blocked));
  line(`${name}: click an item`, picks);
}

try {
  await page.goto(`http://127.0.0.1:${hello.port}/#token=${hello.token}`);
  await setUpVault(page);
  await page.setInputFiles("input[type=file]", { name: "patients.csv", mimeType: "text/csv", buffer: Buffer.from(rows.join("\n")) });
  await page.locator(".review .badge").waitFor({ timeout: 300_000 });
  await measure("sheet, 1,500 rows", "table.sheet mark", ".cell.orig mark");
  await page.keyboard.press("Control+1");
  await page.setInputFiles("input[type=file]", { name: "long.pdf", mimeType: "application/pdf", buffer: readFileSync(join(dir, "long.pdf")) });
  await page.locator(".review .badge").waitFor({ timeout: 300_000 });
  await page.locator(".page-frame.shared img").first().waitFor({ timeout: 300_000 });
  await measure("PDF, 100 pages", ".page-frame.orig img", ".page-frame.orig .pbox");
  if (errors.length) console.log("errors on the page:", errors);
} finally {
  await browser.close();
  child.kill();
}
