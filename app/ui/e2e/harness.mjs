// Shared set-up for the end-to-end tests: starts tests/e2e/serve_e2e.py, opens Chromium (or the
// browser E2E_BROWSER names: webkit, the engine of the macOS app window; firefox), sets up the vault
// through the screen. Synthetic data only.
import { spawn } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const playwright = require("playwright");
export const browserName = process.env.E2E_BROWSER ?? "chromium";
if (!["chromium", "webkit", "firefox"].includes(browserName)) throw new Error(`E2E_BROWSER: ${browserName}`);

const here = dirname(fileURLToPath(import.meta.url));
export const root = join(here, "..", "..", "..");
export const python = process.env.PYTHON ??
  join(root, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
export const PIN = "246813";
export const PASSWORD = "blue kettle seven";

/** Starts tests/e2e/serve_e2e.py, or with E2E_APP=<path to a built or installed ClinicSafeAI> that
 * app in headless mode (development key store and disk switches, a temporary home; formats.mjs only,
 * since the built app has no test stand-ins). A windowed Windows build has no console, so in the
 * build workflow (CI=true) the app writes its start-up line to a file, which is read here. */
export function startEngine(extra = [], { models = Boolean(process.env.E2E_MODELS) } = {}) {
  const built = process.env.E2E_APP;
  if (built && extra.length) throw new Error("this test needs serve_e2e.py; run it without E2E_APP");
  const command = built ?? python;
  const handshake = built && process.env.CI === "true" ? join(mkdtempSync(join(tmpdir(), "csa-hs-")), "hello.json") : null;
  const args = built
    ? ["--headless", "--no-browser", ...(models ? [] : ["--rules-only"]),
      ...(handshake ? ["--handshake-file", handshake] : [])]
    : [join(root, "tests", "e2e", "serve_e2e.py"), ...(models ? ["--models"] : []), ...extra];
  const env = { ...process.env, ...(models ? {} : { DEID_DEV_UNVERIFIED_MODELS: "1" }),
    ...(built ? { DEID_DEV_MEMORY_KEYSTORE: "1", DEID_DEV_ALLOW_UNENCRYPTED_DISK: "1",
      CLINICSAFEAI_HOME: mkdtempSync(join(tmpdir(), "csa-home-")) } : {}) };
  // A Mac or Windows app must read pictures with the program inside it, not with the one these tests read downloads with (D-57).
  if (built && process.platform !== "linux") delete env.DEID_TESSERACT;
  // A packaged CI run gets its port and token from the handshake file. An unread
  // stdout pipe can fill with audit events and block the engine during longer runs.
  const child = spawn(command, args, { cwd: root, env, stdio: ["ignore", handshake ? "ignore" : "pipe", "ignore"] });
  return new Promise((resolve, reject) => {
    let buf = "";
    const timer = setTimeout(() => reject(new Error("engine did not start in 300 s")), 300_000);
    const done = (line) => {
      clearTimeout(timer);
      resolve({ child, hello: JSON.parse(line).clinicsafeai_engine });
    };
    if (handshake) {
      const poll = setInterval(() => {
        if (!existsSync(handshake)) return;
        const text = readFileSync(handshake, "utf-8");
        if (text.includes("\n")) {
          clearInterval(poll);
          done(text.split("\n")[0]);
        }
      }, 250);
      child.on("exit", () => clearInterval(poll));
    } else {
      const readHello = (d) => {
        buf += d;
        if (!buf.includes("\n")) return;
        child.stdout.off("data", readHello);
        child.stdout.resume(); // drain later events without retaining them or replaying the handshake
        done(buf.split("\n")[0]);
        buf = "";
      };
      child.stdout.on("data", readHello);
    }
    child.on("exit", (code) => reject(new Error(`engine exited with ${code}`)));
  });
}

export async function openBrowser(hello) {
  // Scroll bars are drawn, as in the app window; Playwright hides them in Chromium unless told not to.
  const browser = await playwright[browserName].launch(browserName === "chromium" ? { ignoreDefaultArgs: ["--hide-scrollbars"] } : {});
  const context = await browser.newContext({ acceptDownloads: true, viewport: { width: 1440, height: 900 } });
  // WebKit and Firefox have no clipboard permissions to grant; no test reads the clipboard back.
  if (browserName === "chromium") {
    await context.grantPermissions(["clipboard-read", "clipboard-write"], { origin: `http://127.0.0.1:${hello.port}` });
  }
  const page = await context.newPage();
  const errors = [];
  const refused = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  // The browser also logs refused requests; the tests check those separately.
  page.on("console", (m) => m.type() === "error" && !m.text().startsWith("Failed to load resource") && errors.push(m.text()));
  page.on("response", (r) => r.status() >= 400 && refused.push(`${r.status()} ${new URL(r.url()).pathname}`));
  return { browser, page, errors, refused };
}

export function shooter(prefix = "") {
  const shots = process.env.SHOTS;
  if (shots) mkdirSync(shots, { recursive: true });
  let step = 0;
  return async (page, name) => {
    if (shots) await page.screenshot({ path: join(shots, `${prefix}${String(++step).padStart(2, "0")}-${name}.png`) });
  };
}

/** First run: choose the password, the PIN and the retention period, store the passphrase, continue to Files. */
export async function setUpVault(page, pin = PIN) {
  await page.getByRole("heading", { name: "Set up ClinicSafeAI" }).waitFor();
  await page.getByLabel("Choose a password (10 or more characters)").fill(PASSWORD);
  await page.getByLabel("Enter the password again").fill(PASSWORD);
  await page.getByRole("button", { name: "Continue" }).click();
  await page.getByLabel("Choose a PIN (6 or more characters)").fill(pin);
  await page.getByRole("button", { name: "Set up" }).click();
  await page.getByRole("heading", { name: "Save your recovery passphrase" }).waitFor();
  const passphrase = (await page.locator("p.passphrase").innerText()).trim();
  await page.getByLabel("I have stored the recovery passphrase somewhere safe.").check();
  await page.getByRole("button", { name: "Continue" }).click();
  await page.getByText("Drop a file here").waitFor();
  return passphrase;
}

/** The password when the app has started, or in place of the PIN. */
export async function signIn(page, password = PASSWORD) {
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
}

/** Hide every "Needs your check" item, waiting for the list to shrink after each decision. */
export async function removeAllReviewItems(page) {
  const items = page.locator(".checklist button.item");          // one row for each value (D-53)
  for (let left = await items.count(); left > 0; left = await items.count()) {
    await items.first().click();
    await page.getByRole("button", { name: "Keep it hidden", exact: true }).click();
    await page.waitForFunction((n) => document.querySelectorAll(".checklist button.item").length < n, left);
  }
}

/** Select text the check missed in the original pane and replace it (R2.7). Returns false if the
 * text is not in an unmarked part of the original pane. */
export async function markMissed(page, text, category) {
  const selected = await page.evaluate((target) => {
    for (const el of document.querySelectorAll(".cell.orig [data-unit] [data-start]")) {
      const node = el.firstChild;
      const at = node?.textContent?.indexOf(target) ?? -1;
      if (!node || at < 0 || el.tagName === "MARK") continue;
      const range = document.createRange();
      range.setStart(node, at);
      range.setEnd(node, at + target.length);
      const sel = window.getSelection();
      sel.removeAllRanges();
      sel.addRange(range);
      el.closest(".scroll").dispatchEvent(new MouseEvent("mouseup", { bubbles: true }));
      return true;
    }
    return false;
  }, text);
  if (!selected) return false;
  const addCard = page.getByRole("dialog", { name: "Mark missed information" });
  await addCard.getByText(`“${text}”`).waitFor();
  await addCard.locator("select").selectOption(category);
  await addCard.getByRole("button", { name: "Replace it" }).click();
  await page.waitForFunction((t) => ![...document.querySelectorAll(".cell.red")].some((c) => c.textContent.includes(t)), text);
  return true;
}

export async function approve(page) {
  await page.getByLabel("I know of no remaining information that could identify the patient.").check();
  await page.getByRole("button", { name: "Approve", exact: true }).click();
  await page.locator(".review .badge").getByText("Approved").waitFor();
}
