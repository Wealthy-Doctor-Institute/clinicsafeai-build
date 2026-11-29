# ClinicSafeAI demo runbook

For the MVP demo (gate G0). Synthetic files only: never open a real patient file in a demo, a
screenshot or a recording. About 15 minutes.

## 1. Prepare the computer (the day before)

| Check | How | Why |
|---|---|---|
| Disk encryption on | Windows: Settings, search "encryption", Device encryption or BitLocker **On**. macOS: System Settings > Privacy & Security > FileVault **On** and finished | ClinicSafeAI refuses to start otherwise (R1.6) |
| Signed in as yourself | Your own Windows or macOS account | The vault key is kept in Credential Manager or the Keychain |
| Models | A `models` folder with `MANIFEST.json` (about 1.8 GB) | Checked file by file at every start |
| Demo files | `python scripts/make_demo_files.py --out demo_files` | Eight synthetic files named in demo order |
| Browser | Chrome, Edge or Safari, default browser | The review screen opens there |

Get the app one of two ways:

- **Built app.** From the latest `desktop` workflow run on GitHub (Actions > desktop > the run >
  Artifacts), download `ClinicSafeAI-Windows` or `ClinicSafeAI-macOS` (about 2.5 GB, kept 7 days) and
  unzip it twice (GitHub wraps the zip). The `models` folder is already next to `ClinicSafeAI.exe`
  (Windows) or `ClinicSafeAI.app` (macOS); keep them together. First start: Windows SmartScreen >
  **More info** > **Run anyway**; macOS: right-click > **Open** > **Open** (unsigned build, D-4).
- **Source checkout.** Python 3.12, Node 22: `pip install -r requirements-dev.txt`,
  `python scripts/fetch_models.py --out models`, `cd app/ui && npm ci && npm run build`. Then
  double-click `app/launcher/ClinicSafeAI.cmd` (Windows) or `ClinicSafeAI.command` (macOS).

Dry run once, end to end, on the demo computer: the first start loads the models (up to a minute),
then set up the vault with the demo PIN and keep the recovery passphrase on paper for the demo.

## 2. Demo script

| # | Do | Say |
|---|---|---|
| 1 | Double-click ClinicSafeAI. The window shows "Checking this computer", "Checking the models", "Loading the models", then the browser opens | Everything runs on this computer. It refuses to start if the disk is not encrypted, or if a model file has changed |
| 2 | Enter the PIN | Codes and originals live in an encrypted vault; the key is in the Windows or macOS key store |
| 3 | Drop **1 Progress note.txt** | Left: the original, identifiers highlighted. Right: what the AI will see. Names, MRN, phone, email and dates are replaced; dates keep the year (Safe Harbor) |
| 4 | Point at the summary and "Needs your check". Click an item, choose **Remove** or **Keep** | The app asks only when it is unsure. Pending items are hidden in the shared version until you decide |
| 5 | Select a word the check did not mark, pick a category, **Replace it** | The physician has the last word; added items are replaced everywhere |
| 6 | **Show report** | Every Safe Harbor identifier A to R, what was done, the benchmark recall for this engine version, the checks run |
| 7 | Tick the attestation, **Approve**, read the AI-service reminder | Nothing is "HIPAA compliant" by label: a named reviewer approves a Safe Harbor candidate |
| 8 | **Download for AI** in the same format as the file (Word gives Word, PDF gives PDF), or .md with the first line. Open the file | A neutral file name, random codes, re-scanned as it was written |
| 9 | Copy part of the file, edit a sentence as if it were the AI's answer, open **Restore names**, paste, enter the PIN | The codes turn back into the real names, on this computer only |
| 10 | Drop **3 Clinic letter with comments.docx**, open **hidden content** | Comments, tracked changes and author names are listed and never exported |
| 11 | Drop **6 Scanned page.pdf**, then **7 Word file with an embedded object (blocked).docx** | The scan is read with text recognition and checked like typed text; the embedded object cannot be read, so that file is refused (fail closed): no Approve button |
| 12 | Drop **4 Patient list.csv** | The header row stays, every cell is checked, columns keep their meaning |
| 13 | **Settings**: retention, delete one patient's codes; then **Lock**, and **Quit** in the window | Retention and per-patient deletion; quitting locks the vault |

## 3. Numbers to quote

From `benchmark/1.1.0.json` (read by the report): 100% of identifiers found and 94.8% precision on a
synthetic set of 40 notes with 510 identifiers (seed 7), rules and GLiNER2 with the OpenMed second check;
also 100% on two more synthetic sets (seeds 11 and 23). Say "on synthetic notes": they come from one
generator, and validation on real, authorised notes is gate G4.

If the top bar shows **Test mode**, the app is running without the verified models: stop and fix the
`models` folder before the demo.

## 4. If something goes wrong

| What you see | What to do |
|---|---|
| "can't start: this computer's drive is not encrypted" | Turn on Device encryption / BitLocker or FileVault; it may take a while to finish |
| "the checking models are missing or have changed" | Put the original `models` folder next to the app; do not edit files inside it |
| "this computer's password store ... is not available" | Sign in to your own account (not a guest or remote session) |
| The window stays on "Loading the models" | First start after a reboot can take a minute on a laptop on battery; plug in |
| Browser shows "Starting..." for long | Click **Open ClinicSafeAI** in the window again |
| A download is refused and the file goes back to review | The final check found something; read the version to share and replace what is left |
| Forgot the PIN | Unlock screen > "Forgot your PIN, or new computer?" > recovery passphrase |

## 5. Say plainly what is not in the MVP

Signed installers and the Tauri desktop window (M5), clinic-server mode with sign-in (M5),
pictures and OCR (phase 2), validation on real notes and legal sign-off (G4).
