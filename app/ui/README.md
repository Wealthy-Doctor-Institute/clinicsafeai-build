# app/ui: review screen (Dev 3)

React 19 + TypeScript, built with Vite 6. Talks only to the local engine API (`contracts/api/openapi.yaml`, `/v1`).
No third-party requests and no analytics; the two fonts (Public Sans, Source Serif 4, OFL) are bundled and served from this computer. Patient data (`/view`, `/restore`) lives in component
state only: never in storage, logs or caches.

## Run the demo on one computer

```bash
# once: Python 3.12 environment and models (see the root CLAUDE.md), then the screen
cd app/ui && npm ci && npm run build && cd ../..
DEID_MODELS_DIR=models python -m app.engine --ui      # opens the browser; the first visit sets up the vault
```

The engine prints an address such as `http://127.0.0.1:51234/#token=...`. The token after `#` is never sent to
the server; the page keeps it for this tab only. The vault always starts locked. On the first visit the screen
asks for a password, a PIN and a retention period and shows the recovery passphrase once; later starts ask for the
password, and a lock in between for the PIN (F-08).
Closing the engine discards open files; the vault keeps the codes, so Restore names works after a restart.
`python -m app.engine setup` does the same set-up from the terminal.

## Screens (spec 7.1)

| Screen | File | Requirements |
|---|---|---|
| Set up, sign in, unlock, recover: password twice, PIN and how long names are kept, recovery passphrase shown once; the password with growing waits; the PIN after a lock; a first password after an update from 1.7.1; recovery with a new password and PIN | `src/screens/Entry.tsx`, `src/signin.ts` | R7.3, R7.5 |
| New file, the main page: a place to drop a file, between the brackets of the mark, and a box for pasted text, what happens next in four steps, then the open files and the last ones; a file may be dropped anywhere on it | `src/screens/Home.tsx`, `src/components/Steps.tsx`, `LastFiles.tsx` | R2.1, R2.2, D-64 |
| Dashboard: the files checked, one dot for each (downloaded, only checked, or waiting for a check), then what was hidden, what the reviewer decided and AI answers restored; the last files, types, and how the protection stands | `src/screens/Dashboard.tsx`, sums in `src/activity.ts` | R1.6, D-64, D-67 |
| Sidebar: the screens, and the open files on a line under New file with how each stands; the mark, the icons of the screens and the sheets of the kinds of files | `src/components/Sidebar.tsx`, `Brand.tsx`, `Icon.tsx` | D-35, D-63, D-67 |
| Review: the document (Original, To share), one panel beside it (what to check, opened in place; what was replaced; the next action, always in view), the file's actions in the top bar | `src/screens/Review.tsx` holds the file and the reviewer's steps; `src/screens/review/` draws the parts: `TopBar`, `DocumentPane`, `SidePanel`, `PickedItem`, `ShareStep`, `Popovers`, `Checking` | R2.3-R2.9, R5.1-R5.7 |
| The document itself: text and tables, a spreadsheet that draws only the rows in view (one grid or side by side, tabs, zoom), the pages of a PDF or picture, the report; the map and Find beside them | `src/components/DocPanes.tsx`, `SheetGrid.tsx`, `SheetTabs.tsx`, `PageView.tsx`, `ReportView.tsx`, `MapStrip.tsx`, `FindBar.tsx` | R2.8, R6.1-R6.4, D-46, D-63 |
| Shared files and People without a server: what they are for, make this computer the server, or connect to the one there is; both ways also below the password | `src/screens/Together.tsx`, `src/components/ServerHere.tsx`, steps in `src/serverSetup.ts` | R1.3, D-65 |
| Where the app works, on this computer or on the clinic's server; a server that does not answer or has another version, started again or updated on its own computer | `src/Place.tsx` | R1.3, D-62, D-65 |
| Clinic's server only: People (what each right allows, who has it, invitations) and Activity; Shared files; the sign-in; the server's settings, and bringing this computer's names over | `src/screens/People.tsx`, `Shared.tsx`, `SignIn.tsx`, `ClinicSettings.tsx`, rules in `src/clinic.ts`, `src/invitation.ts` | R1.3, SEC-3, D-62, D-64, D-65 |
| History, Test lab | `src/screens/History.tsx`, `TestLab.tsx` | D-35, D-37 |
| Restore names: what the AI gave (text or file) beside the same with real names, one PIN | `src/screens/Restore.tsx` | R7.2, R7.3 |
| Settings: this computer, word lists, saved names (password, PIN, how long they are kept, delete one patient) | `src/screens/Workstation.tsx`, `src/components/WordLists.tsx`, `src/screens/Vault.tsx` (`Settings`) | R7.3, R7.4, D-47 |
| Lock (sidebar): locks the vault and returns to the PIN screen | `src/App.tsx` | R7.3 |
| How it works: the one place for explanation | `src/screens/Help.tsx` | R8.1 |

