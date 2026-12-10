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
asks for a PIN and a retention period and shows the recovery passphrase once; later visits ask for the PIN.
Closing the engine discards open files; the vault keeps the codes, so Restore names works after a restart.
`python -m app.engine setup` does the same set-up from the terminal.

## Screens (spec 7.1)

| Screen | File | Requirements |
|---|---|---|
| Set up, Unlock, Recover: PIN twice and retention period, recovery passphrase shown once, PIN entry with the five-try lock, recovery with the passphrase and a new PIN | `src/screens/Vault.tsx` | R7.3, R7.5 |
| Files: drop zone, file picker, files opened in this session | `src/screens/Home.tsx` | R2.1, R2.2 |
| Review: original and version to share side by side, one row per block (they scroll together), items by category colour with text labels, "Needs your check" list with Remove and Keep, select missed text to replace it, approve with the attestation, AI-service reminder, download with an optional first line, copy, report on screen and as PDF | `src/screens/Review.tsx`, `src/components/Marked.tsx`, `src/components/ReportView.tsx` | R2.3-R2.9, R5.1-R5.7, R6.1-R6.4 |
| Restore names: paste the AI answer, PIN, result | `src/screens/Restore.tsx` | R7.2, R7.3 |
| Settings: change PIN, retention period, delete one patient's codes | `src/screens/Vault.tsx` (`Settings`) | R7.3, R7.4 |
| Lock (top bar): locks the vault and returns to the PIN screen | `src/App.tsx` | R7.3 |
| How it works | `src/screens/Help.tsx` | R8.1 |

Offsets from the engine are Unicode code points; JavaScript strings are UTF-16, so all slicing goes through
`src/text.ts`. Wording lives in `src/labels.ts` (spec 7.3: "Needs your check", "Ready to share", "Can't be shared yet").

## Checks

```bash
npm test          # offset helpers, wording, and the pointer and keyboard rules (src/interaction.ts) (node --test)
npm run build     # type check and production build
npm run e2e       # flow, marking, formats, claims, editing and interaction (e2e/*.mjs), in Chromium against a real engine
E2E_MODELS=1 DEID_MODELS_DIR=../../models npm run e2e   # the same with the verified models
E2E_BROWSER=webkit npm run e2e   # the same in WebKit, the engine of the Mac app window (npx playwright install webkit)
```

`e2e/flow.mjs` goes through every screen feature: vault set-up (and a PIN mismatch), review, a kept item the
final check still finds (D-22; `serve_e2e.py --second-check Heberden`), Keep and Remove,
add missed text, the report on screen, approve, the AI-service reminder, download with the first line, the
report PDF, copy, Restore names with a wrong and a right PIN, lock and unlock, Settings (PIN, retention, delete a
patient), the five-try lock, recovery with the passphrase, and discard. `e2e/formats.mjs` opens the nine
synthetic fixtures from `tests/fixtures/synthetic/generate.py` and a synthetic referral letter with a full address
(`tests/e2e/synth_letter.py`), checks the release state of each (blocked files have no Approve button and the
report says so), marks by hand anything the check left (with the models nothing may be left), and checks that no
gold value is left in any download. `e2e/interaction.mjs` checks how the screen answers the hand and the
keyboard (D-48): figures of one width, where the keyboard focus goes after each decision, Approve and Restore
names, that a held Enter decides one item only, that Enter pressed twice restores once, a click that slips a few
pixels, the place in a file kept after the report and another file, the arrow keys in tabs, radio buttons and the
History table, the way back from an empty History search, a patient code typed in lower case, and boxes drawn on a
page with Mark text and Cover area (a slip, Escape, a cancelled pointer, past the edge).

All start `tests/e2e/serve_e2e.py` (an in-memory key store and a vault in a temporary folder, not yet set up)
and need Playwright 1.63 with its Chromium. `SHOTS=<folder>` saves a screenshot of each step.
`E2E_APP=<path to the built ClinicSafeAI executable> node e2e/formats.mjs` runs the file-type suite against a
built app (app/launcher) in headless mode instead.
