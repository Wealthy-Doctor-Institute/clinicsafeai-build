// End-to-end test of every screen feature against a real engine. Synthetic data only.
// Setup and recovery passphrase (R7.5), review (R2.1-R2.9), approve and download with the header
// line (R5.1-R5.7), report on screen and as PDF (R6), copy, restore (R7.2, R7.3), lock and unlock
// (F-08: password and PIN, spec 9.4: waits), settings: password, PIN, retention, delete a patient (R7.4), recovery.
// Run from app/ui after `npm run build`:  node e2e/flow.mjs   (SHOTS=<folder> saves screenshots)
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

import { approve, markMissed, openBrowser, PASSWORD, PIN, removeAllReviewItems, setUpVault, shooter, signIn, startEngine } from "./harness.mjs";

const NOTE = [
  "Patient: Mary Johnson  MRN: 4482913",
  "DOB: 03/14/1961  Phone: (419) 555-0182",
  "Johnson, Mary was seen for follow-up of seropositive RA.",
  "Spoke with her daughter alicia who manages meds.",
  "Lives near the Tamarack Inn; works at Ely Lumber Co.",
  "Her late husband was the town's only farrier.",
  "Mary will return in six weeks. Methotrexate 15 mg weekly.",
  "Exam notable for Heberden nodes.",
].join("\n");
const SEEDED = ["Mary", "Johnson", "4482913", "03/14/1961", "555-0182", "alicia", "Ely Lumber"];
const NEW_PIN = "975310";
const RECOVERED_PIN = "864200";
const NEW_PASSWORD = "green lamp twelve";
const RECOVERED_PASSWORD = "yellow train nine";

const shot = shooter("flow-");
// The second check always reports "Heberden", as OpenMed did in a synthetic note (D-22).
const { child, hello } = await startEngine(["--second-check", "Heberden"]);
const { browser, page, errors, refused } = await openBrowser(hello);
const base = `http://127.0.0.1:${hello.port}/`;
const badge = page.locator(".review .badge");
/** The picked item says which of the two choices holds. */
const chosen = (choice) => page.locator(".settled .choice button[aria-pressed='true']", { hasText: choice }).waitFor();

