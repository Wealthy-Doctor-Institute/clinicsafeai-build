# app/ui: review screen (Dev 3)

React 19 + TypeScript, built with Vite 6. Talks only to the local engine API (`contracts/api/openapi.yaml`, `/v1`).
No third-party requests, no analytics, system fonts only. Patient data (`/view`, `/restore`) lives in component
state only: never in storage, logs or caches.

## Run the demo on one computer

```bash
# once: Python 3.12 environment and models (see the root CLAUDE.md), then the screen
cd app/ui && npm ci && npm run build && cd ../..
DEID_MODELS_DIR=models python -m app.engine setup     # once: PIN, retention period, recovery passphrase
DEID_MODELS_DIR=models python -m app.engine --ui      # asks for the PIN, opens the browser
```

The engine prints an address such as `http://127.0.0.1:51234/#token=...`. The token after `#` is never sent to
the server; the page keeps it for this tab only. Closing the engine discards open files; the vault keeps the
codes, so Restore names works after a restart. `--no-vault` starts without a vault (development only; Restore
names is then not available).

## Screens (spec 7.1)

| Screen | File | Requirements |
|---|---|---|
| Files: drop zone, file picker, files opened in this session | `src/screens/Home.tsx` | R2.1, R2.2 |
| Review: original and version to share side by side, one row per block (they scroll together), items by category colour with text labels, "Needs your check" list with Remove and Keep, select missed text to replace it, approve with the attestation, AI-service reminder, download, copy | `src/screens/Review.tsx`, `src/components/Marked.tsx` | R2.3-R2.9, R5.1-R5.7 |
| Restore names: paste the AI answer, PIN, result | `src/screens/Restore.tsx` | R7.2, R7.3 |
| How it works | `src/screens/Help.tsx` | R8.1 |

Offsets from the engine are Unicode code points; JavaScript strings are UTF-16, so all slicing goes through
`src/text.ts`. Wording lives in `src/labels.ts` (spec 7.3: "Needs your check", "Ready to share", "Can't be shared yet").

## Checks

```bash
npm test          # offset helpers (node --test)
npm run build     # type check and production build
npm run e2e       # full flow in Chromium against a real engine: upload, review, add missed, approve, download, copy, restore
E2E_MODELS=1 DEID_MODELS_DIR=../../models npm run e2e   # the same with the verified models
```

The end-to-end test starts `tests/e2e/serve_e2e.py` (an in-memory key store and a temporary vault) and needs
Playwright 1.63 with its Chromium. `SHOTS=<folder>` saves a screenshot of each step.
