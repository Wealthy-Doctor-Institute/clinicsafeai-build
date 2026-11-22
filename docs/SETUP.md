# Local setup: install and start ClinicSafeAI from the repository

Written 2026-11-22 after a clean setup on macOS. Run every command from the repository root unless a step says otherwise. Use synthetic files only.

## What you need first

- Python 3.12 (required by `pyproject.toml`)
- Node.js and npm, for the review screen (used here: Node 22.23.1, npm 10.9.8)
- Disk encryption switched on: FileVault on macOS, BitLocker on Windows. The engine refuses to start without it.
- Network access for steps 1 to 3 only (packages and models). Processing itself runs offline.
- About 2 GB of free disk space for the models, plus the Python packages

## The four steps

### 1. Create the Python environment and install the packages

macOS:

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r requirements-dev.txt
```

Windows (PowerShell), two separate lines:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

### 2. Download the pinned models (once)

macOS:

```bash
.venv/bin/python scripts/fetch_models.py --out models
```

Windows:

```powershell
.\.venv\Scripts\python.exe scripts\fetch_models.py --out models
```

This creates `models/` (about 1.7 GB) with GLiNER2, OpenMed and `MANIFEST.json`, which holds the SHA-256 hash of every model file. The engine checks these hashes before it loads a model.

### 3. Build the review screen (once, and again after any change in `app/ui`)

Same on both systems:

```bash
cd app/ui
npm ci
npm run build
cd ../..
```

This creates `app/ui/dist`. Without it, the engine will not start with `--ui`.

### 4. Start the engine with the review screen

macOS:

```bash
DEID_MODELS_DIR=models .venv/bin/python -m app.engine --ui
```

Windows (PowerShell):

```powershell
$env:DEID_MODELS_DIR = "models"
.\.venv\Scripts\python.exe -m app.engine --ui
```

Loading the models takes up to a minute. The engine then prints a link of the form `http://127.0.0.1:<port>/#token=<token>`. Open it in the browser on the same computer. The port and token change on every start. On first use the screen asks you to set up the vault.

Press Ctrl+C in the terminal to stop. Open files are discarded when it stops.

## Things that went wrong, and why

| What happened | Cause | Fix |
|---|---|---|
| `py` not found on macOS | `py` is the Windows launcher | Use the macOS commands above |
| `requirements-dev.txx` not found | Typing mistake | The file is `requirements-dev.txt` |
| Two commands pasted on one line failed | The environment and install commands are separate | Run them as two lines |
| Engine would not start with `--ui` | `app/ui/dist` did not exist | Do step 3 |
| Engine cannot find the models | `DEID_MODELS_DIR` was not set | Set it as in step 4 |

## Good to know

- **spaCy model location.** `en_core_web_lg` 3.8.0 is installed inside `.venv` by step 1, and `MANIFEST.json` records that path. If you delete or recreate `.venv`, run step 2 again so the manifest matches.
- **NVIDIA model.** It is optional (`model_pins.json`) and is not downloaded by default. Add `--nvidia` to the step 2 command if you need it.
- **Not committed.** `.venv/`, `models/`, `app/ui/node_modules/` and `app/ui/dist/` are local only and are not tracked by git.

## What was done on 2026-11-22 (macOS)

1. Created `.venv` with Python 3.12.13 and installed `requirements-dev.txt`.
2. Downloaded the pinned GLiNER2 and OpenMed models into `models/` and wrote `MANIFEST.json` (three entries, including spaCy).
3. Ran `npm ci` and `npm run build` in `app/ui`, because the review screen had never been built on this machine.
4. Started the engine with `--ui`; it loaded the models, listened on 127.0.0.1 and the review screen opened in the browser.

Not run in this session: the Python tests, lint, the review screen tests and the benchmark. The commands for those are in the root `CLAUDE.md`.