## Layout

A screen shows the work and the one next action; position, size and state say what a sentence would. A
label goes when the thing itself is obvious, nothing is said twice on a screen, and what is worth knowing
once is in How it works. The look is a desk with paper on it (D-63): dark pine, white paper, the colours of
the types as data, and highlighter yellow for one thing only, what still needs a check. `src/styles.css` holds the one system: spaces of 4, 8, 12, 16, 24 and 32 pixels,
controls 36 pixels high, four sizes of type. Every page starts at the same left edge and height, a surface is a
flat sheet, a state is words (yellow for what waits, red for what is stopped, no colour otherwise), and numbers
are plain and to the right (D-67). The app's icons are made by `scripts/make_icons.py`. Below 1100 pixels (200% on a 1920 by 1080 display) the
sidebar becomes a rail. `e2e/shots.mjs` photographs every screen and state and counts the words on each;
`e2e/speed.mjs` times a 1,500-row sheet and a 100-page PDF. Neither is a test.

Offsets from the engine are Unicode code points; JavaScript strings are UTF-16, so all slicing goes through
`src/text.ts`. Wording lives in `src/labels.ts` (spec 7.3: "Needs your check", "Ready to share", "Can't be shared yet").

## Checks

```bash
npm test          # offset helpers, wording in both languages, the sheet's lines and columns, the pointer and keyboard rules (src/interaction.ts) and the sign-in rules (src/signin.ts) (node --test)
npm run build     # type check and production build
npm run e2e       # flow, dashboard, marking, formats, claims, editing, interaction, signin, robust and sheets (e2e/*.mjs), in Chromium against a real engine
E2E_MODELS=1 DEID_MODELS_DIR=../../models npm run e2e   # the same with the verified models
E2E_BROWSER=webkit npm run e2e   # the same in WebKit, the engine of the Mac app window (npx playwright install webkit)
```

`e2e/flow.mjs` goes through every screen feature: vault set-up (and a password mismatch), review, a kept item the
final check still finds (D-22; `serve_e2e.py --second-check Heberden`), Show it as written and Keep it hidden,
add missed text, the report on screen, approve, the AI-service reminder, download with the first line, the
report PDF, copy, Restore names with a wrong and a right PIN, lock and unlock, five wrong PINs, Settings (password, PIN, retention, delete a
patient), the five-try lock, recovery with the passphrase, and discard. `e2e/formats.mjs` opens the nine
synthetic fixtures from `tests/fixtures/synthetic/generate.py` and a synthetic referral letter with a full address
(`tests/e2e/synth_letter.py`), checks the release state of each (blocked files have no Approve button and the
report says so), marks by hand anything the check left (with the models nothing may be left), and checks that no
gold value is left in any download. `e2e/interaction.mjs` checks how the screen answers the hand and the
keyboard (D-48): figures of one width, where the keyboard focus goes after each decision, Approve and Restore
names, that a held Enter decides one item only, that Enter pressed twice restores once, a click that slips a few
pixels, the place in a file kept after the report and another file, the arrow keys in tabs, radio buttons and the
History table, the way back from an empty History search, a patient code typed in lower case, and boxes drawn on a
page with Mark text and Cover area (a slip, Escape, a cancelled pointer, past the edge). `e2e/signin.mjs` checks the way in
(F-08): the password, the PIN after a lock, a vault of 1.7.1 (`--from-1-7-1`), Simplified Chinese, and the
recovery screens when the saved names are on the computer and the key to them is not (D-52;
`serve_e2e.py --withhold-key FILE` holds the key back while FILE exists): the recovery form opens and says why,
also after a reload; a PIN typed as the passphrase; a wrong passphrase; what to do without the passphrase; the
password tried again, which opens the saved names once the key is passed on; recovery on a new computer.

All start `tests/e2e/serve_e2e.py` (an in-memory key store and a vault in a temporary folder, not yet set up)
and need Playwright 1.63 with its Chromium. `SHOTS=<folder>` saves a screenshot of each step.
`E2E_APP=<path to the built ClinicSafeAI executable> node e2e/formats.mjs` runs the file-type suite against a
built app (app/launcher) in headless mode instead.