try {
  // R1.2: without the token the screen only says where to open it.
  await page.goto(base);
  await page.getByRole("heading", { name: "Open ClinicSafeAI from its window" }).waitFor();

  // R7.5, F-08 First run: the passwords must match; the passphrase is shown once and must be confirmed.
  await page.goto(`${base}#token=${hello.token}`);
  await page.getByRole("heading", { name: "Set up ClinicSafeAI" }).waitFor();
  assert.ok(!page.url().includes("token"), "token removed from the address bar");
  const goOn = page.getByRole("button", { name: "Continue" });
  await page.getByLabel("Choose a password (10 or more characters)").fill("too short");
  await page.getByText("1 more", { exact: true }).waitFor();
  await page.getByLabel("Choose a password (10 or more characters)").fill(PASSWORD);
  await page.getByLabel("Enter the password again").fill("blue kettle eight");
  await page.getByText("The passwords don't match yet.").waitFor();
  assert.ok(await goOn.isDisabled(), "Continue is off until the passwords match");
  await shot(page, "setup");
  // One that is long enough and easy is refused by the engine, and can be changed at once.
  await page.getByLabel("Choose a password (10 or more characters)").fill("1234567890");
  await page.getByLabel("Enter the password again").fill("1234567890");
  await goOn.click();
  await page.getByLabel("Choose a PIN (6 or more characters)").fill(PIN);
  await page.getByRole("button", { name: "Set up" }).click();
  await page.getByText("Please choose a password of 10 to 128 characters that is harder to guess").waitFor();
  const passphrase = await setUpVault(page);
  assert.ok(passphrase.length >= 24, "a recovery passphrase was shown");
  await shot(page, "home");

  // R2.1 Upload; R2.3-R2.6 review.
  await page.setInputFiles("input[type=file]", {
    name: "johnson_mary_4482913.txt", mimeType: "text/plain", buffer: Buffer.from(NOTE, "utf-8"),
  });
  await badge.getByText("Needs your check").waitFor();
  const shared = page.locator(".cell.red");
  const redactedText = (await shared.allInnerTexts()).join("\n");
  for (const value of ["Mary", "Johnson", "4482913", "555-0182", "Ely Lumber", "alicia"]) {
    assert.ok(!redactedText.includes(value), `shared version hides ${value}`);
  }
  await shot(page, "review");

  // D-25: Keep is final. The kept item leaves the list straight away, shows "Shown as written" when
  // picked again, and the download keeps the text (the final check permits what the reviewer kept).
  const eponym = page.locator(".checklist button.item", { hasText: "Heberden" });
  await eponym.click();
  const eponymId = await page.locator(".cell.orig mark.sel").first().getAttribute("data-finding");
  await page.getByRole("button", { name: "Show it as written", exact: true }).click();
  await page.getByText("“Heberden” is now shown as written.").waitFor();
  await page.waitForFunction(() => ![...document.querySelectorAll(".checklist button.item")].some((b) => b.textContent.includes("Heberden")));
  await page.waitForFunction((id) => document.querySelector(`.cell.orig mark[data-finding="${id}"]`)
    ?.classList.contains("s-kept_by_user"), eponymId);
  assert.ok((await page.locator(".cell.red").allTextContents()).join("\n").includes("Heberden"), "kept text is shared as is");
  await shot(page, "kept");

  if (process.env.E2E_MODELS) {
    // D-23: a model reports the daughter's lower-case name, and after a family word it is replaced
    // without asking.
    assert.equal(await page.locator(".checklist button.item", { hasText: "alicia" }).count(), 0, "alicia is not asked");
    assert.ok(!(await page.locator(".cell.red").allTextContents()).join("\n").includes("alicia"), "alicia replaced");
  } else {
    // With the rules only, "alicia" is asked. Show it, then hide it again: decisions can be
    // revised before approval.
    await page.locator(".checklist button.item", { hasText: "alicia" }).click();
    const itemId = await page.locator(".cell.orig mark.sel").first().getAttribute("data-finding");
    await page.getByRole("button", { name: "Show it as written", exact: true }).click();
    const item = page.locator(`.cell.orig mark[data-finding="${itemId}"]`);
    await page.waitForFunction((id) => document.querySelector(`.cell.orig mark[data-finding="${id}"]`)
      ?.classList.contains("s-kept_by_user"), itemId);
    await item.click();
    await chosen("Show it as written");
    await page.getByRole("button", { name: "Keep it hidden", exact: true }).click();
    await page.waitForFunction((id) => document.querySelector(`.cell.orig mark[data-finding="${id}"]`)
      ?.classList.contains("s-removed_by_user"), itemId);
  }
  await removeAllReviewItems(page);

  // D-41: a word replaced automatically can be shown as written and hidden again.
  const mrn = page.locator(".cell.orig mark", { hasText: "4482913" }).first();
  await mrn.click();
  await chosen("Keep it hidden");
  await page.getByRole("button", { name: "Show it as written", exact: true }).click();
  await page.waitForFunction(() => [...document.querySelectorAll(".cell.red")].some((c) => c.textContent.includes("4482913")));
  await chosen("Show it as written");
  await page.getByRole("button", { name: "Keep it hidden", exact: true }).click();
  await page.waitForFunction(() => ![...document.querySelectorAll(".cell.red")].some((c) => c.textContent.includes("4482913")));
  await page.getByText("“4482913” stays hidden.").waitFor();

  // R2.7 Select missed text and replace it.
  const missed = redactedText.includes("Tamarack Inn") ? "Tamarack Inn" : "farrier";
  assert.ok(await markMissed(page, missed, missed === "farrier" ? "ID" : "ORGANIZATION"), "selected the missed text");

  // R6 Report before approval: on screen, five parts, no patient details.
  const openReport = () => page.locator(".topbar").getByRole("button", { name: "Report", exact: true }).click();
  await openReport();
  const reportPane = page.locator(".report-pane");
  for (const part of ["1. Document and run", "2. Identified and replaced", "3. Accuracy evidence",
    "4. Safe Harbor checks", "5. Release decision"]) await reportPane.getByText(part).waitFor();
  await reportPane.getByText("Safe Harbor candidate", { exact: true }).waitFor();
  const reportText = await reportPane.innerText();
  for (const value of SEEDED) assert.ok(!reportText.includes(value), `report hides ${value}`);
  assert.match(reportText, /Not checkable in text/);
  assert.match(reportText, /Shortened to the year/);
  assert.match(reportText, /pattern rules/);
  await shot(page, "report");
  await page.getByRole("button", { name: "Back to the file" }).click();

  // R5.1 Approve only with the attestation.
  await badge.getByText("Ready to share").waitFor();
  assert.ok(await page.getByRole("button", { name: "Approve", exact: true }).isDisabled(), "approve needs the attestation");
  await approve(page);

  // R5.7 reminder, then R5.2-R5.5 download with the optional first line.
  await page.getByText("Business Associate Agreement").waitFor();
  await page.getByRole("button", { name: "I understand" }).click();
  const formatSelect = page.getByLabel("Download format");
  assert.equal(await formatSelect.inputValue(), "txt", "the default download is the same type as the file (D-25)");
  await page.getByLabel(/Add a first line/).check();
  const [download] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Download for AI" }).click()]);
  // A text file downloads as text, its own type (D-33); the first line is plain text there.
  assert.match(download.suggestedFilename(), /^deidentified_\d{4}-\d{2}-\d{2}_\d{4}\.txt$/, "neutral file name");
  const content = readFileSync(await download.path(), "utf-8");
  assert.match(content.split("\n")[0], /^Safe Harbor candidate, \d{4}-\d{2}-\d{2}, engine [\w.+-]+$/);
  for (const value of [...SEEDED, missed]) assert.ok(!content.includes(value), `download hides ${value}`);
  assert.ok(content.includes("Heberden"), "the kept item is in the download (D-25)");
  const patient = content.match(/\[PATIENT-[0-9A-Z]{6}\]/g) ?? [];
  assert.ok(patient.length >= 3 && new Set(patient).size === 1, "one code for every mention of the patient");
  await page.getByText(/^Saved as deidentified_/).waitFor();

  // R6.2 Report PDF after approval: neutral name, approved label, no patient details.
  await openReport();
  const [pdf] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Download report (PDF)" }).click()]);
  await page.getByText(/^Report saved as .* It contains no patient details\.$/).waitFor();
  assert.match(pdf.suggestedFilename(), /^report_\d{4}-\d{2}-\d{2}_\d{4}\.pdf$/);
  const pdfBytes = readFileSync(await pdf.path());
  assert.ok(pdfBytes.subarray(0, 8).toString() === "%PDF-1.4", "a PDF file");
  const pdfText = pdfBytes.toString("latin1");
  assert.ok(pdfText.includes("Approved Safe Harbor candidate"), "approved label in the PDF");
  for (const value of SEEDED) assert.ok(!pdfText.includes(value), `PDF hides ${value}`);
  await shot(page, "downloaded");

  // R5.6 Copy, with the one-time clipboard note.
  await page.getByRole("button", { name: "Copy", exact: true }).click();
  await page.getByText(/clipboard history/).waitFor();

  // R7.2, R7.3 Restore names needs the PIN.
  const nav = page.locator("aside.sidebar");
  const restore = async (pin) => {
    await page.getByLabel("PIN").fill(pin);
    await page.locator(".restore").getByRole("button", { name: "Restore names" }).click();
  };
  await nav.getByRole("button", { name: "Restore names" }).click();
  await page.getByLabel("AI answer").fill(`Summary for ${patient[0]}: continue methotrexate. [PERSON-ZZZZZZ]`);
  await restore("000000");
  await page.getByText("That PIN was not accepted").waitFor();
  await restore(PIN);
  await page.locator("pre.result").getByText("Summary for Mary Johnson: continue methotrexate").waitFor();
  await page.getByText("Not found on this computer: [PERSON-ZZZZZZ].").waitFor();
  // QA-022: a code in lower case is still that code; one that lost a bracket is reported, not guessed.
  await page.getByLabel("AI answer").fill(`Summary for ${patient[0].toLowerCase()}; see ${patient[0].slice(1)}.`);
  await restore(PIN);
  await page.locator("pre.result").getByText(`Summary for Mary Johnson; see ${patient[0].slice(1)}.`).waitFor();
  await page.getByText(`This looks like a code but is incomplete, so it was left as written: ${patient[0].slice(1)}.`).waitFor();
  // QA-025: Clear empties every field, the PIN included. The PIN is asked for again with another answer, and
  // the codes in it are counted before anything is restored (D-63).
  await page.getByLabel("AI answer").fill(`Plan for ${patient[0]}. ${patient[0]} returns in May.`);
  await page.locator(".restore").getByText("2 codes, 1 different").waitFor();
  assert.equal(await page.locator("pre.preview mark.locked").count(), 2, "the codes are shown before the PIN is given");
  await page.getByLabel("PIN").fill("123456");
  await page.locator(".restore").getByRole("button", { name: "Clear" }).click();
  assert.equal(await page.getByLabel("PIN").inputValue(), "", "Clear empties the PIN");
  assert.equal(await page.getByLabel("AI answer").inputValue(), "", "Clear empties the answer");
  await page.getByLabel("AI answer").fill(`Summary for ${patient[0]}: continue methotrexate. [PERSON-ZZZZZZ]`);
  await restore(PIN);
  await page.locator("pre.result").getByText("Summary for Mary Johnson: continue methotrexate").waitFor();
  await shot(page, "restored");

  // Spec 9.4 Lock, then unlock with the PIN. Lock acts at once, with files open too (QA-023, D-44):
  // the lock screen says that the open files were closed.
  await nav.getByRole("button", { name: "Lock" }).click();
  await page.getByRole("heading", { name: "ClinicSafeAI is locked" }).waitFor();
  await page.getByText(/(The file that was open was|The \d+ files that were open were) closed/).waitFor();
  await page.getByLabel("PIN").fill("000000");
  await page.getByRole("button", { name: "Unlock" }).click();
  await page.getByText("That PIN was not accepted").waitFor();
  await page.getByLabel("PIN").fill(PIN);
  await page.getByRole("button", { name: "Unlock" }).click();
  await page.getByText("Drop a file here").waitFor();

  // R7.4 Settings: change the PIN, the retention period, delete one patient.
  await nav.getByRole("button", { name: "Settings" }).click();
  const passwordCard = page.locator(".setting", { has: page.getByRole("button", { name: "Change password" }) });
  await passwordCard.getByLabel("Current password").fill(PASSWORD);
  await passwordCard.getByLabel("New password (10 or more characters)").fill(NEW_PASSWORD);
  await page.getByRole("button", { name: "Change password" }).click();
  await page.getByText("Your password was changed.").waitFor();
  await page.getByLabel("Your password").fill(NEW_PASSWORD);
  await page.getByLabel("New PIN (6 or more characters)").fill(NEW_PIN);
  await page.getByRole("button", { name: "Change PIN" }).click();
  await page.getByText("Your PIN was changed.").waitFor();
  await page.getByLabel("Delete names not used for").fill("90");
  await page.locator(".setting", { hasText: "Delete names not used for" }).getByRole("button", { name: "Save" }).click();
  await page.getByText("Records are now kept for 90 days.").waitFor();
  const deleteCard = page.locator(".setting", { hasText: "Delete one patient" });
  await deleteCard.getByText("This cannot be undone.").waitFor();
  await deleteCard.getByLabel("Patient code").fill(patient[0]);
  await deleteCard.getByLabel("PIN").fill(NEW_PIN);
  assert.ok(await deleteCard.getByRole("button", { name: "Delete records" }).isDisabled(), "delete needs the confirmation");
  await deleteCard.getByLabel(/permanently deletes/).check();
  await deleteCard.getByRole("button", { name: "Delete records" }).click();
  await page.getByText(/^Deleted: \d+ file record\(s\) and \d+ code\(s\)\.$/).waitFor();
  await shot(page, "settings");
  await nav.getByRole("button", { name: "Restore names" }).click();
  await page.getByLabel("AI answer").fill(`Summary for ${patient[0]}.`);
  await restore(NEW_PIN);
  await page.getByText(`Not found on this computer: ${patient[0]}.`).waitFor();

  // F-08 Five wrong PINs, here on Restore names: everything closes and the password is asked for, with no wait.
  await page.getByLabel("AI answer").fill(`Another summary for ${patient[0]}.`);
  for (let i = 0; i < 4; i++) {
    await restore("000000");
    await page.getByText("That PIN was not accepted").waitFor();
  }
  await restore("000000");
  const signInPage = page.getByRole("heading", { name: "Sign in", exact: true });
  await signInPage.waitFor();
  await page.reload();
  await signInPage.waitFor();
  await shot(page, "sign-in");

  // Spec 9.4, F-34 Five wrong passwords start a wait. QA-029: the fifth says so at once, Sign in is off during
  // the wait, and the wait is still shown after the page is opened again.
  for (let i = 0; i < 4; i++) {
    await signIn(page, PASSWORD);                                   // the one from before it was changed
    await page.getByText("That password was not accepted").waitFor();
  }
  await signIn(page, PASSWORD);
  await page.getByText("Too many wrong tries. Please wait 5 minutes, then try again.").waitFor();
  const enter = page.getByRole("button", { name: "Sign in", exact: true });
  await page.getByLabel("Password", { exact: true }).fill(NEW_PASSWORD);
  assert.ok(await enter.isDisabled(), "Sign in is off during the wait");
  await page.reload();
  await page.getByText(/Too many wrong tries\. Please wait [1-5] minutes?, then try again\./).waitFor();
  assert.ok(await enter.isDisabled(), "the wait is kept when the app is opened again");
  await shot(page, "password-wait");

  // R7.5 Recovery with the passphrase sets a new password and PIN and unlocks.
  await page.getByRole("button", { name: "Forgot the password, or new computer?" }).click();
  // QA-030: Recover stays off until the passphrase has its eight groups and the new password and PIN will do.
  const recover = page.getByRole("button", { name: "Recover" });
  await page.getByLabel("Recovery passphrase").fill("not the right words");
  await page.getByLabel("Choose a password (10 or more characters)").fill(RECOVERED_PASSWORD);
  await page.getByLabel("Enter the password again").fill(RECOVERED_PASSWORD);
  await page.getByLabel("Choose a PIN (6 or more characters)").fill(RECOVERED_PIN);
  assert.ok(await recover.isDisabled(), "Recover is off with a short passphrase");
  await page.getByLabel("Recovery passphrase").fill("0000-0000-0000-0000-0000-0000-0000-0000");
  await page.getByLabel("Choose a PIN (6 or more characters)").fill("ab123");
  await page.getByText("1 more", { exact: true }).waitFor();
  assert.ok(await recover.isDisabled(), "Recover is off with a short PIN");
  await page.getByLabel("Choose a PIN (6 or more characters)").fill(RECOVERED_PIN);
  await page.getByLabel("Enter the password again").fill("another password");
  assert.ok(await recover.isDisabled(), "Recover is off until the passwords match");
  await page.getByLabel("Enter the password again").fill(RECOVERED_PASSWORD);
  await recover.click();
  await page.getByText("That recovery passphrase did not work").waitFor();
  await page.getByLabel("Recovery passphrase").fill(passphrase);
  await page.getByRole("button", { name: "Recover" }).click();
  await page.getByText("Drop a file here").waitFor();
  await nav.getByRole("button", { name: "Lock" }).click();
  await page.getByLabel("PIN").fill(RECOVERED_PIN);
  await page.getByRole("button", { name: "Unlock" }).click();
  await page.getByText("Drop a file here").waitFor();
  await nav.getByRole("button", { name: "Lock" }).click();
  await page.getByRole("button", { name: "Use the password instead" }).click();
  await signIn(page, RECOVERED_PASSWORD);
  await page.getByText("Drop a file here").waitFor();
  // SEC-6: Lock closed every open file; none is listed after unlocking.
  assert.equal(await page.locator(".recent .item").count(), 0, "lock closes open files");

  // Contract 0.4.0: pasted text goes through the same check, and is recorded as pasted.
  await nav.getByRole("button", { name: "New file" }).click();
  await page.getByLabel("Paste the clinical text").fill("Patient: Rosa Delgado  MRN: 7731904\nSeen for gout.\n");
  await page.getByRole("button", { name: "Check this text" }).click();
  await page.locator(".review .badge").waitFor();
  await page.locator(".cell.red").first().waitFor();
  const pasted = await page.locator(".cell.red").allTextContents();
  assert.ok(!pasted.join(" ").includes("Delgado") && !pasted.join(" ").includes("7731904"), "pasted text is checked");
  await shot(page, "pasted");

  // History: facts only, filters, details and the audit report (D-35).
  await nav.getByRole("button", { name: "History" }).click();
  await page.locator("table.data tbody tr").first().waitFor();
  const historyText = await page.locator(".page").innerText();
  for (const value of [...SEEDED, "Delgado", "7731904", "Rosa"]) assert.ok(!historyText.includes(value), `history hides ${value}`);
  assert.ok(historyText.includes("Pasted text") && historyText.includes("Downloaded"), "pasted and downloaded tasks listed");
  // QA-032: the filter lists the states as the State column words them, and the search finds a
  // type by the word in the Type column.
  await page.getByLabel("State").selectOption({ label: "Downloaded" });
  await page.waitForFunction(() => document.querySelectorAll("table.data tbody tr").length === 1);
  await page.getByLabel("State").selectOption({ label: "Ready to share" });
  await page.waitForFunction(() => [...document.querySelectorAll("table.data tbody tr")]
    .every((row) => row.textContent.includes("Ready to share")));
  await page.getByLabel("State").selectOption("");
  const search = page.getByRole("searchbox");
  await search.fill("Pasted");
  await page.waitForFunction(() => { const rows = [...document.querySelectorAll("table.data tbody tr")];
    return rows.length >= 1 && rows.every((row) => row.textContent.includes("Pasted text")); });
  await search.fill("Excel");
  await page.getByText("Nothing matches this search.").waitFor();
  await search.fill("");
  await page.getByLabel("State").selectOption({ label: "Downloaded" });
  await page.waitForFunction(() => document.querySelectorAll("table.data tbody tr").length === 1);
  const [auditFile] = await Promise.all([page.waitForEvent("download"),
    page.getByRole("button", { name: "Export audit report" }).click()]);
  assert.match(auditFile.suggestedFilename(), /^audit_\d{4}-\d{2}-\d{2}_\d{4}\.json$/);
  const audit = JSON.parse(readFileSync(await auditFile.path(), "utf-8"));
  assert.equal(audit.task.state, "EXPORTED");
  for (const value of SEEDED) assert.ok(!JSON.stringify(audit).includes(value), `audit report hides ${value}`);
  await page.getByLabel("State").selectOption("");
  await page.waitForFunction(() => document.querySelectorAll("table.data tbody tr").length >= 2);
  await shot(page, "history");

  // Test lab: synthetic notes only; nothing enters the history.
  const tasksBefore = await page.locator("table.data tbody tr").count();
  await nav.getByRole("button", { name: "Test lab" }).click();
  await page.getByLabel("How many").selectOption("8");
  await page.getByRole("button", { name: "Run the test" }).click();
  await page.locator(".headline b").waitFor({ timeout: 120_000 });
  assert.match(await page.locator(".headline b").innerText(), /^\d{1,3}\.\d%$/);
  await shot(page, "testlab");
  await nav.getByRole("button", { name: "History" }).click();
  await page.locator("table.data tbody tr").first().waitFor();
  assert.equal(await page.locator("table.data tbody tr").count(), tasksBefore, "the Test lab adds no history");

  // Workstation settings: the interface language changes at once, and back.
  await nav.getByRole("button", { name: "Settings" }).click();
  await page.getByRole("radio", { name: "简体中文" }).click();
  await nav.getByRole("button", { name: "历史记录" }).waitFor();
  await shot(page, "chinese");
  await page.getByRole("radio", { name: "English" }).click();
  await nav.getByRole("button", { name: "History" }).waitFor();
  // Keyboard: Ctrl+1 opens New file.
  await page.keyboard.press("Control+1");
  await page.getByText("Drop a file here").waitFor();

  // Discard an open file.
  const openBefore = await page.locator(".recent .item").count();
  await page.locator(".recent .item").first().click();
  await page.getByRole("button", { name: "Discard", exact: true }).click();
  await page.getByText("Drop a file here").waitFor();
  assert.equal(await page.locator(".recent .item").count(), openBefore - 1, "the discarded file is gone");

  // History: a file still open opens from History; after Lock closes it, History says so and offers
  // to add it again instead of an Open button that cannot work (D-35).
  const left = await page.locator(".recent .item").count();
  if (left > 0) {
    await nav.getByRole("button", { name: "History" }).click();
    await page.locator("table.data tbody tr").first().waitFor();
    await page.getByRole("button", { name: "Open the file" }).click();
    await page.locator(".review .head-red").waitFor();
    await nav.getByRole("button", { name: "Lock" }).click();
    await page.getByLabel("PIN").fill(PIN);
    await page.getByRole("button", { name: "Unlock" }).click();
    await nav.getByRole("button", { name: "History" }).click();
    await page.locator("table.data tbody tr", { hasText: "Closed before it was finished" }).first().click();
    assert.equal(await page.getByRole("button", { name: "Open the file" }).count(), 0, "no Open button for a closed file");
    await page.getByRole("button", { name: "Add the file again" }).click();
    await page.getByText("Drop a file here").waitFor();
  }

  assert.deepEqual(errors, [], "no errors in the page");
  const expected = new Set(["403 /v1/restore", "423 /v1/restore", "403 /v1/vault/unlock", "403 /v1/vault/sign-in", "423 /v1/vault/sign-in",
    "403 /v1/vault/recover", "422 /v1/vault/setup"]);
  assert.deepEqual(refused.filter((r) => !expected.has(r)), [], "only the deliberate refusals");
  console.log("e2e flow passed: setup, review, keep is final, keep/remove, add missed, report, approve, download with header, " +
    "report PDF, copy, restore, lock/unlock, five wrong PINs, password wait, settings, delete patient, recovery, pasted text, history, " +
    "audit report, test lab, language, shortcuts, discard, history after lock");
} finally {
  await browser.close();
  child.kill();
}
